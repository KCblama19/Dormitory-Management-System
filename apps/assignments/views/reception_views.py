from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from apps.assignments.lifecycle import eligible_for_arrival, local_date, transfer_actions
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.reception import QUEUES, ReceptionFilters, queue_data
from apps.assignments.selectors import assignments_visible_to
from apps.assignments.services.assignment_service import _campus_local_date, _last_check_in_date
from apps.assignments.services.reception import (
    BATCH_LIMIT, checkout_blocker, confirm_reception, open_transfers, pending_checkouts, review_arrival,
    reviewed_mapping,
)
from apps.core.exceptions import DomainError, ValidationError
from apps.core.policies.assignment_policy import AssignmentPolicy


PAGE_SIZE = 25


def assignment_ids(values):
    if len(values) > BATCH_LIMIT:
        raise ValidationError(f"Select up to {BATCH_LIMIT} assignments.")
    try:
        ids = [UUID(value) for value in values]
    except (ValueError, AttributeError) as exc:
        raise ValidationError("An assignment reference is invalid.") from exc
    if len(set(ids)) != len(ids):
        raise ValidationError("Select each assignment only once.")
    return ids


def scoped_selection(actor, ids):
    by_id = assignments_visible_to(actor).in_bulk(ids)
    if len(by_id) != len(ids):
        raise PermissionDenied("An assignment is outside your scope or no longer exists.")
    return [by_id[pk] for pk in ids]


def describe_row(row, actor, queue):
    if row.status == Assignment.Status.RESERVED:
        today = local_date(row)
        row.last_arrival = _last_check_in_date(row)
        row.early = today < row.expected_check_in
        if row.transfer_request_id:
            row.blocker = "Complete arrival through the transfer workflow."
            transfer = row.transfer_request
            transfer.destination_bed = row.bed
            # The destination row supplies the reverse relationship used by the lifecycle selector.
            transfer.destination_assignment = row
            if transfer_actions(actor, transfer)["complete"]:
                row.transfer_url = reverse("assignments:transfer-complete", args=[transfer.source_assignment_id, transfer.pk])
        elif today > row.last_arrival:
            row.blocker = "Check-in window closed. Awaiting expiry."
        elif not eligible_for_arrival(row) or not AssignmentPolicy.is_student_account(row.student.user):
            row.blocker = "Student eligibility or account requires review."
        elif not row.authorized_placement:
            row.blocker = "Effective building authorization required."
        elif not row.operational_bed:
            row.blocker = "The assigned bed is unavailable or outside configured capacity."
        elif (
            not row.allocation_member or row.allocation_member.student_id != row.student_id
            or row.allocation_member.assigned_bed_id != row.bed_id
            or row.allocation_member.status != row.allocation_member.Status.ALLOCATED
            or row.allocation_member.allocation_request.building_id != row.bed.room.floor.building_id
        ):
            row.blocker = "Review the exact allocation mapping."
        elif not AssignmentPolicy.can_check_in(actor, row):
            row.blocker = "Check-in authority required."
        else:
            row.selectable = True
    elif queue == "departures":
        if row.has_open_transfer:
            row.blocker = "Resolve the open transfer before checkout."
        elif not row.pending_departure:
            row.blocker = "Awaiting a student checkout request."
        elif not AssignmentPolicy.can_complete_checkout(actor, row):
            row.blocker = "A manager or global administrator must decide the request."
        else:
            row.selectable = True
    member = row.allocation_member
    if member and member.allocation_request.request_type == AllocationRequest.RequestType.GROUP:
        allocation = member.allocation_request
        row.group_reference = allocation.pk
        booking = allocation.booking_request
        row.group_name = booking.roommate_group.name if booking and booking.roommate_group_id else "Group allocation"


def review_selection(request, selected, operation, return_url):
    if not selected:
        raise ValidationError("Select at least one assignment to review.")
    if len({row.student_id for row in selected}) != len(selected):
        raise ValidationError("Select only one assignment per student.")
    ids = [row.pk for row in selected]
    checkouts = {
        item.assignment_id: item for item in pending_checkouts().filter(assignment_id__in=ids)
    } if operation == "departure" else {}
    transfers = set(open_transfers().filter(source_assignment_id__in=ids).values_list(
        "source_assignment_id", flat=True,
    )) if checkouts else set()
    valid = True
    for row in selected:
        row.checkout = checkouts.get(row.pk)
        if row.checkout:
            row.checkout.assignment = row
        row.last_arrival = _last_check_in_date(row)
        try:
            if operation == "arrival":
                row.early = review_arrival(request.user, row)
            else:
                row.blocker = checkout_blocker(request.user, row, row.checkout, has_transfer=row.pk in transfers)
        except DomainError as exc:
            row.blocker = exc.message
        valid &= not getattr(row, "blocker", "")
    token = ""
    if valid:
        token = signing.dumps({
            "actor": str(request.user.pk), "operation": operation,
            "early": any(getattr(row, "early", False) for row in selected),
            "mappings": [reviewed_mapping(row, row.checkout) for row in selected],
        }, salt="reception-review")
    return render(request, "assignments/reception_review.html", {
        "rows": selected, "operation": operation, "token": token, "return_url": return_url,
        "early": any(getattr(row, "early", False) for row in selected),
    }, status=200 if valid else 409)


@never_cache
@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def reception(request):
    actor = request.user
    if not AssignmentPolicy.can_access_reception(actor):
        raise PermissionDenied
    queue = request.GET.get("queue", "arrivals")
    if queue not in QUEUES:
        raise Http404
    operation = "departure" if queue == "departures" else "arrival"
    key = f"reception_{operation}_selection"
    selected = request.session.get(key, [])
    return_url = request.get_full_path()
    filters = ReceptionFilters(request.GET, actor, queue)
    valid = filters.is_valid()
    page = None
    counts = dict.fromkeys(QUEUES, 0)
    if valid:
        rows, counts = queue_data(actor, filters.cleaned_data, queue)
        page = Paginator(rows, PAGE_SIZE).get_page(request.GET.get("page"))
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "clear":
                request.session.pop(key, None)
                return redirect(return_url)
            if "remove" in request.POST:
                [removed] = assignment_ids([request.POST["remove"]])
                request.session[key] = [pk for pk in selected if pk != str(removed)]
                return redirect(return_url)
            if not valid or queue == "recent":
                raise ValidationError("Choose a valid arrival or departure queue first.")
            if action == "confirm":
                data = signing.loads(request.POST.get("token", ""), salt="reception-review", max_age=900)
                if data["actor"] != str(actor.pk) or data["operation"] != operation:
                    raise PermissionDenied
                if request.POST.get("confirmed") != "yes":
                    raise ValidationError("Confirm the reviewed operation before submitting.")
                confirm_reception(actor, operation, data["mappings"], approve_early=data["early"])
                completed = {entry[0] for entry in data["mappings"]}
                request.session[key] = [pk for pk in selected if pk not in completed]
                messages.success(request, f"Completed {len(completed)} reception operation(s).")
                return redirect(return_url)
            if "individual" in request.POST:
                ids = assignment_ids([request.POST["individual"]])
                return review_selection(request, scoped_selection(actor, ids), operation, return_url)
            if action not in {"save", "review", "print", "select-group", "next", "previous"}:
                return HttpResponseBadRequest()
            shown = signing.loads(request.POST.get("shown", ""), salt="reception-page", max_age=3600)
            if shown["actor"] != str(actor.pk) or shown["operation"] != operation:
                raise PermissionDenied
            picks = assignment_ids(request.POST.getlist("selected"))
            shown_ids = set(assignment_ids(shown["ids"]))
            if not set(picks) <= shown_ids:
                raise PermissionDenied
            if action == "select-group":
                if not filters.cleaned_data.get("group") or shown["url"] != return_url:
                    raise PermissionDenied
                picks = assignment_ids(shown["ids"])
            retained = [pk for pk in selected if UUID(pk) not in shown_ids]
            ids = assignment_ids([*retained, *(str(pk) for pk in picks)])
            chosen = scoped_selection(actor, ids)
            request.session[key] = [str(pk) for pk in ids]
            if action == "review":
                return review_selection(request, chosen, operation, return_url)
            if action == "print":
                if not chosen or operation != "arrival":
                    raise ValidationError("Select at least one arrival to print.")
                return redirect(reverse("assignments:reservation-slips", query=[("assignment", pk) for pk in ids]))
            if action in {"next", "previous"}:
                params = request.GET.copy()
                params["page"] = page.number + (1 if action == "next" else -1)
                return redirect(reverse("assignments:reception", query=params))
            return redirect(return_url)
        except signing.BadSignature:
            messages.error(request, "This selection or review expired. Reload the queue and review it again.")
        except DomainError as exc:
            messages.error(request, exc.message)
        return redirect(return_url)

    for row in page or ():
        describe_row(row, actor, queue)
        row.selected = str(row.pk) in selected
    shown = signing.dumps({
        "actor": str(actor.pk), "operation": operation, "url": return_url,
        "ids": [str(row.pk) for row in page or () if getattr(row, "selectable", False)],
    }, salt="reception-page")
    return render(request, "assignments/reception.html", {
        "page_obj": page, "filters": filters, "queue": queue,
        "navigation": [(key, label, counts[key]) for key, label in QUEUES.items()],
        "operation": operation, "shown": shown, "selected_count": len(selected), "return_url": return_url,
    }, status=200 if valid else 400)


@never_cache
@login_required
@require_safe
def reservation_slips(request, assignment_id=None, allocation_id=None):
    visible = assignments_visible_to(request.user)
    if assignment_id:
        rows = [get_object_or_404(visible, pk=assignment_id)]
    elif not AssignmentPolicy.can_access_reception(request.user):
        raise PermissionDenied
    elif allocation_id:
        rows = list(visible.filter(allocation_member__allocation_request_id=allocation_id).order_by(
            "student__student_id", "pk",
        )[:BATCH_LIMIT + 1])
    else:
        try:
            ids = assignment_ids(request.GET.getlist("assignment"))
        except ValidationError as exc:
            return HttpResponseBadRequest(exc.message)
        rows = scoped_selection(request.user, ids)
    if not rows:
        raise Http404
    if len(rows) > BATCH_LIMIT:
        return HttpResponseBadRequest(f"Print up to {BATCH_LIMIT} slips at a time.")
    generated = timezone.now()
    for row in rows:
        campus = row.bed.room.floor.building.campus
        row.last_arrival = _last_check_in_date(row)
        row.window_closed = _campus_local_date(campus, generated) > row.last_arrival
    return render(request, "assignments/reservation_slips.html", {"rows": rows, "generated": generated})
