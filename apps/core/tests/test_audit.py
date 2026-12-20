from django.contrib.admin.models import LogEntry, CHANGE
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.audit.selectors import directory
from apps.core.audit.services import record
from apps.core.exceptions import ValidationError
from apps.core.models.audit import AuditRecord
from apps.university.service import UniversityService


class AuditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user(
            username="audit-registrar", email="audit-registrar@example.test", account_type="ADMIN", is_claimed=True,
        )
        cls.university = UniversityService.create_university(
            actor=cls.admin, code="AUD", name="Fictional Audit University", default_timezone="UTC",
        )
        cls.entry = AuditRecord.objects.get(reference=str(cls.university.pk))

    def setUp(self):
        self.client.force_login(self.admin)
        self.index = reverse("audit:index")
        self.detail = reverse("audit:detail", args=[self.entry.pk])

    def test_commit_and_rollback(self):
        self.assertEqual(self.entry.actor_reference, str(self.admin.pk))
        self.assertEqual(self.entry.actor_role, "ADMIN")
        self.assertEqual(self.entry.event, "institution.university_create")
        with self.assertRaises(RuntimeError), transaction.atomic():
            UniversityService.create_university(
                actor=self.admin, code="ROLL", name="Rolled back", default_timezone="UTC",
            )
            raise RuntimeError("abort")
        with self.assertRaises(ValidationError):
            UniversityService.create_university(actor=self.admin, code="", name="Invalid")
        self.assertEqual(AuditRecord.objects.count(), 1)

    def test_identity_and_resource_are_snapshots(self):
        get_user_model().objects.filter(pk=self.admin.pk).update(username="renamed", account_type="STAFF")
        viewer = get_user_model().objects.create_user(username="second-admin", email="second@example.test", account_type="ADMIN", is_claimed=True)
        self.client.force_login(viewer)
        self.university.delete()
        response = self.client.get(self.detail)
        self.assertContains(response, "audit-registrar")
        self.assertContains(response, "Administrator")
        self.assertContains(response, self.entry.reference)
        self.assertNotContains(response, "renamed")

    def test_building_role_remains_historical_after_demotion(self):
        from apps.accommodations.services.room_service import RoomService
        from apps.accommodations.tests import make_hierarchy
        from apps.core.models import Gender
        from apps.profiles.staff.models.staff_models import Staff
        from apps.profiles.staff.services.staff_service import StaffService

        floor = make_hierarchy()
        operator = get_user_model().objects.create_user(
            username="audit-manager", account_type="STAFF", is_claimed=True,
        )
        staff = Staff.objects.create(
            user=operator, staff_id="A-STAFF", first_name="Audit", last_name="Manager",
            building=floor.building, gender=Gender.objects.get(code="M"),
            role=Staff.Role.BUILDING_MANAGER,
        )
        room = RoomService.create_room(actor=operator, floor=floor)
        StaffService.change_role(actor=self.admin, staff=staff, role=Staff.Role.BUILDING_STAFF)
        row = AuditRecord.objects.get(event="inventory.room_created", reference=str(room.pk))
        self.assertEqual(row.actor_role, "BUILDING_MANAGER")
        self.assertEqual(row.building_reference, str(floor.building_id))
        self.assertEqual(row.campus_reference, str(floor.building.campus_id))
        self.client.force_login(operator)
        self.assertEqual(self.client.get(reverse("audit:detail", args=[row.pk])).status_code, 403)

    def test_query_and_instance_mutations_are_denied(self):
        with self.assertRaises(TypeError):
            self.entry.delete()
        with self.assertRaises(TypeError):
            self.entry.save()
        with self.assertRaises(TypeError):
            AuditRecord.objects.filter(pk=self.entry.pk).delete()
        with self.assertRaises(TypeError):
            AuditRecord.objects.filter(pk=self.entry.pk).update(actor_role="STUDENT")
        self.assertEqual(self.client.post(self.detail).status_code, 405)

    def test_anonymous_and_non_global_accounts_cannot_read(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.index).status_code, 302)
        viewer = get_user_model().objects.create_user(
            username="audit-viewer", email="viewer@example.test", account_type="STUDENT", is_staff=True, is_claimed=True,
        )
        for role, status in (("STUDENT", "ACTIVE"), ("STAFF", "ACTIVE"), ("ADMIN", "SUSPENDED")):
            viewer.account_type, viewer.accountStatus = role, status
            viewer.save()
            self.client.force_login(viewer)
            for url in (self.index, self.detail, reverse("audit:legacy-detail", args=[1])):
                with self.subTest(role=role, url=url):
                    response = self.client.get(url, {"q": "registrar", "page": 2})
                    self.assertEqual(response.status_code, 302 if status == "SUSPENDED" else 403)

    def test_system_attribution_typed_context_and_legacy_privacy(self):
        system = record("import.completed", self.university, actor=None,
                        context={"count": 14, "password": "hidden-test-value", "batch_id": "<script>"},
                        new={"approved": False})
        self.assertEqual(system.actor_role, "SYSTEM")
        self.assertEqual(system.context["details"], {"count": 14})
        response = self.client.get(reverse("audit:detail", args=[system.pk]))
        self.assertContains(response, "System")
        self.assertContains(response, "14")
        self.assertNotContains(response, "hidden-test-value")
        legacy = LogEntry.objects.create(
            user=self.admin, action_flag=CHANGE, object_repr="private-legacy-name",
            object_id="<script>old-record</script>", change_message="private-legacy-change",
            content_type=ContentType.objects.get_for_model(self.university),
        )
        response = self.client.get(reverse("audit:legacy-detail", args=[legacy.pk]))
        self.assertContains(response, "Not recorded")
        self.assertNotContains(response, "private-legacy")
        self.assertNotContains(response, "old-record")

    def test_bounded_pagination_and_filter_round_trip(self):
        AuditRecord.objects.bulk_create([
            AuditRecord(event=self.entry.event, resource_type="university",
                        reference=str(number), actor_role="SYSTEM", building_reference="77")
            for number in range(30)
        ])
        # Deliberately tie timestamps to verify the database tie-breaker.
        with connection.cursor() as cursor:
            cursor.execute("UPDATE core_auditrecord SET recorded_at = %s", [timezone.now()])
        criteria = {"q": "university", "category": "institution", "role": "SYSTEM", "building": "77"}
        response = self.client.get(self.index, criteria)
        rows = response.context["rows"]
        self.assertEqual([row["reference"] for row in rows], [str(n) for n in range(29, 4, -1)])
        response = self.client.get(self.index, {**criteria, "page": 2})
        self.assertEqual(len(response.context["rows"]), 5)
        link = reverse("audit:detail", args=[response.context["rows"][0]["pk"]])
        self.assertContains(response, link + "?q=university")
        detail = self.client.get(link, {**criteria, "page": 2})
        self.assertContains(detail, "page=2")

        with CaptureQueriesContext(connection) as queries:
            records = directory(criteria, legacy=False)
            self.assertEqual(records.count(), 30)
            self.assertEqual(len(list(records[:25])), 25)
        self.assertEqual(len(queries), 2)
