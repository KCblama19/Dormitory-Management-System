from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from apps.core.audit.services import record
from apps.core.db.locking import get_locked_instance
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.student.models.academic_reference import StudentAcademicReference
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student


PROGRAM_FIELDS = ("program_id", "year_of_study", "expected_graduation_date")
REFERENCE_FIELDS = (*PROGRAM_FIELDS, "admission_cohort_id")


def academic_reference(student):
    return StudentAcademicReference.objects.filter(student=student).select_related(
        "program__degree", "program__major__department", "admission_cohort",
    ).first()


def has_designated_primary(student):
    # A future-dated primary becomes authoritative without another write.
    return student.enrollments.primary_active().filter(history_decision__isnull=True).exists()


def _record_change(reference, actor, message, *, created=False):
    LogEntry.objects.create(
        user_id=actor.pk,
        content_type=ContentType.objects.get_for_model(reference),
        object_id=str(reference.pk),
        object_repr="Student academic reference",
        action_flag=ADDITION if created else CHANGE,
        change_message=message,
    )


@transaction.atomic
def update_academic_reference(*, actor, student, values, expected_version=None):
    """Apply an explicit patch. A supplied null clears that field."""
    actor = current_actor(actor, lock=True)
    if not AcademicPolicy.can_manage_academic_catalog(actor):
        raise PermissionDenied("You do not have permission to edit academic information.")
    try:
        student = Student.objects.select_for_update().get(pk=student.pk)
    except Student.DoesNotExist as exc:
        raise NotFoundError("The student no longer exists.") from exc

    reference = StudentAcademicReference.objects.filter(student=student).first()
    version = reference.updated_at.isoformat() if reference else ""
    if expected_version is not None and expected_version != version:
        raise ConflictError("Academic information changed. Reopen the form to review the current values.")
    if reference is None:
        reference = StudentAcademicReference(student=student)
    if set(values) - set(REFERENCE_FIELDS):
        raise ValidationError("Unknown academic reference fields.")
    changes = {field: value for field, value in values.items() if getattr(reference, field) != value}
    if not changes:
        return reference if reference.pk else None
    previous = {field: getattr(reference, field) for field in changes}
    try:
        validate_reference_values(student, reference, changes, lock=True)
        reference.updated_by = actor
        reference.full_clean()
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    created = reference.pk is None
    reference.save()
    record("academic.reference_updated", reference, actor=actor,
           context={"student_id": student.pk}, previous=previous, new=changes)
    _record_change(reference, actor, "Updated basic academic information.", created=created)
    return reference


def validate_reference_values(student, reference, values, *, lock=False):
    """Validate a patch against current authority and catalog availability."""
    if student and has_designated_primary(student) and any(field in values for field in PROGRAM_FIELDS):
        raise ValidationError("Use enrollment operations to change program, year of study or graduation.")

    # Enrollment and roster writers lock the year before the program.
    for field, model in (("admission_cohort_id", AcademicYear), ("program_id", Program)):
        pk = values.get(field)
        if pk is None or pk == getattr(reference, field):
            continue
        try:
            record = get_locked_instance(model, pk, mode="shared") if lock else model.objects.get(pk=pk)
        except model.DoesNotExist:
            record = None
        if record is None or not record.is_active:
            raise ValidationError({field.removesuffix("_id"): ["Select an available catalog record."]})

    for field, value in values.items():
        setattr(reference, field, value)
    reference.clean()


def supersede_program_reference(*, actor, student):
    """Clear obsolete facts inside the enrollment writer's student lock."""
    reference = StudentAcademicReference.objects.filter(student=student).first()
    if reference is None or not any(getattr(reference, field) is not None for field in PROGRAM_FIELDS):
        return
    for field in PROGRAM_FIELDS:
        setattr(reference, field, None)
    reference.updated_by = actor
    reference.save(update_fields=(*PROGRAM_FIELDS, "updated_by", "updated_at"))
    _record_change(reference, actor, "Primary enrollment superseded basic program information.")
