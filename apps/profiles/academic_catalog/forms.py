"""Forms for institutional academic catalog management."""

from django.db.models import Q
from django import forms

from apps.core.forms import StyledFormMixin
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program

def _reject_protected_field_changes(
    form,
    field_names: tuple[str, ...],
    message: str,
) -> None:
    """
    Reject attempts to change protected fields through forged POST data.

    Disabled controls are normally omitted from browser submissions.
    Django also uses their initial values instead of submitted values.
    This check explicitly reports attempts to bypass the restriction.
    """

    if not form.is_bound:
        return

    for field_name in field_names:
        input_name = form.add_prefix(field_name)

        if input_name not in form.data:
            continue

        submitted = form.data.get(input_name)
        original = form.initial.get(field_name)

        if str(submitted or "") != str(original or ""):
            form.add_error(None, message)
            return
        
class DegreeDetailsForm(StyledFormMixin, forms.ModelForm):
    """
    Collect academic degree configuration independently
    of its operational status.

    Activation, deactivation, and deletion are handled
    separately through the domain service.
    """

    class Meta:
        model = Degree

        fields = (
            "code",
            "name",
            "academic_level",
            "duration_years",
        )

class DepartmentDetailsForm(StyledFormMixin, forms.ModelForm):
    """Collect department details independently of operational status."""

    class Meta:
        model = Department
        fields = (
            "code",
            "name",
        )

class MajorDetailsForm(StyledFormMixin, forms.ModelForm):
    """Collect major details without exposing operational status."""

    class Meta:
        model = Major
        fields = (
            "code",
            "name",
            "department",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        departments = Department.objects.active()

        # Existing majors may retain their current department
        # even when that department has become inactive.
        if self.instance.pk:
            departments = Department.objects.filter(
                Q(is_active=True)
                | Q(pk=self.instance.department_id)
            )

        self.fields["department"].queryset = departments.order_by(
            "code",
            "pk",
        )

        self.fields["department"].empty_label = "Select a department"
        
        self.has_programs = bool(
            self.instance.pk
            and self.instance.programs.exists()
        )

        if self.has_programs:
            self.fields["department"].disabled = True

            self.fields["department"].help_text = (
                "This major belongs to existing academic programs "
                "and cannot be moved to another department."
            )
            
    def clean(self):
        cleaned_data = super().clean()

        if self.has_programs:
            _reject_protected_field_changes(
                self,
                ("department",),
                "A major referenced by academic programs "
                "cannot be moved to another department.",
            )

        return cleaned_data
 
class ProgramDetailsForm(StyledFormMixin, forms.ModelForm):
    """Collect academic program details and catalog relationships."""
    
    protected_fields = (
        "program_type",
        "instruction_language",
        "degree",
        "major",
    )
        
    class Meta:
        model = Program
        fields = (
            "code",
            "name",
            "program_type",
            "instruction_language",
            "degree",
            "major",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        degree_filter = Q(is_active=True)

        major_filter = Q(
            is_active=True,
            department__is_active=True,
        )

        # Preserve existing selections when editing a program,
        # even if its related catalog records are now inactive.
        if self.instance.pk:
            if self.instance.degree_id is not None:
                degree_filter |= Q(pk=self.instance.degree_id)

            if self.instance.major_id is not None:
                major_filter |= Q(pk=self.instance.major_id)

        self.fields["degree"].queryset = (
            Degree.objects.filter(degree_filter)
            .order_by("code", "pk")
        )

        self.fields["major"].queryset = (
            Major.objects.filter(major_filter)
            .select_related("department")
            .order_by("department__code", "code", "pk")
        )

        self.fields["degree"].empty_label = "No degree"
        self.fields["major"].empty_label = "No major"

        self.fields["major"].label_from_instance = (
            lambda major: (
                f"{major.code}: {major.name} "
                f"({major.department.code})"
            )
        )  
        
        self.has_enrollment_history = bool(
            self.instance.pk
            and self.instance.student_enrollments.exists()
        )

        if self.has_enrollment_history:
            for field_name in self.protected_fields:
                self.fields[field_name].disabled = True   
    def clean(self):
        cleaned_data = super().clean()

        if self.has_enrollment_history:
            _reject_protected_field_changes(
                self,
                self.protected_fields,
                "The academic structure of a program with "
                "enrollment history cannot be changed.",
            )

        return cleaned_data
