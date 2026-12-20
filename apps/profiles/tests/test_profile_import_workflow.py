"""Exercise the bulk import workflow on the real PostgreSQL test database."""

import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from io import BytesIO, StringIO
from threading import Barrier
from unittest.mock import patch
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import close_old_connections, connection, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from apps.accounts.models import User
from apps.notifications.models import Notification
from apps.accommodations.models import BedConfiguration, Building, Campus
from apps.assignments.models import Assignment
from apps.bookings.models import BookingHold, BookingRequest
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.bulk_import.batch_service import ImportBatchService, configuration_digest
from apps.profiles.bulk_import.credentials import CredentialKeyError, deliver_credentials
from apps.profiles.bulk_import.execution import process_next_row
from apps.profiles.bulk_import.models import (
    ImportBatch,
    ImportBatchRow,
    ImportCredential,
    ImportCredentialDownload,
    ImportUpload,
)
from apps.profiles.bulk_import.retention import cleanup_imports
from apps.profiles.bulk_import.tabular import read_import_content
from apps.profiles.models import AcademicYear, Program, Staff, Student, StudentAssignCampus, StudentBuildingPlacement, StudentEnrollment
from apps.profiles.provisioning.credential_service import CredentialReissueService
from apps.profiles.provisioning.service import IdentityProvisioningService
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService
from apps.university.models import University


ADMIN_PASSWORD = "FictionalImportTestAdmin2026!"
KEY = Fernet.generate_key()
STUDENT_CSV = (
    b"student_id,first_name,last_name,date_of_birth,gender,nationality,account_email\n"
    b"0000000042,Test,Student,2004-01-01,M,GH,fictional42@example.test\n"
)


def stage(
    actor, content=STUDENT_CSV, *, mode=ImportBatch.OperationMode.CREATE_AND_UPDATE,
    **configuration,
):
    source = read_import_content(content, "test-roster.csv")
    batch = ImportBatchService.create_draft(
        actor=actor, kind="students", operation_mode=mode, source=source,
        mapping={column: column for column in source.headers}, **configuration,
    )
    return ImportBatchService.validate_batch(
        actor=actor, batch_id=batch.pk, expected_revision=batch.preview_revision,
    )


def confirm(actor, batch, **options):
    return ImportBatchService.confirm(
        actor=actor, batch_id=batch.pk, expected_revision=batch.preview_revision, **options,
    )


def setup_catalog():
    university = University.objects.create(code="UNI-BULK", name="Fictional University")
    campus = Campus.objects.create(
        university=university, code="MAIN", name="Main Campus",
        address="University Road", city="Taiyuan", province="Shanxi", country="CN",
        timezone="Asia/Shanghai",
    )
    building = Building.objects.create(
        campus=campus, building_number="1", name="Dormitory A", code="DORM-A",
        student_population=Building.StudentPopulation.INTERNATIONAL,
        gender_policy=Building.GenderPolicy.MALE_ONLY, max_floors=1,
        default_bed_configuration=BedConfiguration.objects.create(name="Two beds", bed_count=2),
    )
    return campus, building


@override_settings(PROFILE_IMPORT_CREDENTIAL_KEY=KEY)
class ProfileImportWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="workflow-admin@example.test", password=ADMIN_PASSWORD,
        )
        cls.other_admin = User.objects.create_superuser(
            email="another-admin@example.test", password=ADMIN_PASSWORD,
        )
        cls.gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        cls.campus, cls.building = setup_catalog()
        cls.today = timezone.localdate()
        cls.year = AcademicYear.objects.create(
            name="Fictional year", start_date=cls.today - timedelta(days=5),
            end_date=cls.today + timedelta(days=200), is_active=True,
        )
        cls.program = Program.objects.create(
            code="LANG", name="Language", program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def test_import_configuration_selects_default_to_no_value(self):
        for kind, names in (
            ("students", ("admission_status", "eligibility_status")),
            ("staff", ("role",)),
        ):
            with self.subTest(kind=kind):
                url = reverse("profiles:import-configure", args=[kind])
                form = self.client.get(url).context["form"]
                data = {"operation_mode": ImportBatch.OperationMode.UPDATE_ONLY}
                if kind == "students":
                    data["purpose"] = ImportBatch.OnboardingPurpose.IDENTITY_ONLY
                for name in names:
                    first_value, _ = form.fields[name].choices[0]
                    self.assertEqual(first_value, "")
                    data[name] = first_value
                self.assertEqual(self.client.post(url, data).status_code, 302)

    def stage_web(self, kind, filename, content, mapping, *, sheet=None, defaults=None):
        respond = self.client.post(
            reverse("profiles:import-configure", args=[kind]),
            {
                "operation_mode": ImportBatch.OperationMode.CREATE_AND_UPDATE,
                "purpose": ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
                **(defaults or {}),
            },
        )
        self.assertEqual(respond.status_code, 302)
        self.assertContains(self.client.get(respond.url), "Roster templates")
        respond = self.client.post(respond.url, {"roster": SimpleUploadedFile(filename, content)})
        self.assertEqual(respond.status_code, 302)
        if sheet:
            self.assertContains(self.client.get(respond.url), "Load worksheet columns")
            self.assertContains(self.client.get(respond.url, {"sheet": sheet}), "Validate and preview")
            mapping["sheet"] = sheet
        else:
            self.assertContains(self.client.get(respond.url), "Validate and preview")
        respond = self.client.post(respond.url, mapping)
        self.assertEqual(respond.status_code, 302)
        draft = ImportUpload.objects.first()
        if draft:
            self.assertEqual(draft.configuration["mapping_state"]["batch"], str(ImportBatch.objects.latest("created_at").pk))
        return ImportBatch.objects.latest("created_at"), respond.url

    def test_visual_location_matching_scopes_building_aliases_to_canonical_campus(self):
        other = Campus.objects.create(
            university=self.campus.university, code="OTHER", name="Other campus",
            country="CN", timezone="Asia/Shanghai",
        )
        other_building = Building.objects.create(
            campus=other, building_number="1", name="Dormitory A", code="DORM-A",
            student_population=self.building.student_population, gender_policy=self.building.gender_policy,
            max_floors=1, default_bed_configuration=self.building.default_bed_configuration,
        )
        roster = (
            b"student_id,first_name,last_name,date_of_birth,gender,nationality,campus,building\n"
            b"MATCH101,First,Student,2004-01-01,M,GH,Main label,A\n"
            b"MATCH102,Second,Student,2004-01-01,M,GH,Other campus,A\n"
        )
        configure = self.client.post(reverse("profiles:import-configure", args=["students"]), {
            "operation_mode": ImportBatch.OperationMode.CREATE_AND_UPDATE,
            "purpose": ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
            "campus_start_date": self.today,
        })
        uploaded = self.client.post(configure.url, {"roster": SimpleUploadedFile("matches.csv", roster)})
        mapping = {field: field for field in read_import_content(roster, "matches.csv").headers}
        match_url = self.client.post(uploaded.url, mapping).url
        draft = ImportUpload.objects.get()
        self.assertEqual(match_url, reverse("profiles:import-match", args=[draft.pk]))
        campus_page = self.client.get(match_url)
        self.assertContains(campus_page, "Main label")
        self.assertContains(campus_page, "Recognized matches")
        self.assertContains(campus_page, "Other campus")
        self.assertFalse(ImportBatch.objects.exists())
        self.client.force_login(self.other_admin)
        self.assertEqual(self.client.get(match_url).status_code, 404)
        self.client.force_login(self.admin)
        token = campus_page.context["match_token"]
        bad = self.client.post(match_url, {"match_token": token, "location_0": "99999999"})
        self.assertContains(bad, "Select a valid choice", status_code=400)
        self.assertEqual(self.client.post(match_url, {"match_token": token, "location_0": self.campus.pk}).url, match_url)
        buildings = self.client.get(match_url)
        self.assertContains(buildings, "Match buildings")
        token = buildings.context["match_token"]
        bad = self.client.post(match_url, {
            "match_token": token, "location_0": other_building.pk, "location_1": self.building.pk,
        })
        self.assertContains(bad, "Select a valid choice", status_code=400)
        accounts_before = User.objects.count()
        review = self.client.post(match_url, {
            "match_token": token, "location_0": self.building.pk, "location_1": other_building.pk,
        })
        self.assertEqual(review.status_code, 302)
        batch = ImportBatch.objects.get()
        self.assertEqual(batch.valid_rows, 2)
        self.assertEqual(batch.reference_config["building_aliases"], {
            str(self.campus.pk): {"a": self.building.pk}, str(other.pk): {"a": other_building.pk},
        })
        self.assertContains(self.client.get(review.url), "Edit columns or locations")
        self.assertEqual(User.objects.count(), accounts_before)
        self.assertFalse(Student.objects.exists())
        self.assertFalse(StudentEnrollment.objects.exists())
        self.assertFalse(StudentAssignCampus.objects.exists())
        self.assertFalse(StudentBuildingPlacement.objects.exists())
        confirm_url = reverse("profiles:import-action", args=[batch.pk, "confirm"])
        self.assertRedirects(self.client.post(confirm_url, {"expected_revision": batch.preview_revision}), review.url)
        self.assertFalse(ImportUpload.objects.exists())
        call_command("process_profile_imports", stdout=StringIO())
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.COMPLETED)
        notice = Notification.objects.get(event="import_completed", target_id=batch.pk)
        self.assertEqual(notice.recipient_id, batch.created_by_id)
        call_command("process_profile_imports", stdout=StringIO())
        self.assertEqual(Notification.objects.filter(event="import_completed", target_id=batch.pk).count(), 1)
        self.assertEqual(Student.objects.get(student_id="MATCH101").current_building_placement.building_id, self.building.pk)
        self.assertEqual(Student.objects.get(student_id="MATCH102").current_building_placement.building_id, other_building.pk)
        self.assertEqual((Campus.objects.count(), Building.objects.count()), (2, 2))

    def test_replacing_mapping_invalidates_previous_review_and_expired_draft(self):
        content = (
            b"student_id,first_name,last_name,date_of_birth,gender,nationality,campus,building\n"
            b"EDIT101,First,Student,2004-01-01,M,GH,MAIN,DORM-A\n"
        )
        mapping = {key: key for key in read_import_content(content, "exact.csv").headers}
        batch, _ = self.stage_web(
            "students", "exact.csv", content, mapping, defaults={"campus_start_date": self.today},
        )
        self.assertEqual(batch.valid_rows, 1)
        draft = ImportUpload.objects.get()
        map_url = reverse("profiles:import-map", args=[draft.pk])
        self.assertEqual(self.client.get(map_url).context["form"]["campus"].value(), "campus")
        next_review = self.client.post(map_url, {**mapping, "building": ""})
        self.assertEqual(next_review.status_code, 302)
        old_revision = batch.preview_revision
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.CANCELLED)
        stale = reverse("profiles:import-action", args=[batch.pk, "confirm"])
        self.assertEqual(self.client.post(stale, {"expected_revision": old_revision}).status_code, 409)
        self.assertFalse(Student.objects.exists())
        options = reverse("profiles:import-draft-options", args=[draft.pk])
        self.assertRedirects(self.client.post(options, {
            "operation_mode": ImportBatch.OperationMode.CREATE_ONLY,
            "purpose": ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
            "campus_start_date": self.today,
        }), map_url)
        self.assertEqual(self.client.get(map_url).context["form"]["campus"].value(), "campus")
        self.assertFalse(ImportBatch.objects.exclude(status=ImportBatch.Status.CANCELLED).exists())
        ImportUpload.objects.filter(pk=draft.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(map_url).status_code, 404)

    def test_upload_first_requires_decisions_for_ambiguous_campus_and_building(self):
        another_university = University.objects.create(code="SECOND-UNI", name="Second University")
        Campus.objects.create(
            university=another_university, name=self.campus.name, code="SECOND",
            country="CN", timezone="Asia/Shanghai",
        )
        second_building = Building.objects.create(
            campus=self.campus, building_number="2", name=self.building.code, code="DORM-B",
            student_population=self.building.student_population, gender_policy=self.building.gender_policy,
            max_floors=1, default_bed_configuration=self.building.default_bed_configuration,
        )
        content = (
            "student_id,first_name,middle_name,last_name,date_of_birth,gender,nationality,account_email,campus,building,campus_start_date\n"
            f"AMB101,First,,Student,2004-01-01,M,GH,,{self.campus.name},{self.building.code},{self.today}\n"
        ).encode()
        upload = self.client.post(reverse("profiles:import-start-students"), {
            "roster": SimpleUploadedFile("ambiguous.csv", content),
        })
        mapping = {key: key for key in read_import_content(content, "ambiguous.csv").headers}
        self.assertContains(self.client.get(upload.url), "All columns recognized")
        match_url = self.client.post(upload.url, mapping).url
        draft = ImportUpload.objects.get()
        campus_page = self.client.get(match_url)
        self.assertContains(campus_page, "Match campuses")
        self.assertContains(campus_page, "Second University")
        self.assertFalse(ImportBatch.objects.exists())
        token = campus_page.context["match_token"]
        self.client.post(match_url, {"match_token": token, "location_0": self.campus.pk})
        building_page = self.client.get(match_url)
        self.assertContains(building_page, "Match buildings")
        self.assertContains(building_page, second_building.code)
        self.assertEqual(self.client.post(match_url, {
            "match_token": token, "location_0": second_building.pk,
        }).status_code, 400)
        review = self.client.post(match_url, {
            "match_token": building_page.context["match_token"], "location_0": second_building.pk,
        })
        self.assertEqual(review.status_code, 302)
        batch = ImportBatch.objects.get()
        self.assertEqual(batch.operation_mode, ImportBatch.OperationMode.CREATE_ONLY)
        self.assertEqual(batch.valid_rows, 1)
        self.assertEqual(batch.reference_config["building_aliases"][str(self.campus.pk)], {
            self.building.code.casefold(): second_building.pk,
        })
        self.assertEqual(draft.pk, ImportUpload.objects.get().pk)

    def assert_claim_and_login(self, institutional_id, temporary_password):
        recipient = Client()
        response = recipient.post(reverse("accounts:verify-credentials"), {
            "identifier": institutional_id, "temp_password": temporary_password,
        })
        self.assertRedirects(response, reverse("accounts:verify-dob"), fetch_redirect_response=False)
        response = recipient.post(reverse("accounts:verify-dob"), {"date_of_birth": "2004-01-01"})
        self.assertRedirects(response, reverse("accounts:update-password"), fetch_redirect_response=False)
        new_password = "FictionalClaimedUser2026!"
        response = recipient.post(reverse("accounts:update-password"), {
            "new_password": new_password, "confirm_password": new_password,
        })
        self.assertEqual(response.status_code, 302)
        response = recipient.post(reverse("accounts:login"), {
            "identifier": institutional_id, "password": new_password,
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", recipient.session)
        self.assertEqual(recipient.get(reverse("profiles:import-history")).status_code, 403)
        return recipient

    def run_receipt(self, batch, detail):
        preview = self.client.get(detail)
        self.assertContains(preview, "Confirm and queue")
        action = reverse("profiles:import-action", args=[batch.pk, "confirm"])
        response = self.client.post(action, {"expected_revision": batch.preview_revision - 1})
        self.assertEqual(response.status_code, 409)
        response = self.client.post(action, {"expected_revision": batch.preview_revision})
        self.assertRedirects(response, detail)
        self.assertContains(self.client.get(detail), "Refresh progress")
        call_command("process_profile_imports", stdout=StringIO())
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.COMPLETED)
        self.assertContains(self.client.get(detail), "1 created")
        self.assertContains(self.client.get(detail), "1 available for download")

        url = reverse("profiles:import-credentials", args=[batch.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {"password": "incorrect"}).status_code, 409)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin)
        self.assertEqual(csrf_client.post(url, {"password": ADMIN_PASSWORD}).status_code, 403)

        response = self.client.post(url, {"password": ADMIN_PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertIn("sandbox", response["Content-Security-Policy"])
        [receipt] = list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"))))
        secret = receipt["temporary_password"]
        envelope = ImportCredential.objects.get(row__batch=batch)
        self.assertFalse(secret.encode() in bytes(envelope.ciphertext))
        self.assertFalse(secret in str(envelope.row.plan_data))
        self.assertFalse(secret in str(envelope.row.input_data))
        self.assertEqual(ImportCredentialDownload.objects.get(batch=batch).count, 1)
        return receipt["institutional_id"], secret

    def test_student_csv_journey_with_owner_privacy_and_claim(self):
        fields = "student_id first_name last_name date_of_birth gender nationality account_email".split()
        batch, detail = self.stage_web(
            "students", "fictional.csv", STUDENT_CSV, {name: name for name in fields},
        )
        self.client.force_login(self.other_admin)
        response = self.client.get(detail)
        self.assertContains(response, "Awaiting confirmation")
        self.assertNotContains(response, "0000000042")
        self.assertEqual(self.client.get(reverse("profiles:import-report", args=[batch.pk, "summary"])).status_code, 404)
        self.client.force_login(self.admin)
        identifier, secret = self.run_receipt(batch, detail)
        self.assertEqual(identifier, "0000000042")
        self.assert_claim_and_login(identifier, secret)
        url = reverse("profiles:import-credentials", args=[batch.pk])
        self.assertEqual(self.client.post(url, {"password": ADMIN_PASSWORD}).status_code, 409)

    def test_similar_student_and_staff_ids_receive_separate_import_credentials(self):
        student_csv = (
            b"student_id,first_name,last_name,date_of_birth,gender,nationality\n"
            b"STU906,Test,Student,2004-01-01,M,GH\n"
        )
        staff_csv = (
            b"staff_id,first_name,last_name,date_of_birth,gender\n"
            b"STF906,Test,Employee,2003-01-01,M\n"
        )
        receipts = []
        for kind, content, fields, defaults in (
            ("students", student_csv, "student_id first_name last_name date_of_birth gender nationality", {}),
            ("staff", staff_csv, "staff_id first_name last_name date_of_birth gender", {"building_id": self.building.pk}),
        ):
            batch, detail = self.stage_web(
                kind, "fictional.csv", content, {name: name for name in fields.split()}, defaults=defaults,
            )
            receipts.append(self.run_receipt(batch, detail))

        (student_id, student_secret), (staff_id, staff_secret) = receipts
        self.assertEqual((student_id, staff_id), ("STU906", "STF906"))
        student = Student.objects.get(student_id=student_id).user
        staff = Staff.objects.get(staff_id=staff_id).user
        self.assertTrue(student.date_of_birth == date(2004, 1, 1))
        self.assertTrue(staff.date_of_birth == date(2003, 1, 1))
        self.assertTrue(student.check_password(student_secret))
        self.assertTrue(staff.check_password(staff_secret))
        claim = reverse("accounts:verify-credentials")
        for identifier, wrong_secret in ((student_id, staff_secret), (staff_id, student_secret)):
            recipient = Client()
            response = recipient.post(claim, {"identifier": identifier, "temp_password": wrong_secret})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(b"Invalid institutional ID or temporary password." in response.content)
            self.assertNotIn("claim_user_id", recipient.session)
        for account in (student, staff):
            current = User.objects.get(pk=account.pk)
            self.assertFalse(current.is_claimed)
            self.assertTrue(current.password == account.password)

    def test_staff_xlsx_explicit_worksheet_and_building_default_then_claim(self):
        workbook = Workbook()
        workbook.active.title = "Instructions"
        sheet = workbook.create_sheet("Fictional staff")
        fields = "staff_id first_name last_name date_of_birth gender".split()
        sheet.append(fields)
        sheet.append(["STAFF-TEST", "Test", "Employee", date(2004, 1, 1), "M"])
        output = BytesIO()
        workbook.save(output)
        workbook.close()

        batch, detail = self.stage_web(
            "staff", "fictional.xlsx", output.getvalue(), {name: name for name in fields},
            sheet="Fictional staff", defaults={"building_id": self.building.pk},
        )
        identifier, secret = self.run_receipt(batch, detail)
        staff = Staff.objects.get(staff_id=identifier)
        self.assertEqual(staff.building, self.building)
        self.assert_claim_and_login(identifier, secret)

    def test_partial_confirmation_replay_and_csv_formula_safety(self):
        batch = stage(self.admin, STUDENT_CSV + b" =1+1,,,,,,\n")
        self.assertEqual((batch.valid_rows, batch.invalid_rows), (1, 1))
        with self.assertRaises(ValidationError):
            confirm(self.admin, batch)
        confirm(self.admin, batch, approve_partial=True)
        with self.assertRaises(ConflictError):
            confirm(self.admin, batch, approve_partial=True)
        call_command("process_profile_imports", stdout=StringIO())
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.COMPLETED_WITH_ERRORS)
        self.assertEqual(batch.processed_rows, 1)
        correction = self.client.get(reverse("profiles:import-report", args=[batch.pk, "correction"]))
        self.assertIn(b"'=1+1", correction.content.replace(b" ", b""))

    def test_key_and_envelope_failures_are_retryable_without_writes(self):
        batch = stage(self.admin)
        confirm(self.admin, batch)
        for bad_key in (None, "invalid"):
            with override_settings(PROFILE_IMPORT_CREDENTIAL_KEY=bad_key):
                with self.assertRaises(CredentialKeyError):
                    process_next_row(batch.pk, self.admin)

        with patch("apps.profiles.bulk_import.execution.persist_credential", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                process_next_row(batch.pk, self.admin)
        self.assertFalse(Student.objects.filter(student_id="0000000042").exists())
        self.assertFalse(User.objects.filter(email="fictional42@example.test").exists())
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.QUEUED)
        self.assertEqual(batch.rows.get().status, ImportBatchRow.Status.VALID)
        self.assertTrue(process_next_row(batch.pk, self.admin))
        self.assertFalse(process_next_row(batch.pk, self.admin))
        self.assertFalse(process_next_row(batch.pk, self.admin))
        self.assertEqual(ImportCredential.objects.filter(row__batch=batch).count(), 1)

    def test_combines_personal_and_academic_updates_then_verifies_skip(self):
        initial = stage(self.admin)
        confirm(self.admin, initial)
        call_command("process_profile_imports", stdout=StringIO())
        source = (
            "student_id,first_name,academic_year,program_code,enrollment_start_date,"
            "year_of_study,campus_id,campus_start_date\n"
            f"0000000042,Changed,{self.year.name},{self.program.code},{self.today},,"
            f"{self.campus.pk},{self.today}\n"
        ).encode()
        batch = stage(self.admin, source, mode=ImportBatch.OperationMode.UPDATE_ONLY)
        row = batch.rows.get()
        self.assertEqual(row.planned_action, "UPDATE", row.validation_errors)
        confirm(self.admin, batch)
        self.assertTrue(process_next_row(batch.pk, self.admin))
        self.assertFalse(process_next_row(batch.pk, self.admin))
        student = Student.objects.get(student_id="0000000042")
        self.assertEqual(student.first_name, "Changed", batch.rows.get().result_message)
        self.assertTrue(StudentEnrollment.objects.filter(student=student, program=self.program).exists())
        self.assertTrue(StudentAssignCampus.objects.filter(student=student, campus=self.campus).exists())
        self.assertFalse(ImportCredential.objects.filter(row__batch=batch).exists())
        timestamp = student.updated_at

        replay = stage(self.admin, source, mode=ImportBatch.OperationMode.UPDATE_ONLY)
        self.assertEqual(replay.rows.get().planned_action, "SKIP")
        confirm(self.admin, replay)
        call_command("process_profile_imports", stdout=StringIO())
        replay.refresh_from_db()
        student.refresh_from_db()
        self.assertEqual(replay.skipped_rows, 1)
        self.assertEqual(student.updated_at, timestamp)

    def test_combined_row_rolls_back_academic_changes_on_personal_write_failure(self):
        initial = stage(self.admin)
        confirm(self.admin, initial)
        call_command("process_profile_imports", stdout=StringIO())
        source = (
            "student_id,first_name,academic_year,campus_id,campus_start_date\n"
            f"0000000042,Changed,{self.year.name},{self.campus.pk},{self.today}\n"
        ).encode()
        batch = stage(self.admin, source, mode=ImportBatch.OperationMode.UPDATE_ONLY)
        self.assertEqual(batch.rows.get().planned_action, "UPDATE")
        confirm(self.admin, batch)
        with patch(
            "apps.profiles.bulk_import.execution._apply_student_changes",
            side_effect=ConflictError("The profile correction failed."),
        ):
            self.assertTrue(process_next_row(batch.pk, self.admin))
        self.assertFalse(process_next_row(batch.pk, self.admin))
        student = Student.objects.get(student_id="0000000042")
        self.assertEqual(student.first_name, "Test")
        self.assertFalse(StudentAssignCampus.objects.filter(student=student).exists())
        batch.refresh_from_db()
        self.assertEqual(batch.failed_rows, 1)

    def test_import_upload_boundary_rejects_oversized_request(self):
        response = self.client.post(
            reverse("profiles:import-configure", args=["students"]),
            {
                "operation_mode": ImportBatch.OperationMode.CREATE_ONLY,
                "purpose": ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
            },
        )
        upload = response.url
        response = self.client.post(
            upload, {"roster": SimpleUploadedFile("large.csv", b"x" * (11 * 1024 * 1024))},
        )
        self.assertEqual(response.status_code, 413)
        self.assertFalse(ImportUpload.objects.get().content)

    def test_ready_creation_writes_dated_academic_placement(self):
        source = (
            "student_id,first_name,last_name,date_of_birth,gender,nationality,"
            "admission_status,eligibility_status,academic_year,campus_id,campus_start_date,building_id\n"
            f"0000000042,Ready,Student,2004-01-01,M,GH,ACCEPTED,ELIGIBLE,"
            f"{self.year.name},{self.campus.pk},{self.today},{self.building.pk}\n"
        ).encode()
        batch = stage(
            self.admin, source, purpose=ImportBatch.OnboardingPurpose.ACCOMMODATION_READY,
            expected_check_in=self.today + timedelta(days=1),
        )
        row = batch.rows.get()
        self.assertEqual(row.planned_action, "CREATE", row.validation_errors)
        confirm(self.admin, batch)
        self.assertTrue(process_next_row(batch.pk, self.admin))
        self.assertFalse(process_next_row(batch.pk, self.admin))
        batch.refresh_from_db()
        self.assertEqual(batch.created_rows, 1, batch.rows.get().result_message)
        self.assertTrue(StudentAssignCampus.objects.filter(
            student__student_id="0000000042", campus=self.campus, academic_year=self.year,
        ).exists())
        self.assertTrue(StudentBuildingPlacement.objects.filter(
            campus_placement__student__student_id="0000000042", building=self.building, start_date=self.today,
        ).exists())

    def test_accommodation_roster_resolves_two_campuses_without_academics(self):
        other = Campus.objects.create(
            university=self.campus.university, name="Yingxi Campus", code="YINGXI",
            address="University Road", city="Taiyuan", province="Shanxi", country="CN",
            timezone="Asia/Shanghai",
        )
        second = Building.objects.create(
            campus=other, building_number="1", name=self.building.name, code=self.building.code,
            student_population=self.building.student_population, gender_policy=self.building.gender_policy,
            max_floors=1, default_bed_configuration=self.building.default_bed_configuration,
        )
        content = (
            "student_id,first_name,last_name,date_of_birth,gender,nationality,campus,building\n"
            "0000000042,First,Student,2004-01-01,M,GH,明向校区,Dormitory A\n"
            "0000000043,Second,Student,2004-01-01,M,GH,YINGXI,DORM-A\n"
        ).encode()
        fields = {column: column for column in content.decode().splitlines()[0].split(",")}
        batch, detail = self.stage_web(
            "students", "fictional-accommodation.csv", content, fields,
            defaults={
                "purpose": ImportBatch.OnboardingPurpose.ACCOMMODATION_READY,
                "expected_check_in": self.today + timedelta(days=1),
                "campus_start_date": self.today, "campus_id": self.campus.pk,
                "university_context": self.campus.university_id,
                "reference_mappings": "明向校区 = MAIN",
            },
        )
        preview = self.client.get(detail)
        for label in ("Main Campus", "Yingxi Campus", "Dormitory A", "Admission Accepted", "Housing eligibility Eligible"):
            self.assertContains(preview, label)
        self.assertEqual(batch.valid_rows, 2)
        confirm(self.admin, batch)
        call_command("process_profile_imports", stdout=StringIO())
        batch.refresh_from_db()
        self.assertEqual(batch.created_rows, 2)
        for identifier, building in (("0000000042", self.building), ("0000000043", second)):
            student = Student.objects.get(student_id=identifier)
            self.assertFalse(student.user.is_claimed)
            self.assertEqual(student.admission_status, Student.AdmissionStatus.ACCEPTED)
            self.assertEqual(student.eligibility_status, Student.EligibilityStatus.ELIGIBLE)
            placement = StudentAssignCampus.objects.get(student=student)
            self.assertEqual(placement.campus_id, building.campus_id)
            self.assertIsNone(placement.academic_year_id)
            self.assertIsNone(placement.campus_arrival_date)
            self.assertEqual(placement.building_placements.get().building, building)
        self.assertFalse(StudentEnrollment.objects.exists())
        self.assertFalse(Assignment.objects.exists())
        self.assertFalse(BookingRequest.objects.exists())
        self.assertFalse(BookingHold.objects.exists())

    def test_standard_roster_students_share_housing_workflows_at_each_academic_level(self):
        from apps.accommodations.models import Floor
        from apps.accommodations.services.room_service import RoomService
        from apps.assignments.services.transfer_service import TransferService
        from apps.assignments.tests import allocation_url, make_staff
        from apps.bookings.services.booking_period_service import create_booking_period
        from apps.bookings.services.booking_service import BookingService
        from apps.profiles.student.services.academic_reference_service import update_academic_reference
        from apps.profiles.student.services.enrollment_service import EnrollmentService

        destination_campus = Campus.objects.create(
            university=self.campus.university, code="WEST", name="West Campus",
            country="CN", timezone=self.campus.timezone,
        )
        destination_building = Building.objects.create(
            campus=destination_campus, building_number="1", code=self.building.code,
            name=self.building.name, max_floors=1, gender_policy=self.building.gender_policy,
            student_population=self.building.student_population,
            default_bed_configuration=self.building.default_bed_configuration,
        )
        rooms = [
            RoomService.create_room(actor=self.admin, floor=Floor.objects.create(
                building=building, floor_number=1, max_rooms_per_floor=2,
            ))
            for building in (self.building, destination_building)
        ]
        source_room, destination_room = rooms
        exact_bed = source_room.beds.get(position=2)
        move_bed = destination_room.beds.get(position=1)
        staff = make_staff("A5RSTAFF", self.building, Staff.Role.BUILDING_STAFF)
        manager = make_staff("A5RMGR", self.building, Staff.Role.BUILDING_MANAGER)
        source_client = Client()
        source_client.force_login(staff)
        manager_client = Client()
        manager_client.force_login(manager)

        now = timezone.now()
        today = timezone.localdate(now, ZoneInfo(self.campus.timezone))
        period = create_booking_period(
            actor=self.admin, building_id=self.building.pk, name="Fictional intake",
            academic_year=self.year, opens_at=now - timedelta(hours=1),
            closes_at=now + timedelta(hours=1),
        )
        previous_year = AcademicYear.objects.create(
            name="Earlier cohort", start_date=self.today - timedelta(days=400),
            end_date=self.today - timedelta(days=6),
        )
        program = Program.objects.create(
            code="A5R-EX", name="Fictional exchange", program_type=Program.ProgramType.EXCHANGE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
        )

        def snapshot_housing(student):
            return tuple(list(query.order_by("pk").values()) for query in (
                student.campus_assignments.all(),
                StudentBuildingPlacement.objects.filter(campus_placement__student=student),
                Assignment.objects.filter(student=student),
            ))

        def checkout(client, reviewer, occupied):
            detail = allocation_url("assignment-detail", occupied.pk)
            self.assertRedirects(client.post(allocation_url("checkout-request", occupied.pk), {
                "requested_checkout_date": today, "reason": "Fictional departure",
            }), detail)
            request = occupied.checkout_requests.get()
            self.assertRedirects(reviewer.post(allocation_url("checkout-decide", occupied.pk, request.pk), {
                "approve": "approve", "departure_confirmed": "yes",
            }), detail)
            occupied.refresh_from_db()
            self.assertEqual(occupied.status, Assignment.Status.CHECKED_OUT)
            self.assertTrue(occupied.bed.room.available_beds.filter(pk=occupied.bed_id).exists())

        for index, academic_level in enumerate(("none", "basic", "formal"), start=1):
            with self.subTest(academic_level=academic_level):
                identifier = f"{index:010}"
                fields = (
                    "student_id", "first_name", "middle_name", "last_name", "date_of_birth",
                    "gender", "nationality", "account_email", "campus", "building", "campus_start_date",
                )
                content = (
                    f"{','.join(fields)}\n"
                    f"{identifier},Fictional,,Boarder,2004-01-01,M,GH,,MAIN,Dormitory A,"
                    f"{today - timedelta(days=2)}\n"
                ).encode()
                batch, detail = self.stage_web(
                    "students", "fictional-accommodation.csv", content, {field: field for field in fields},
                    defaults={
                        "purpose": ImportBatch.OnboardingPurpose.ACCOMMODATION_READY,
                        "university_context": self.campus.university_id,
                        "expected_check_in": today,
                    },
                )
                delivered_id, secret = self.run_receipt(batch, detail)
                self.assertEqual(delivered_id, identifier)
                client = self.assert_claim_and_login(delivered_id, secret)
                student = Student.objects.get(student_id=identifier)
                self.assertTrue(student.user.is_claimed)
                self.assertEqual(student.current_campus_assignment.campus, self.campus)
                self.assertIsNone(student.current_campus_assignment.academic_year_id)
                self.assertEqual(student.current_building_placement.building, self.building)
                self.assertIsNone(student.current_enrollment)
                self.assertFalse(hasattr(student, "academic_reference"))
                self.assertFalse(Assignment.objects.filter(student=student).exists())

                if academic_level == "basic":
                    update_academic_reference(actor=self.admin, student=student, values={"program_id": program.pk})
                elif academic_level == "formal":
                    enrollment = EnrollmentService.create_enrollment(
                        actor=self.admin, student=student, program=program, academic_year=previous_year,
                        start_date=previous_year.start_date, year_of_study=1,
                    )

                allocation_entry = allocation_url("allocation-new")
                allocation_payload = {
                    "campus": self.building.campus_id, "building_id": self.building.pk, "method": "AUTOMATIC", "students": [student.pk],
                    "expected_check_in": today, "check_in_deadline": today,
                    "grace_period_days": 2,
                }
                allocation_review = source_client.post(allocation_entry, {**allocation_payload, "action": "configure_method"})
                self.assertEqual(source_client.post(allocation_entry, {
                    **allocation_payload, "action": "confirm_reserve",
                    "exact_review": allocation_review.context["review"]["exact_snapshot"],
                }).status_code, 302)
                allocated = Assignment.objects.get(student=student, status=Assignment.Status.RESERVED)
                self.assertEqual(allocated.allocation_member.allocation_request.allocation_strategy, "AUTOMATIC")
                self.assertRedirects(source_client.post(allocation_url("assignment-check-in", allocated.pk), {"arrival_confirmed": "on"}),
                                     allocation_url("assignment-detail", allocated.pk))
                checkout(client, manager_client, allocated)

                booking_url = reverse("bookings:student_booking_create")
                selection = {
                    "room_id": source_room.pk, "period_id": period.pk, "planned_check_in": today,
                    f"bed_{student.pk}": exact_bed.pk,
                }
                review = client.post(booking_url, {**selection, "review_selection": "1"})
                self.assertContains(review, "Review booking")
                self.assertEqual(client.post(booking_url, {
                    **selection, "selection_token": review.context["selection_token"],
                }).status_code, 302)
                booking = BookingRequest.objects.get(applicant=student)
                self.assertEqual(BookingHold.objects.get(participant__booking=booking).bed_id, exact_bed.pk)
                BookingService.approve_solo(
                    actor=manager, booking_id=booking.pk, check_in_deadline=today,
                )
                reserved = Assignment.objects.get(student=student, status=Assignment.Status.RESERVED)
                self.assertEqual(reserved.bed_id, exact_bed.pk)
                self.assertEqual(reserved.allocation_member.allocation_request.booking_request_id, booking.pk)
                self.assertFalse(BookingHold.objects.filter(participant__booking=booking, closed_at__isnull=True).exists())

                before = snapshot_housing(student)
                if academic_level == "basic":
                    reference = update_academic_reference(
                        actor=self.admin, student=student, values={"year_of_study": 2},
                    )
                    self.assertEqual(reference.year_of_study, 2)
                elif academic_level == "formal":
                    enrollment = EnrollmentService.create_progression(
                        actor=self.admin, source_enrollment=enrollment, program=program,
                        academic_year=self.year, start_date=self.today, year_of_study=2,
                    )
                    self.assertEqual(enrollment.progressions.get().year_of_study, 2)
                self.assertEqual(snapshot_housing(student), before)

                self.assertRedirects(source_client.post(allocation_url("assignment-check-in", reserved.pk), {"arrival_confirmed": "on"}),
                                     allocation_url("assignment-detail", reserved.pk))
                reserved.refresh_from_db()
                self.assertEqual(reserved.status, Assignment.Status.CHECKED_IN)
                transfer = TransferService.request_transfer(
                    actor=self.admin, source_assignment=reserved, destination_bed=move_bed,
                    reason="Fictional campus move", requested_move_date=today, authorize_placement=True,
                )
                TransferService.approve_transfer(actor=self.admin, transfer_request=transfer, approved_move_date=today)
                reserved.refresh_from_db()
                self.assertEqual(reserved.status, Assignment.Status.CHECKED_IN)
                self.assertEqual(student.current_campus_assignment.campus, self.campus)
                TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True)
                reserved.refresh_from_db()
                self.assertEqual(reserved.status, Assignment.Status.CHECKED_OUT)
                self.assertEqual(student.current_campus_assignment.campus, destination_campus)
                self.assertEqual(student.current_building_placement.building, destination_building)
                moved = Assignment.objects.get(transfer_request=transfer, status=Assignment.Status.CHECKED_IN)
                self.assertEqual(moved.bed_id, move_bed.pk)

                if academic_level == "formal":
                    before = snapshot_housing(student)
                    completed = EnrollmentService.complete_enrollment(
                        actor=self.admin, enrollment=enrollment, end_date=self.today,
                    )
                    self.assertEqual(completed.enrollment_status, StudentEnrollment.EnrollmentStatus.COMPLETED)
                    self.assertEqual(snapshot_housing(student), before)
                checkout(client, self.client, moved)

    def test_update_only_context_resolves_missing_placement_for_restricted_student(self):
        account = User.objects.create_student(date_of_birth=date(2004, 1, 1), password="FictionalPassword!")
        account.accountStatus = User.AccountStatus.SUSPENDED
        account.save(update_fields=["accountStatus"])
        student = Student.objects.create(
            user=account, student_id="0000000042", first_name="Test", last_name="Student",
            gender=self.gender, nationality="GH", admission_status=Student.AdmissionStatus.PENDING,
            eligibility_status=Student.EligibilityStatus.SUSPENDED,
        )
        roster = (
            "student_id,campus,building,campus_start_date\n"
            f"0000000042,MAIN,Dormitory A,{self.today}\n"
        ).encode()
        config = {
            "mode": ImportBatch.OperationMode.UPDATE_ONLY,
            "reference_config": {"university_id": self.campus.university_id},
        }
        batch = stage(self.admin, roster, **config)
        row = batch.rows.get()
        self.assertEqual(row.planned_action, "UPDATE", row.validation_errors)
        self.assertEqual(row.plan_data["academic_plan"]["campus_values"]["building_id"], self.building.pk)
        confirm(self.admin, batch)
        self.assertTrue(process_next_row(batch.pk, self.admin))
        student.refresh_from_db()
        self.assertEqual(student.admission_status, Student.AdmissionStatus.PENDING)
        self.assertEqual(student.eligibility_status, Student.EligibilityStatus.SUSPENDED)
        self.assertEqual(student.user.accountStatus, User.AccountStatus.SUSPENDED)
        self.assertEqual(stage(self.admin, roster, **config).rows.get().planned_action, "SKIP")

    def test_student_review_requires_current_configuration_and_reference(self):
        content = (
            "student_id,first_name,last_name,date_of_birth,gender,nationality,campus,building,campus_start_date\n"
            f"0000000042,Test,Student,2004-01-01,M,GH,Campus alias,DORM-A,{self.today}\n"
        ).encode()
        config = {"university_id": self.campus.university_id, "campus_aliases": {"campus alias": self.campus.pk}}
        batch = stage(self.admin, content, reference_config=config)
        self.assertEqual(batch.valid_rows, 1)
        ImportBatch.objects.filter(pk=batch.pk).update(reference_config={"university_id": self.campus.university_id})
        with self.assertRaisesMessage(ConflictError, "batch configuration changed"):
            confirm(self.admin, batch)
        ImportBatch.objects.filter(pk=batch.pk).update(reference_config=config)
        confirm(self.admin, batch)
        Building.objects.filter(pk=self.building.pk).update(name="Renamed while retaining the code")
        self.assertTrue(process_next_row(batch.pk, self.admin))
        self.assertEqual(batch.rows.get().status, ImportBatchRow.Status.FAILED)
        self.assertFalse(Student.objects.filter(student_id="0000000042").exists())

    def test_a51_student_preview_requires_revalidation(self):
        batch = stage(self.admin)
        ImportBatch.objects.filter(pk=batch.pk).update(reviewed_configuration=configuration_digest(batch, legacy=True))
        with self.assertRaisesMessage(ConflictError, "batch configuration changed"):
            confirm(self.admin, batch)
        refreshed = ImportBatchService.validate_batch(
            actor=self.admin, batch_id=batch.pk, expected_revision=batch.preview_revision,
        )
        confirm(self.admin, refreshed)
        self.assertTrue(process_next_row(batch.pk, self.admin))
        self.assertEqual(batch.rows.get().status, ImportBatchRow.Status.CREATED)

    def test_queued_a51_student_review_finishes_without_provisioning(self):
        batch = stage(self.admin)
        confirm(self.admin, batch)
        ImportBatch.objects.filter(pk=batch.pk).update(reviewed_configuration=configuration_digest(batch, legacy=True))
        self.assertTrue(process_next_row(batch.pk, self.admin))
        self.assertFalse(process_next_row(batch.pk, self.admin))
        self.assertEqual(batch.rows.get().status, ImportBatchRow.Status.FAILED)
        self.assertFalse(Student.objects.filter(student_id="0000000042").exists())

    def test_existing_building_policy_change_rejects_reviewed_row(self):
        account = User.objects.create_student(date_of_birth=date(2004, 1, 1), password="FictionalPassword!")
        student = Student.objects.create(
            user=account, student_id="0000000042", first_name="Test", last_name="Student",
            gender=self.gender, nationality="GH", admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
        )
        placement = CampusAssignmentService.assign_student(
            actor=self.admin, student=student, campus=self.campus,
            academic_year=self.year, start_date=self.today, building=self.building, reason="Initial authorization",
        )
        source = b"student_id,first_name\n0000000042,Changed\n"
        batch = stage(
            self.admin, source, mode=ImportBatch.OperationMode.UPDATE_ONLY,
            purpose=ImportBatch.OnboardingPurpose.ACCOMMODATION_READY,
            expected_check_in=self.today + timedelta(days=1),
        )
        self.assertEqual(batch.rows.get().planned_action, "UPDATE")
        confirm(self.admin, batch)
        Building.objects.filter(pk=self.building.pk).update(gender_policy=Building.GenderPolicy.FEMALE_ONLY)
        self.assertTrue(process_next_row(batch.pk, self.admin))
        student.refresh_from_db()
        self.assertEqual(student.first_name, "Test")
        self.assertEqual(batch.rows.get().status, ImportBatchRow.Status.FAILED)
        self.assertTrue(StudentBuildingPlacement.objects.filter(campus_placement=placement).exists())

    def test_authorization_uses_corrected_nationality_in_same_row(self):
        account = User.objects.create_student(date_of_birth=date(2004, 1, 1), password="FictionalPassword!")
        student = Student.objects.create(
            user=account, student_id="0000000042", first_name="Test", last_name="Student",
            gender=self.gender, nationality="CN", admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
        )
        campus_placement = CampusAssignmentService.assign_student(
            actor=self.admin, student=student, campus=self.campus,
            academic_year=self.year, start_date=self.today,
        )
        source = (
            "student_id,nationality,academic_year,campus_id,campus_start_date,building_id\n"
            f"0000000042,GH,{self.year.name},{self.campus.pk},{self.today},{self.building.pk}\n"
        ).encode()
        batch = stage(
            self.admin, source, mode=ImportBatch.OperationMode.UPDATE_ONLY,
            purpose=ImportBatch.OnboardingPurpose.ACCOMMODATION_READY,
            expected_check_in=self.today + timedelta(days=1),
        )
        row = batch.rows.get()
        self.assertEqual(row.planned_action, "UPDATE", row.validation_errors)
        response = self.client.get(reverse("profiles:import-detail", args=[batch.pk]))
        self.assertContains(response, "Authorize building")
        confirm(self.admin, batch)
        self.assertTrue(process_next_row(batch.pk, self.admin))
        row.refresh_from_db()
        self.assertEqual(row.status, ImportBatchRow.Status.UPDATED, row.result_message)
        student.refresh_from_db()
        self.assertEqual(student.nationality.code, "GH")
        self.assertEqual(campus_placement.building_placements.get().building, self.building)

    def test_revocation_and_stale_identity_leave_no_unreviewed_changes(self):
        batch = stage(self.admin)
        confirm(self.admin, batch)
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            process_next_row(batch.pk, self.admin)
        User.objects.filter(pk=self.admin.pk).update(is_active=True)
        account = User.objects.create_student(date_of_birth=date(2004, 1, 1))
        Student.objects.create(
            user=account, student_id="0000000042", first_name="Other", last_name="Student",
            gender=self.gender, nationality="GH",
        )
        call_command("process_profile_imports", stdout=StringIO())
        batch.refresh_from_db()
        self.assertEqual(batch.failed_rows, 1)
        self.assertEqual(Student.objects.get(student_id="0000000042").first_name, "Other")

    def test_reissue_expiry_and_cleanup(self):
        batch = stage(self.admin)
        confirm(self.admin, batch)
        call_command("process_profile_imports", stdout=StringIO())
        student = Student.objects.get(student_id="0000000042")
        account = student.user
        token = CredentialReissueService.confirmation_token(profile=student, account=account)
        CredentialReissueService.reissue(actor=self.admin, profile=student, expected_token=token)
        self.assertFalse(deliver_credentials(actor=self.admin, batch_id=batch.pk, password=ADMIN_PASSWORD))

        queued = stage(self.admin)
        confirm(self.admin, queued)
        expired = timezone.now() - timedelta(days=2)
        ImportBatch.objects.filter(pk=batch.pk).update(completed_at=expired)
        ImportBatch.objects.filter(pk=queued.pk).update(expires_at=expired)
        ImportCredential.objects.filter(row__batch=batch).update(expires_at=expired)
        cleanup_imports()
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.COMPLETED)
        self.assertEqual(batch.rows.get().input_data, {})
        self.assertEqual(batch.rows.get().institutional_id, "")
        self.assertTrue(queued.rows.get().input_data)
        self.assertFalse(ImportCredential.objects.filter(row__batch=batch).exists())


@override_settings(PROFILE_IMPORT_CREDENTIAL_KEY=KEY)
class ProfileImportConcurrencyTests(TransactionTestCase):
    def race(self, *operations):
        self.assertEqual(connection.vendor, "postgresql")
        barrier = Barrier(len(operations))

        def run(operation):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                barrier.wait(timeout=8)
                return operation()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            tasks = [pool.submit(run, operation) for operation in operations]
            return [task.result(timeout=20) for task in tasks]

    def test_competing_validation_confirmation_and_workers_commit_one_row(self):
        admin = User.objects.create_superuser(email="parallel-import@example.test", password=ADMIN_PASSWORD)
        Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        batch = stage(admin)

        def validate():
            try:
                ImportBatchService.validate_batch(
                    actor=admin, batch_id=batch.pk, expected_revision=batch.preview_revision,
                )
            except ConflictError:
                return False
            return True

        self.assertCountEqual(self.race(validate, validate), [True, False])
        batch.refresh_from_db()

        def approve():
            try:
                confirm(admin, batch)
            except ConflictError:
                return False
            return True

        self.assertCountEqual(self.race(approve, approve), [True, False])
        def process():
            return process_next_row(batch.pk, admin)

        self.assertCountEqual(self.race(process, process), [True, False])
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.COMPLETED)
        self.assertEqual(batch.created_rows, 1)
        self.assertEqual(ImportCredential.objects.filter(row__batch=batch).count(), 1)

    def test_worker_and_individual_provisioning_serialize_the_same_identifier(self):
        admin = User.objects.create_superuser(email="batch-admin@example.test", password=ADMIN_PASSWORD)
        individual_admin = User.objects.create_superuser(
            email="individual-admin@example.test", password=ADMIN_PASSWORD,
        )
        gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        batch = stage(admin)
        confirm(admin, batch)

        def provision():
            try:
                IdentityProvisioningService.provision_student(
                    actor=individual_admin, student_id="0000000042",
                    first_name="Individual", last_name="Student",
                    gender=gender, nationality="GH", date_of_birth=date(2004, 1, 1),
                    email="fictional42@example.test",
                )
            except (ConflictError, ValidationError):
                return False
            return True

        _, provisioned_individually = self.race(lambda: process_next_row(batch.pk, admin), provision)
        self.assertFalse(process_next_row(batch.pk, admin))
        batch.refresh_from_db()
        self.assertEqual(Student.objects.filter(student_id="0000000042").count(), 1)
        self.assertEqual(User.objects.filter(email="fictional42@example.test").count(), 1)
        self.assertEqual(batch.failed_rows, int(provisioned_individually))
        self.assertEqual(batch.created_rows, int(not provisioned_individually))
