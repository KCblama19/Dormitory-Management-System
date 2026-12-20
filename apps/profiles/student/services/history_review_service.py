import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from apps.core.audit.services import record
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.models import AcademicHistoryReview, Student, StudentAssignCampus, StudentEnrollment


def history_review_pair(*, actor, kind, primary_id, annual_id, lock=False):
    """Load review evidence in deterministic order and reject unsupported consolidations."""
    if not AcademicPolicy.is_global_admin(actor):
        raise PermissionDenied("Only global administrators can reconcile academic histories.")
    model = {"campus": StudentAssignCampus, "enrollment": StudentEnrollment}.get(kind)
    if model is None or primary_id == annual_id:
        raise ValidationError("Choose two distinct records of the same type.")
    queryset = model.objects
    if lock:
        student_id = queryset.filter(pk=primary_id).values_list("student_id", flat=True).first()
        if not Student.objects.select_for_update().filter(pk=student_id).first():
            raise ConflictError("The source record is unavailable.")
        queryset = queryset.select_for_update()
    rows = list(queryset.filter(pk__in=[primary_id, annual_id]).order_by("pk").values())
    for row in rows:
        row.pop("history_decision_id", None)
    by_id = {row["id"]: row for row in rows}
    if len(rows) != 2:
        raise ConflictError("Both records must still exist.")
    source, annual = by_id[primary_id], by_id[annual_id]
    relationship = "campus_id" if kind == "campus" else "program_id"
    if source["student_id"] != annual["student_id"] or source[relationship] != annual[relationship]:
        raise ConflictError("Different students or relationships require a separate decision.")
    if (
        source["start_date"] > annual["start_date"]
        or annual["academic_year_id"] is None
        or source["academic_year_id"] == annual["academic_year_id"]
    ):
        raise ConflictError("Review the earlier source record and its later annual record.")
    for row in rows:
        if row["end_date"] or row.get("status", row.get("enrollment_status")) != "ACTIVE":
            raise ConflictError("Only overlapping open active records support a continuity decision.")
        if kind == "enrollment" and not row["is_primary"]:
            raise ConflictError("Review the primary enrollments for this student.")
    return json.loads(json.dumps([source, annual], cls=DjangoJSONEncoder))


@transaction.atomic
def confirm_history_review(
    *,
    actor,
    kind,
    primary_id,
    annual_id,
    evidence,
    reason,
):
    """
    Confirm a reviewed annual record against its continuous source.

    The review ledger and the operational history reference must
    remain consistent. Repeating a confirmed decision is safe and
    may restore a missing reference without creating another review.
    """
    actor = current_actor(actor, lock=True)
    current = history_review_pair(
        actor=actor,
        kind=kind,
        primary_id=primary_id,
        annual_id=annual_id,
        lock=True,
    )

    if current != evidence:
        raise ConflictError(
            "The records changed after review. "
            "Reopen the comparison."
        )

    reason = reason.strip()

    if not reason or len(reason) > 255:
        raise ValidationError(
            "Enter the decision reason in 255 characters or fewer."
        )

    field = "placement" if kind == "campus" else "enrollment"

    model = (
        StudentAssignCampus
        if kind == "campus"
        else StudentEnrollment
    )

    pair = {
        f"{field}_id": annual_id,
        f"primary_{field}_id": primary_id,
    }

    reviews = AcademicHistoryReview.objects

    # The student and both academic records are already locked
    # by history_review_pair(). Inspect their operational references
    # before creating or reusing a reconciliation decision.
    references = dict(
        model.objects.filter(
            pk__in=[primary_id, annual_id],
        ).values_list(
            "pk",
            "history_decision_id",
        )
    )

    source_reference = references[primary_id]
    annual_reference = references[annual_id]

    if source_reference is not None:
        raise ConflictError(
            "The selected source record has already been "
            "reconciled into another historical record."
        )

    existing = reviews.filter(**pair).first()

    if existing is not None:
        if annual_reference not in (None, existing.pk):
            raise ConflictError(
                "The annual record has a conflicting "
                "historical decision reference."
            )

        if annual_reference is None:
            # Restore the missing operational reference using
            # the existing authenticated reconciliation decision.
            model.objects.filter(
                pk=annual_id,
                history_decision__isnull=True,
            ).update(
                history_decision=existing,
            )

        return existing

    if annual_reference is not None:
        raise ConflictError(
            "The annual record already references "
            "another historical decision."
        )

    if (
        reviews.filter(
            **{f"{field}_id__in": [primary_id, annual_id]}
        ).exists()
        or reviews.filter(
            **{f"primary_{field}_id": annual_id}
        ).exists()
    ):
        raise ConflictError(
            "A prior review already assigned a different "
            "relationship to these records."
        )

    decision = reviews.create(
        **pair,
        reviewer=actor,
        evidence=current,
        reason=reason,
    )

    # Persist the operational reference in the same transaction
    # as the audit decision. Neither change can commit alone.
    model.objects.filter(
        pk=annual_id,
    ).update(
        history_decision=decision,
    )

    record("academic.history_reviewed", decision, actor=actor, context={"reason_recorded": bool(reason)})
    return decision
