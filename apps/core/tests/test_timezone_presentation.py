from datetime import datetime, timezone
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.accommodations.forms.campus_forms import CampusForm
from apps.core.templatetags.workspace_tags import format_campus_arrival, get_workspace_date
from apps.core.timezones import compact_utc_offset, timezone_choices
from apps.university.forms import UniversityForm


class TimezonePresentationTests(SimpleTestCase):
    winter = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 15, 12, tzinfo=timezone.utc)

    def test_timezone_forms_expose_native_picker_fallback(self):
        for field in (UniversityForm()["default_timezone"], CampusForm()["timezone"]):
            with self.subTest(field=field.name):
                html = str(field)
                self.assertIn("<select", html)
                self.assertIn("data-timezone-picker", html)
                self.assertIn('value="Asia/Shanghai"', html)

    def test_compact_offsets_cover_fractional_and_historical_zones(self):
        for zone, instant, expected in (
            ("UTC", self.winter, "UTC+0"),
            ("Asia/Shanghai", self.winter, "UTC+8"),
            ("America/New_York", self.winter, "UTC-5"),
            ("America/New_York", self.summer, "UTC-4"),
            ("Asia/Kolkata", self.winter, "UTC+5:30"),
            ("Asia/Kathmandu", self.winter, "UTC+5:45"),
            ("Africa/Monrovia", datetime(1970, 1, 1, tzinfo=timezone.utc), "UTC-0:44"),
        ):
            with self.subTest(zone=zone, instant=instant):
                self.assertEqual(compact_utc_offset(zone, instant), expected)

    def test_choices_preserve_values_and_recompute_dst(self):
        winter = dict(timezone_choices(self.winter))
        summer = dict(timezone_choices(self.summer))
        self.assertEqual(winter["Asia/Shanghai"], "UTC+8 — Shanghai, China")
        self.assertEqual(winter["Asia/Singapore"], "UTC+8 — Singapore, Singapore")
        self.assertTrue(winter["America/New_York"].startswith("UTC-5 — "))
        self.assertTrue(summer["America/New_York"].startswith("UTC-4 — "))

    def test_arrival_uses_event_offset_and_converts_local_time(self):
        campus = SimpleNamespace(timezone="America/New_York")
        self.assertEqual(format_campus_arrival(self.winter, campus), "15 Jan 2026, 07:00:00 (UTC-5)")
        self.assertEqual(format_campus_arrival(self.summer, campus), "15 Jul 2026, 08:00:00 (UTC-4)")

    def test_workspaces_use_page_then_building_then_student_campus(self):
        shanghai = SimpleNamespace(timezone="Asia/Shanghai")
        kathmandu = SimpleNamespace(timezone="Asia/Kathmandu")
        utc = SimpleNamespace(timezone="UTC")
        building = SimpleNamespace(campus=utc)
        self.assertEqual(get_workspace_date(building, shanghai, kathmandu)["offset"], "UTC+8")
        self.assertEqual(get_workspace_date(building, student_campus=kathmandu)["offset"], "UTC+0")
        self.assertEqual(get_workspace_date(student_campus=kathmandu)["offset"], "UTC+5:45")
