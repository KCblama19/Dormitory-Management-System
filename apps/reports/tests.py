import csv
import io
from datetime import datetime, timedelta, timezone as datetime_timezone
from time import perf_counter

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.dashboard import bed_metrics
from apps.accommodations.models import Bed, Building, Campus, Floor
from apps.accommodations.services.room_service import RoomService
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_service import TransferService
from apps.assignments.tests import LifecycleFixtures, make_student
from apps.bookings.models import BookingPeriod, BookingRequest
from apps.bookings.tests import BookingFixtures
from apps.profiles.models import ImportBatch


class ReportClient:
    def report(self, key, actor=None, **filters):
        self.client.force_login(actor or self.admin)
        return self.client.get(reverse("reports:report", args=[key]), filters)

    def read_csv(self, response):
        self.assertEqual(response.status_code, 200)
        return list(csv.reader(io.StringIO(b"".join(response.streaming_content).decode("utf-8-sig"))))


class BookingReportTests(ReportClient, BookingFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.set_up_booking_data()
        cls.foreign = Campus.objects.create(
            university=cls.campus.university, name="West Campus", code="WEST", country="US",
            timezone="America/Los_Angeles",
        )
        Campus.objects.filter(pk=cls.campus.pk).update(timezone="Asia/Shanghai")
        cls.empty = Building.objects.create(
            campus=cls.foreign, name="New Hall", code="NEW", building_number="12", max_floors=2,
            default_bed_configuration=cls.building.default_bed_configuration,
        )

    def test_inventory_open_holds_and_zero_capacity(self):
        booking = self.submit(group=True)
        self.accept(booking)
        response = self.report("occupancy")
        self.assertEqual(dict(response.context["summary"])["Held"], 2)
        empty = next(cells for cells, _ in response.context["rows"] if cells[2] == self.empty.name)
        self.assertEqual(empty[3:11], (0,) * 8)
        self.assertEqual(empty[-1], "N/A")
        summary = dict(response.context["summary"])
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM bookings_bookinghold WHERE closed_at IS NULL")
            self.assertEqual(summary["Held"], cursor.fetchone()[0])
        self.assertEqual(summary["Held"], bed_metrics(Bed.objects.all())["held"])
        self.assertEqual(len(self.report("occupancy", breakdown="campus").context["rows"]), 2)

    def test_scope_and_direct_outputs(self):
        for actor in (self.manager, self.staff):
            response = self.report("occupancy", actor)
            self.assertContains(response, self.building.name)
            self.assertNotContains(response, self.empty.name)
            self.assertNotContains(response, "Student accommodation")
            self.assertEqual(self.report("imports", actor, format="csv").status_code, 403)
            self.assertEqual(self.report("students", actor, format="print").status_code, 403)
            self.assertEqual(self.report("occupancy", actor, format="csv", campus=self.foreign.pk).status_code, 403)
            self.assertEqual(self.report("occupancy", actor, format="print", building=self.empty.pk).status_code, 403)
        self.assertEqual(self.report("occupancy", self.organizer.user, format="csv").status_code, 403)
        self.assertEqual(self.report("occupancy", campus=self.campus.pk, building=self.empty.pk).status_code, 400)
        self.assertEqual(self.client.post(reverse("reports:index")).status_code, 405)

    def test_booking_rows_and_inclusive_campus_local_dates(self):
        group = self.submit(group=True)
        floor = Floor.objects.create(building=self.empty, floor_number=1, max_rooms_per_floor=2)
        room = RoomService.create_room(actor=self.admin, floor=floor)
        instant = datetime(2026, 1, 2, 2, tzinfo=datetime_timezone.utc)
        BookingRequest.objects.filter(pk=group.pk).update(submitted_at=instant)
        period = BookingPeriod.objects.create(
            building=self.empty, name="West intake", opens_at=instant - timedelta(days=1),
            closes_at=instant + timedelta(days=1),
        )
        solo = BookingRequest.objects.create(
            applicant=self.competitor, room=room, planned_check_in=self.day, submitted_at=instant,
            expires_at=instant + timedelta(days=1), period=period,
        )
        east = self.report("bookings", from_date="2026-01-02", to_date="2026-01-02")
        west = self.report("bookings", from_date="2026-01-01", to_date="2026-01-01")
        for response, record, affected, offset in ((east, group, 2, "UTC+8"), (west, solo, 1, "UTC-8")):
            [(cells, _)] = response.context["rows"]
            self.assertEqual((cells[0], cells[6]), (record.pk, affected))
            self.assertIn(offset, cells[7])
        self.assertEqual(self.report("bookings", from_date="2026-01-03", to_date="2026-01-02").status_code, 400)
        self.assertEqual(len(self.report("bookings", kind="group").context["rows"]), 1)

    def test_pagination_export_search_and_bounded_queries(self):
        now = timezone.now()
        BookingRequest.objects.bulk_create([
            BookingRequest(applicant=self.organizer, room=self.room, period=self.period, planned_check_in=self.day,
                           submitted_at=now, expires_at=now + timedelta(days=1), closed_at=now,
                           status=BookingRequest.Status.CANCELLED)
            for _ in range(1000)
        ])
        filters = {"campus": self.campus.pk, "building": self.building.pk, "q": self.organizer.student_id}
        self.client.force_login(self.admin)
        url = reverse("reports:report", args=["bookings"])
        start = perf_counter()
        with CaptureQueriesContext(connection) as html_queries:
            page = self.client.get(url, {**filters, "page": 2})
        elapsed_html = perf_counter() - start
        self.assertEqual(len(page.context["rows"]), 25)
        self.assertContains(page, f"campus={self.campus.pk}")
        self.assertContains(page, f"q={self.organizer.student_id}")
        self.assertLess(len(html_queries), 30)
        start = perf_counter()
        with CaptureQueriesContext(connection) as csv_queries:
            rows = self.read_csv(self.client.get(url, {**filters, "format": "csv", "page": 2}))
        self.assertEqual(len(rows), 1001)
        self.assertEqual([str(cells[0]) for cells, _ in page.context["rows"]], [row[0] for row in rows[26:51]])
        self.assertLess(len(csv_queries), 15)
        print(f"Reports fixture (1000 bookings): HTML {len(html_queries)} queries, {elapsed_html:.3f}s; "
              f"CSV {len(csv_queries)} queries, {perf_counter() - start:.3f}s.")
        self.assertEqual(self.client.get(url, {**filters, "format": "print"}).status_code, 422)

    def test_csv_unicode_quotes_multiline_and_formula_guard(self):
        self.organizer.student_id = "000123"
        self.organizer.first_name = '中文, "名"\n第二行'
        self.organizer.last_name = "Example"
        self.organizer.save(update_fields=["student_id", "first_name", "last_name"])
        self.invitee.first_name = "＝FORMULA"
        self.invitee.save(update_fields=["first_name"])
        rows = self.read_csv(self.report("students", format="csv"))
        indexed = {row[0]: row[1] for row in rows[1:]}
        self.assertIn('中文, "名"\n第二行', indexed["000123"])
        self.assertTrue(indexed[self.invitee.student_id].startswith("'＝"))
        self.assertNotIn("Email", rows[0])


class LifecycleReportTests(ReportClient, LifecycleFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_lifecycle_fixtures()

    def test_inventory_commitments_and_student_classification(self):
        assignment = self.reserve()
        other_bed = self.destination(assignment)
        Bed.objects.filter(pk=other_bed.pk).update(status=Bed.Status.MAINTENANCE)
        summary = dict(self.report("occupancy").context["summary"])
        self.assertEqual((summary["Reserved"], summary["Occupied"], summary["Unavailable"]), (1, 0, 1))
        self.assertEqual(summary["Physical occupancy rate"], "0.0%")
        self.assertContains(self.report("students", status="current"), self.student.student_id)
        self.assertNotContains(self.report("students", status="none"), self.student.student_id)
        AssignmentService.check_in(actor=self.staff, assignment=assignment)
        Bed.objects.filter(pk=other_bed.pk).update(status=Bed.Status.RETIRED)
        summary = dict(self.report("occupancy").context["summary"])
        self.assertEqual((summary["Occupied"], summary["Reserved"], summary["Retired"]), (1, 0, 1))
        self.assertEqual(summary["Physical occupancy rate"], "100.0%")

    def test_allocation_methods_and_reservation_outcomes(self):
        self.reserve()
        for method in (AllocationRequest.AllocationStrategy.MANUAL, AllocationRequest.AllocationStrategy.RECOMMENDED):
            student = make_student(f"R-{method[:4]}", self.building.campus, self.year)
            proposal = AllocationRequest.objects.create(
                allocation_strategy=method, building=self.building, requested_by=self.staff,
                status=AllocationRequest.Status.AWAITING_CONFIRMATION,
                request_type=AllocationRequest.RequestType.INDIVIDUAL,
                expected_check_in=self.day, check_in_deadline=self.day,
            )
            proposal.members.create(student=student)
        for method, count in (("AUTOMATIC", 1), ("MANUAL", 0), ("RECOMMENDED", 0)):
            term = self.student.student_id if method == "AUTOMATIC" else f"R-{method[:4]}"
            [(cells, _)] = self.report("allocations", kind=method, q=term).context["rows"]
            self.assertEqual(cells[7:9], (1, count))

    def test_arrivals_and_transfer_completion(self):
        assignment = self.reserve()
        yesterday = self.day - timedelta(days=1)
        Assignment.objects.filter(pk=assignment.pk).update(expected_check_in=yesterday, check_in_deadline=yesterday)
        assignment.refresh_from_db()
        self.assertContains(self.report("arrivals", status="overdue"), str(assignment.pk))
        self.assertContains(self.report("arrivals", status="expected_arrival"), str(assignment.pk))
        checked = AssignmentService.check_in(actor=self.staff, assignment=assignment)
        self.assertContains(self.report("arrivals", status="check_in"), str(checked.pk))
        transfer = self.transfer(checked)
        approved = TransferService.approve_transfer(actor=self.manager, transfer_request=transfer,
                                                    approved_move_date=self.day)
        [(cells, _)] = self.report("transfers").context["rows"]
        self.assertEqual((cells[13], cells[17]), ("Approved", ""))
        TransferService.complete_transfer(actor=self.manager, transfer_request=approved, move_confirmed=True)
        [(cells, _)] = self.report("transfers").context["rows"]
        self.assertEqual(cells[13], "Completed")
        self.assertTrue(cells[17])
        self.assertContains(self.report("arrivals", status="check_out"), str(checked.pk))

    def test_imports_safe_columns_and_native_print(self):
        batch = ImportBatch.objects.create(
            created_by=self.admin, kind=ImportBatch.Kind.STUDENTS, operation_mode=ImportBatch.OperationMode.CREATE_ONLY,
            total_rows=7, valid_rows=7, created_rows=4, updated_rows=1, failed_rows=1, skipped_rows=1,
            source_filename="sensitive-source.csv", status=ImportBatch.Status.COMPLETED_WITH_ERRORS,
        )
        print_view = self.report("imports", format="print", kind=ImportBatch.Kind.STUDENTS)
        self.assertContains(print_view, "Reporting scope")
        self.assertContains(print_view, str(batch.pk))
        self.assertNotContains(print_view, "sensitive-source.csv")
        table = self.read_csv(self.report("imports", format="csv", q=str(batch.pk)))
        self.assertEqual(table[1][-4:], ["7", "5", "1", "1"])
        self.assertNotIn("sensitive-source.csv", str(table))
