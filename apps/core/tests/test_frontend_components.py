"""
Regression tests for shared frontend components.

I verify template rendering and presentation behavior without
requiring domain-specific database records.
"""

from html import unescape

from django import forms
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase


class FrontendComponentTests(SimpleTestCase):
    """Verify shared template components."""

    def test_status_renders_semantic_tone(self) -> None:
        """A status displays its supplied label and semantic tone."""
        html = render_to_string(
            "includes/status.html",
            {
                "label": "Pending review",
                "tone": "warning",
            },
        )

        self.assertIn("Pending review", html)
        self.assertIn('data-tone="warning"', html)

    def test_metric_preserves_zero_value(self) -> None:
        """Zero is a valid metric and must not appear as missing."""
        html = render_to_string(
            "includes/metric.html",
            {
                "label": "Pending requests",
                "value": 0,
            },
        )

        self.assertIn("Pending requests", html)

        self.assertRegex(
            html,
            r'class="dms-metric-value">\s*0\s*</div>',
        )

    def test_form_field_displays_validation_errors(self) -> None:
        """An invalid field retains its label and validation errors."""

        class ExampleForm(forms.Form):
            name = forms.CharField(label="Building name", help_text="Use the official name.")

        form = ExampleForm(data={"name": ""})

        html = render_to_string(
            "includes/form_field.html",
            {"field": form["name"]},
        )

        self.assertIn("Building name", html)
        self.assertIn("has-errors", html)
        self.assertIn("This field is required.", html)
        self.assertIn('aria-invalid="true"', html)
        self.assertIn('aria-describedby="id_name_helptext id_name_error"', html)
        self.assertIn('id="id_name_error"', html)

    def test_long_form_summary_links_only_to_visible_fields(self) -> None:
        class ExampleForm(forms.Form):
            name = forms.CharField()
            code = forms.CharField()
            location = forms.CharField(required=False)
            notes = forms.CharField(required=False)
            contact = forms.CharField(required=False)
            record = forms.IntegerField(widget=forms.HiddenInput)

        form = ExampleForm(data={"record": "not-an-id"})
        html = render_to_string("includes/form_errors.html", {"form": form})

        self.assertIn("dms-error-summary", html)
        self.assertIn('href="#id_name"', html)
        self.assertIn('href="#id_code"', html)
        self.assertNotIn('href="#id_record"', html)
        self.assertEqual(html.count("Enter a whole number."), 1)

    def test_form_errors_displays_non_field_errors(self) -> None:
        """Form-level validation errors remain visible."""

        class ExampleForm(forms.Form):
            name = forms.CharField()

            def clean(self) -> dict:
                cleaned_data = super().clean()

                if cleaned_data.get("name") == "Invalid":
                    raise forms.ValidationError(
                        "This operation is not permitted."
                    )

                return cleaned_data

        form = ExampleForm(data={"name": "Invalid"})

        html = render_to_string(
            "includes/form_errors.html",
            {"form": form},
        )

        self.assertIn(
            "This operation is not permitted.",
            html,
        )

    def test_empty_state_without_action_has_no_link(self) -> None:
        """An empty state must not create a placeholder action."""
        html = render_to_string(
            "includes/empty_state.html",
            {
                "title": "No pending requests",
                "description": "New requests will appear here.",
            },
        )

        self.assertIn("No pending requests", html)
        self.assertNotIn("<a ", html)

    def test_pagination_preserves_search_and_filters(self) -> None:
        """Changing pages retains the directory's filter parameters."""
        paginator = Paginator(list(range(30)), 10)

        request = RequestFactory().get(
            "/?status=pending&search=John&page=2"
        )

        html = render_to_string(
            "includes/pagination.html",
            {"page_obj": paginator.page(2)},
            request=request,
        )

        decoded_html = unescape(html)

        self.assertIn(
            "?status=pending&search=John&page=1",
            decoded_html,
        )

        self.assertIn(
            "?status=pending&search=John&page=3",
            decoded_html,
        )

    def test_workflow_progress_identifies_current_step(self) -> None:
        """Only the current workflow step receives aria-current."""
        steps = [
            {"label": "Credentials", "state": "completed"},
            {"label": "Identity", "state": "current"},
            {"label": "Password", "state": "upcoming"},
        ]

        html = render_to_string(
            "includes/workflow_progress.html",
            {
                "steps": steps,
                "current_step": 2,
            },
        )

        self.assertIn("Step 2 of 3", html)
        self.assertIn("Identity", html)
        self.assertEqual(
            html.count('aria-current="step"'),
            1,
        )
