"""Process reviewed import rows using transaction-bound ownership."""

from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError
from apps.core.audit.services import record
from apps.notifications.services import Audience, publish

from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.accounts.models import User
from apps.accommodations.models import Building, Campus
from apps.core.db.identity_locks import lock_institutional_identifier
from apps.core.db.locking import lock_rows
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.bulk_import.academic_updates import _apply_academic_changes, _build_academic_plan
from apps.profiles.bulk_import.batch_service import ImportBatchService, configuration_digest
from apps.profiles.bulk_import.credentials import credential_cipher, persist_credential
from apps.profiles.bulk_import.models import ImportBatch, ImportBatchRow
from apps.profiles.bulk_import.payloads import restore_import_row
from apps.profiles.bulk_import.plan_payloads import matches_reviewed_plan
from apps.profiles.bulk_import.planner import _existing_student_readiness, plan_import
from apps.profiles.bulk_import.preparation import prepare_creation_rows
from apps.profiles.bulk_import.service import ProfilesImportService
from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.bulk_import.updates import (
    _apply_staff_changes,
    _apply_student_changes,
    _build_plan,
    _get_profile,
    _require_admin,
)
from apps.profiles.models import AcademicYear, Program, Staff, Student
from apps.profiles.student.services.academic_reference_service import update_academic_reference
from apps.university.models import University


ACTIVE_BATCHES = (ImportBatch.Status.QUEUED, ImportBatch.Status.PROCESSING)
OUTCOME_COUNTS = {
    ImportBatchRow.Status.CREATED: "created_rows",
    ImportBatchRow.Status.UPDATED: "updated_rows",
    ImportBatchRow.Status.SKIPPED: "skipped_rows",
    ImportBatchRow.Status.FAILED: "failed_rows",
}


def _lock_references(reviewed):
    """Hold the reviewed catalog rows while the planner reads their current values."""
    create = reviewed["creation_state"]
    values = create.get("validated_values", {})
    readiness = reviewed["readiness_state"]
    academic = reviewed["academic_plan"]
    state = academic["expected_state"] if academic else {}
    targets = (reviewed.get("academic_reference_plan") or {}).get("targets", {})
    profile = reviewed["profile_plan"]
    gender_change = profile["changes"].get("gender_id") if profile else None

    references = (
        (AcademicYear, (values.get("academic_year"), state.get("academic_year"),
                        state.get("source_year"), readiness.get("academic_year"), targets.get("admission_cohort"))),
        (Program, (values.get("program_code"), state.get("program"))),
        (University, (create.get("university"), state.get("university"),
                      readiness.get("university"), reviewed.get("reference_context"))),
        (Campus, (create.get("campus"), state.get("campus"), readiness.get("campus"))),
        (Building, (values.get("building_id"), state.get("building"), readiness.get("building"))),
        (Gender, (values.get("gender_id"), readiness.get("gender"), gender_change)),
    )
    for model, snapshots in references:
        to_pk = model._meta.pk.to_python
        pks = [to_pk(item["pk"]) for item in snapshots if item and "pk" in item]
        if gender_change and model is Gender:
            pks.append(to_pk(gender_change["after"]))
        if model is Program:
            for pk in sorted(set(pks)):
                ProgramService.lock_for_enrollment(Program(pk=pk))
        else:
            lock_rows(model, pks, mode="exclusive" if model is Building else "shared")
        if model is Program and targets.get("reference_program"):
            lock_rows(Program, [targets["reference_program"]["pk"]], mode="shared")


@sensitive_variables()
def _execute_row(actor, batch, row):
    kind = batch.kind.lower()
    reviewed = row.plan_data

    source = restore_import_row(row)
    lock_institutional_identifier(row.institutional_id)
    profile = account = None
    creating = row.planned_action == ImportBatchRow.PlannedAction.CREATE
    if creating:
        orphan = reviewed["creation_state"].get("legacy_account")
        if orphan:
            account = User.objects.select_for_update().get(pk=orphan["pk"])
    else:
        profile = _get_profile(kind, row.institutional_id, lock=True)
        account = User.objects.select_for_update().get(pk=profile.user_id)

    _lock_references(reviewed)
    options = {
        "actor": actor,
        "kind": kind,
        "rows": [source],
        "defaults": batch.batch_defaults,
        "reference_config": batch.reference_config,
        "purpose": batch.onboarding_purpose,
        "expected_check_in": batch.expected_check_in,
    }
    current = plan_import(operation_mode=batch.operation_mode, **options).rows[0]
    if (
        current.action != row.planned_action
        or not matches_reviewed_plan(reviewed, current, revision=batch.confirmed_revision)
    ):
        raise ConflictError("The row changed after preview. Validate it in a new import.")

    if creating:
        cipher = credential_cipher() if current.credential_expected else None
        prepared = prepare_creation_rows(**options)[0]
        if not prepared.is_valid:
            raise ConflictError("The reviewed creation is no longer valid.")
        creator = (
            ProfilesImportService._create_student_row if kind == "students"
            else ProfilesImportService._create_staff_row
        )
        outcome = creator(
            actor, prepared.cleaned_data, strict_create=True, reviewed_account=account,
        )
        if outcome.status != "created" or bool(outcome.temporary_password) != current.credential_expected:
            raise ConflictError("The reviewed account outcome has changed.")
        profile = _get_profile(kind, current.identifier)
        if cipher:
            persist_credential(cipher, row, profile, outcome.temporary_password)
        status = ImportBatchRow.Status.CREATED
    elif current.action == "SKIP":
        status = ImportBatchRow.Status.SKIPPED
    else:
        # Both plans were verified against the original profile before either write.
        if current.academic_plan and current.academic_plan.has_changes:
            academic_source = ImportRow(row.row_number, current.academic_plan.source_values)
            academic, data, progression = _build_academic_plan(
                academic_source, profile, account, profile_changes=current.profile_plan.changes,
                reference_config=batch.reference_config,
            )
            if academic != current.academic_plan:
                raise ConflictError("Academic data changed after preview.")
            # Authorization must see the nationality reviewed for this row.
            if kind == "students" and "nationality" in current.profile_plan.changes:
                _apply_student_changes(actor, profile, {"nationality": current.profile_plan.changes["nationality"]})
            _apply_academic_changes(actor, profile, academic, data, progression)

        if current.profile_plan.has_changes:
            apply_changes = _apply_student_changes if kind == "students" else _apply_staff_changes
            changes = dict(current.profile_plan.changes)
            if kind == "students" and current.academic_plan and current.academic_plan.has_changes:
                changes.pop("nationality", None)
            if changes:
                apply_changes(actor, profile, changes)
        status = ImportBatchRow.Status.UPDATED

    if current.academic_reference_plan and current.academic_reference_plan["changes"]:
        update_academic_reference(
            actor=actor, student=profile, values=current.academic_reference_plan["changes"],
        )

    if kind == "students" and batch.onboarding_purpose == ImportBatch.OnboardingPurpose.ACCOMMODATION_READY:
        student = _get_profile(kind, current.identifier)
        identity_source = ImportRow(number=row.row_number, values={"student_id": current.identifier})
        profile_plan = _build_plan(kind, identity_source, student, student.user)
        readiness, _ = _existing_student_readiness(
            student, profile_plan, None, None, batch.expected_check_in,
        )
        if not readiness.ready:
            raise ConflictError("The resulting student is no longer accommodation ready.")

    return status, profile


@transaction.atomic
def process_next_row(batch_id, actor):
    """Commit one outcome, or finalize. A crash releases all locks and retries the row."""
    if connection.vendor != "postgresql":
        raise RuntimeError("Profile import execution requires PostgreSQL.")
    fresh_actor = _require_admin(actor, lock=True)
    batch = ImportBatchService._lock_owned_batch(actor=fresh_actor, batch_id=batch_id)
    if batch.status not in ACTIVE_BATCHES:
        return False
    legacy_review = (
        batch.kind == ImportBatch.Kind.STUDENTS
        and (
            batch.reviewed_configuration == configuration_digest(batch, student_contract=2)
            or (
                not batch.reference_config
                and batch.reviewed_configuration == configuration_digest(batch, legacy=True)
            )
        )
    )
    if (
        batch.confirmed_by_id != fresh_actor.pk
        or not batch.confirmed_at
        or batch.confirmed_revision != batch.preview_revision
        or batch.schema_version != 1
        or (not legacy_review and batch.reviewed_configuration != configuration_digest(batch))
        or (batch.invalid_rows and not batch.partial_approved)
    ):
        raise RuntimeError("Import confirmation is inconsistent. Review the batch before retrying.")

    row = (
        batch.rows.select_for_update().filter(status=ImportBatchRow.Status.VALID)
        .order_by("row_number").first()
    )
    if row is None:
        actual = {field: batch.rows.filter(status=status).count()
                  for status, field in OUTCOME_COUNTS.items()}
        if (
            any(getattr(batch, field) != count for field, count in actual.items())
            or sum(actual.values()) != batch.valid_rows
            or batch.rows.filter(status=ImportBatchRow.Status.INVALID).count() != batch.invalid_rows
            or batch.rows.count() != batch.valid_rows + batch.invalid_rows
        ):
            raise RuntimeError("Import counts are inconsistent. Review the batch before retrying.")
        batch.status = (
            ImportBatch.Status.COMPLETED_WITH_ERRORS if batch.invalid_rows or batch.failed_rows
            else ImportBatch.Status.COMPLETED
        )
        batch.completed_at = timezone.now()
        batch.save()
        record("import.completed", batch, actor=None, context={
            "initiator_id": batch.confirmed_by_id,
            "count": batch.valid_rows + batch.invalid_rows,
            "error_count": batch.invalid_rows + batch.failed_rows,
        })
        if batch.kind == ImportBatch.Kind.STUDENTS:
            publish("import_errors" if batch.status == ImportBatch.Status.COMPLETED_WITH_ERRORS else "import_completed",
                    target=batch.pk, recipients=[batch.created_by_id], audience=Audience.ADMIN)
        return False

    try:
        with transaction.atomic():
            if legacy_review:
                raise ConflictError("Create a new preview for this student import.")
            row.status, profile = _execute_row(fresh_actor, batch, row)
    except PermissionDenied:
        raise
    except ConflictError:
        row.status = ImportBatchRow.Status.FAILED
        row.result_message = "The reviewed state changed. Validate this row in a new import."
    except (ValidationError, DjangoValidationError, NotFoundError, ObjectDoesNotExist):
        row.status = ImportBatchRow.Status.FAILED
        row.result_message = "The reviewed identity or reference data no longer passes validation."
    except IntegrityError as exc:
        # Unique, foreign-key and check violations indicate conflicting row data.
        if getattr(exc.__cause__, "sqlstate", None) not in {"23503", "23505", "23514"}:
            raise
        row.status = ImportBatchRow.Status.FAILED
        row.result_message = "A database constraint conflicts with the reviewed changes."
    else:
        if isinstance(profile, Student):
            row.student = profile
        elif isinstance(profile, Staff):
            row.staff = profile

    row.processed_at = timezone.now()
    row.save()
    field = OUTCOME_COUNTS[row.status]
    setattr(batch, field, getattr(batch, field) + 1)
    batch.status = ImportBatch.Status.PROCESSING
    batch.processing_started_at = batch.processing_started_at or row.processed_at
    batch.save()
    return True
