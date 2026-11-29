"""
Regression tests for workspace date presentation.

I verify timezone selection and local calendar conversion
without depending on the machine's current clock.
"""

from datetime import date, datetime, timezone as datetime_timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from apps.core.templatetags.workspace_tags import get_workspace_date


@override_settings(TIME_ZONE="UTC")
class WorkspaceDateTests(SimpleTestCase):
    """Verify workspace date and timezone selection."""

    def setUp(self) -> None:
        self.fixed_time = datetime(
            2026,
            11,
            29,
            20,
            30,
            tzinfo=datetime_timezone.utc,
        )

        # I freeze the current instant while allowing each test
        # to convert it into its selected workspace timezone.
        clock = patch(
            "apps.core.templatetags.workspace_tags.datetime"
        )

        self.mock_datetime = clock.start()
        self.addCleanup(clock.stop)

        self.mock_datetime.now.side_effect = (
            lambda tz: self.fixed_time.astimezone(tz)
        )

    def test_default_workspace_uses_project_timezone(self) -> None:
        """A workspace without a building uses the project timezone."""
        result = get_workspace_date()

        self.assertEqual(result["date"], date(2026, 11, 29))
        self.assertEqual(result["timezone"], "UTC")
        self.assertEqual(result["source"], "Project default")

    def test_building_workspace_uses_campus_timezone(self) -> None:
        """Building operations use the campus-local calendar."""
        building = SimpleNamespace(
            campus=SimpleNamespace(timezone="Asia/Shanghai"),
        )

        result = get_workspace_date(building)

        self.assertEqual(result["date"], date(2026, 11, 30))
        self.assertEqual(result["timezone"], "Asia/Shanghai")
        self.assertEqual(result["source"], "Campus timezone")

    def test_invalid_campus_timezone_uses_fallback(self) -> None:
        """An invalid timezone must not prevent workspace rendering."""
        building = SimpleNamespace(
            campus=SimpleNamespace(timezone="Invalid/Timezone"),
        )

        result = get_workspace_date(building)

        self.assertEqual(result["timezone"], "UTC")
        self.assertEqual(result["source"], "Project default (fallback)")

    def test_building_without_campus_uses_default(self) -> None:
        """Missing campus context falls back to the project timezone."""
        building = SimpleNamespace(campus=None)

        result = get_workspace_date(building)

        self.assertEqual(result["timezone"], "UTC")
        self.assertEqual(result["source"], "Project default")