"""Administrator web workflow and owner-scoped import outputs."""

import csv
import json
from datetime import date, timedelta
from functools import wraps
from hashlib import sha256

from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.core.exceptions import DomainError, NotFoundError, PermissionDenied
from apps.profiles.bulk_import.batch_service import ImportBatchService, _safe_filename
from apps.profiles.bulk_import.credentials import (
    CredentialKeyError, available_credential_count, deliver_credentials,
)
from apps.profiles.bulk_import.csv_export import safe_spreadsheet_cell
from apps.profiles.bulk_import.location_matching import LocationMatchForm, inspect_locations, reference_config
from apps.profiles.bulk_import.models import ImportBatch, ImportBatchRow, ImportUpload
from apps.profiles.bulk_import.payloads import decode_source_values
from apps.profiles.bulk_import.planner import DUPLICATE_EMAIL_MESSAGE, DUPLICATE_IDENTIFIER_MESSAGE
from apps.profiles.bulk_import.retention import UNCONFIRMED, report_available
from apps.profiles.bulk_import.references import BUILDING_REFERENCE_FIELDS, CAMPUS_REFERENCE_FIELDS
from apps.profiles.bulk_import.schema import normalize_kind, template_columns
from apps.profiles.bulk_import.tabular import ImportFileError, read_import_content
from apps.profiles.bulk_import.templates import generate_import_template, template_filename
from apps.profiles.bulk_import.updates import _require_admin
from apps.profiles.bulk_import.workflow_forms import (
    ImportConfigurationForm,
    ImportHistoryForm,
    MappingForm,
    ReauthenticationForm,
    RevisionForm,
    RosterUploadForm,
    WorksheetForm,
)
from apps.profiles.student.models.student_models import Student


def admin_import_view(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            request.import_admin = _require_admin(request.user)
            response = view(request, *args, **kwargs)
        except PermissionDenied as exc:
            raise DjangoPermissionDenied from exc
        except NotFoundError as exc:
            raise Http404 from exc
        add_never_cache_headers(response)
        # Browser form POSTs need a same-origin Origin/Referer for Django CSRF.
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response["X-Content-Type-Options"] = "nosniff"
        return response
    return wrapped


def _render_page(request, template, context, *, status=200):
    stage = context.get("stage")
    if stage and stage != "Configure":
        stages = ["Upload", "Map", "Review", "Process", "Results"]
        if context.get("has_location_step"):
            stages.insert(2, "Match locations")
        current = stages.index(stage)
        context["current_step"] = current + 1
        steps = []
        for index, label in enumerate(stages):
            state = "upcoming"
            if index < current:
                state = "completed"
            elif index == current:
                state = "current"
            steps.append({"label": label, "state": state})
        context["steps"] = steps
    return render(request, template, context, status=status)


def _kind_or_404(kind):
    try:
        return normalize_kind(kind)
    except ValueError as exc:
        raise Http404 from exc


def _upload_for(request, upload_id, *, lock=False):
    uploads = ImportUpload.objects.filter(owner=request.import_admin, expires_at__gt=timezone.now())
    if lock:
        uploads = uploads.select_for_update()
    return get_object_or_404(uploads, pk=upload_id)


def _invalidate_draft_review(request, draft):
    batch_id = draft.configuration.get("mapping_state", {}).get("batch")
    if batch_id:
        batch = get_object_or_404(ImportBatch.objects.select_for_update(), pk=batch_id, created_by=request.import_admin)
        if batch.status != ImportBatch.Status.CANCELLED:
            ImportBatchService.cancel(
                actor=request.import_admin, batch_id=batch.pk, expected_revision=batch.preview_revision,
            )


@admin_import_view
@require_http_methods(["GET", "POST"])
def configure(request, kind=None, upload_id=None):
    draft = _upload_for(request, upload_id) if upload_id else None
    initial = {}
    if draft:
        recorded = draft.configuration
        kind = recorded["kind"]
        initial = {
            **recorded["defaults"],
            "operation_mode": recorded["operation_mode"],
            "purpose": recorded["purpose"],
            "expected_check_in": recorded["expected_check_in"],
            "university_context": recorded["reference_config"].get("university_id"),
            "reference_mappings": recorded.get("legacy_mapping_text", ""),
        }
    kind = _kind_or_404(kind)
    form = ImportConfigurationForm(request.POST if request.method == "POST" else None, kind=kind, initial=initial)
    if request.method == "POST" and form.is_valid():
        configuration = form.cleaned_data["configuration"]
        try:
            configuration["defaults"] = ImportBatchService._validate_defaults(
                kind=kind, operation_mode=configuration["operation_mode"],
                defaults=configuration["defaults"],
            )
        except DomainError as exc:
            form.add_error(None, str(exc))
        else:
            if form.cleaned_data.get("reference_mappings"):
                configuration["legacy_mapping_text"] = form.cleaned_data["reference_mappings"]
            try:
                with transaction.atomic():
                    actor = _require_admin(request.import_admin, lock=True)
                    if draft:
                        draft = _upload_for(request, upload_id, lock=True)
                        _invalidate_draft_review(request, draft)
                        previous = draft.configuration.get("mapping_state", {})
                        if "mapping" in previous:
                            configuration["mapping_state"] = {
                                "sheet": previous["sheet"], "mapping": previous["mapping"],
                            }
                        draft.configuration = configuration
                        draft.save(update_fields=["configuration"])
                    else:
                        draft = ImportUpload.objects.create(
                            owner=actor, configuration=configuration, filename="", content=b"",
                            expires_at=timezone.now() + timedelta(
                                minutes=settings.PROFILE_IMPORT_UPLOAD_TTL_MINUTES,
                            ),
                        )
            except DomainError as exc:
                form.add_error(None, str(exc))
            else:
                return redirect("profiles:import-map" if draft.content else "profiles:import-upload", draft.pk)
    return _render_page(request, "profiles/imports/configure.html", {
        "kind": kind, "form": form, "stage": "Configure", "draft": draft,
    })


@admin_import_view
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def upload(request, upload_id=None):
    draft = _upload_for(request, upload_id) if upload_id else None
    kind = draft.configuration["kind"] if draft else "students"
    if getattr(request, "roster_too_large", False):
        return HttpResponse("The roster exceeds 10 MiB.", status=413)
    form = RosterUploadForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )
    if request.method == "POST" and form.is_valid():
        roster = form.cleaned_data["roster"]
        filename = _safe_filename(roster.name)
        content = roster.read()
        try:
            sheets = read_import_content(content, filename, list_sheets=True)
            if not sheets:
                read_import_content(content, filename)
        except ImportFileError as exc:
            form.add_error("roster", str(exc))
        else:
            try:
                with transaction.atomic():
                    actor = _require_admin(request.import_admin, lock=True)
                    if not upload_id:
                        draft = ImportUpload.objects.create(
                            owner=actor, filename=filename, content=content,
                            configuration={
                                "kind": "students", "operation_mode": ImportBatch.OperationMode.CREATE_ONLY,
                                "purpose": ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
                                "expected_check_in": None, "defaults": {}, "reference_config": {},
                            },
                            expires_at=timezone.now() + timedelta(minutes=settings.PROFILE_IMPORT_UPLOAD_TTL_MINUTES),
                        )
                    else:
                        draft = _upload_for(request, upload_id, lock=True)
                    if upload_id and draft.content:
                        _invalidate_draft_review(request, draft)
                        configuration = dict(draft.configuration)
                        configuration.pop("mapping_state", None)
                        replacement = ImportUpload.objects.create(
                            owner=draft.owner, configuration=configuration,
                            filename=filename, content=content, expires_at=draft.expires_at,
                        )
                        draft.delete()
                        draft = replacement
                    elif upload_id:
                        draft.filename = filename
                        draft.content = content
                        draft.save(update_fields=["filename", "content"])
            except DomainError as exc:
                form.add_error(None, str(exc))
            else:
                return redirect("profiles:import-map", draft.pk)
    return _render_page(request, "profiles/imports/upload.html", {
        "draft": draft, "form": form, "kind": kind, "stage": "Upload",
    })


upload.bounded_roster_upload = True


@admin_import_view
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def map_roster(request, upload_id):
    with transaction.atomic():
        if request.method == "POST":
            _require_admin(request.import_admin, lock=True)
        draft = _upload_for(request, upload_id, lock=request.method == "POST")
        if not draft.content:
            return redirect("profiles:import-upload", draft.pk)
        return _render_mapping(request, draft)


@sensitive_variables()
def _render_mapping(request, draft):
    content = bytes(draft.content)
    kind = draft.configuration["kind"]
    sheets = read_import_content(content, draft.filename, list_sheets=True)
    state = draft.configuration.get("mapping_state", {})
    sheet_data = request.POST if request.method == "POST" else request.GET
    if request.method == "GET" and "sheet" not in sheet_data and state.get("sheet"):
        sheet_data = {"sheet": state["sheet"]}
    elif request.method == "GET" and not sheet_data and len(sheets) == 1:
        sheet_data = {"sheet": sheets[0]}
    sheet_form = WorksheetForm(sheet_data or None, sheets=sheets)
    context = {
        "draft": draft, "sheet_form": sheet_form, "has_sheets": bool(sheets), "stage": "Map",
        "has_previous_matches": any(key in state for key in ("campus", "building")),
        "operation_label": ImportBatch.OperationMode(draft.configuration["operation_mode"]).label,
    }
    if sheets and not sheet_form.is_valid():
        return _render_page(request, "profiles/imports/map.html", context)

    sheet = sheet_form.cleaned_data["sheet"] if sheets else None
    context["sheet"] = sheet
    try:
        source = read_import_content(content, draft.filename, sheet=sheet)
    except ImportFileError as exc:
        context["file_error"] = str(exc)
        return _render_page(request, "profiles/imports/map.html", context, status=400)

    form = MappingForm(
        request.POST if request.method == "POST" else None,
        kind=kind, headers=source.headers,
        initial=state.get("mapping") if state.get("sheet") == sheet else None,
    )
    context["form"] = form
    context["all_columns_recognized"] = (
        request.method == "GET" and not state and set(source.headers) <= set(form.suggestions.values())
        and ("student_id" if kind == "students" else "staff_id") in form.suggestions
    )
    if request.method == "POST" and form.is_valid():
        mapping = {name: value for name, value in form.cleaned_data.items() if value}
        next_state = {"sheet": sheet, "mapping": mapping}
        try:
            with transaction.atomic():
                _invalidate_draft_review(request, draft)
                if not request.POST.get("reset_matches") and all(
                    state.get(name) == next_state[name] for name in ("sheet", "mapping")
                ):
                    next_state = {key: value for key, value in state.items() if key != "batch"}
                can_match = kind == "students" and any(
                    name in mapping for name in (
                        *CAMPUS_REFERENCE_FIELDS[:2], *BUILDING_REFERENCE_FIELDS[:2],
                    )
                )
                if can_match:
                    _, pending, _, _ = _location_step(source, draft.configuration, next_state)
                    if pending:
                        _save_mapping_state(draft, next_state)
                        return redirect("profiles:import-match", draft.pk)
                return _build_review(request, draft, source, next_state, retain=can_match)
        except (ImportFileError, DomainError) as exc:
            if isinstance(exc, PermissionDenied):
                raise
            form.add_error(None, str(exc))
    return _render_page(request, "profiles/imports/map.html", context)


def _save_mapping_state(draft, state):
    draft.configuration["mapping_state"] = state
    draft.save(update_fields=["configuration"])


def _location_step(source, configuration, state):
    campuses = inspect_locations(source, state["mapping"], configuration, state, stage="campus")
    if campuses[0]:
        return "campus", *campuses
    return "building", *inspect_locations(source, state["mapping"], configuration, state, stage="building")


def _build_review(request, draft, source, state, *, retain):
    configuration = draft.configuration
    expected = configuration["expected_check_in"]
    batch = ImportBatchService.create_draft(
        actor=request.import_admin, source=source, mapping=state["mapping"],
        kind=configuration["kind"], operation_mode=configuration["operation_mode"],
        purpose=configuration["purpose"], defaults=configuration["defaults"],
        expected_check_in=date.fromisoformat(expected) if expected else None,
        reference_config=reference_config(configuration, state),
    )
    ImportBatchService.validate_batch(
        actor=request.import_admin, batch_id=batch.pk, expected_revision=batch.preview_revision,
    )
    if retain:
        _save_mapping_state(draft, {**state, "batch": str(batch.pk)})
    else:
        draft.delete()
    return redirect("profiles:import-detail", batch.pk)


@admin_import_view
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def match_locations(request, upload_id):
    with transaction.atomic():
        if request.method == "POST":
            _require_admin(request.import_admin, lock=True)
        draft = _upload_for(request, upload_id, lock=request.method == "POST")
        state = draft.configuration.get("mapping_state", {})
        if draft.configuration["kind"] != "students" or "mapping" not in state:
            return redirect("profiles:import-map", draft.pk)
        if state.get("batch"):
            return redirect("profiles:import-detail", state["batch"])
        try:
            source = read_import_content(bytes(draft.content), draft.filename, sheet=state["sheet"])
            stage, pending, targets, recognized = _location_step(source, draft.configuration, state)
        except (ImportFileError, ValueError) as exc:
            return _render_page(request, "profiles/imports/map.html", {
                "draft": draft, "stage": "Map", "file_error": str(exc),
            }, status=400)
        matches = pending[:20]
        # Avoid applying a page of choices to a different set of source values
        # if another tab changes the draft or the reference catalog changes.
        token = sha256(json.dumps(
            [str(draft.pk), draft.configuration, stage, [match.key for match in matches]], sort_keys=True,
        ).encode()).hexdigest()
        form = LocationMatchForm(
            request.POST if request.method == "POST" else None, matches=matches, targets=targets,
        )
        if request.method == "POST":
            if request.POST.get("match_token") != token:
                form.add_error(None, "This draft has changed. Review the current matches before continuing.")
            elif form.is_valid():
                next_state = {
                    **state, stage: dict(state.get(stage, {})),
                    f"skipped_{stage}": list(state.get(f"skipped_{stage}", [])),
                }
                for match, bound_field in form.entries:
                    target = form.cleaned_data[bound_field.name]
                    if target:
                        next_state[stage][match.key] = target
                    else:
                        next_state[f"skipped_{stage}"].append(match.key)
                try:
                    with transaction.atomic():
                        _, more, _, _ = _location_step(source, draft.configuration, next_state)
                        if not more:
                            return _build_review(request, draft, source, next_state, retain=True)
                        _save_mapping_state(draft, next_state)
                except (ImportFileError, DomainError) as exc:
                    if isinstance(exc, PermissionDenied):
                        raise
                    form.add_error(None, str(exc))
                else:
                    return redirect("profiles:import-match", draft.pk)
        return _render_page(request, "profiles/imports/match.html", {
            "draft": draft, "form": form, "location_stage": stage, "match_token": token,
            "pending_count": len(pending), "stage": "Match locations", "has_location_step": True,
            "recognized": list(recognized.items())[:20], "recognized_count": len(recognized),
        }, status=400 if form.errors else 200)


@admin_import_view
@require_safe
def history(request):
    batches = ImportBatch.objects.select_related("created_by").order_by("-created_at", "-pk")
    form = ImportHistoryForm(request.GET or None)
    if form.is_valid():
        for field in ("kind", "operation_mode", "status"):
            value = form.cleaned_data[field]
            if value:
                batches = batches.filter(**{field: value})
        if form.cleaned_data["since"]:
            batches = batches.filter(created_at__date__gte=form.cleaned_data["since"])
    page = Paginator(batches, 25).get_page(request.GET.get("page"))
    return _render_page(request, "profiles/imports/history.html", {"form": form, "page_obj": page})


def _detail(request, batch, *, error=None, status=200):
    owner = batch.created_by_id == request.import_admin.pk
    now = timezone.now()
    private = owner and report_available(batch, now)
    context = {
        "batch": batch,
        "owner": owner,
        "private": private,
        "error": error,
        "is_preview": batch.status == ImportBatch.Status.AWAITING_CONFIRMATION,
        "in_progress": batch.status in (ImportBatch.Status.QUEUED, ImportBatch.Status.PROCESSING),
        "stalled": batch.status == ImportBatch.Status.PROCESSING
        and batch.updated_at <= now - timedelta(minutes=settings.PROFILE_IMPORT_STALL_MINUTES),
    }
    if owner:
        if batch.status in UNCONFIRMED:
            context["stage"] = "Review"
            edit_draft = ImportUpload.objects.filter(
                owner=request.import_admin, expires_at__gt=timezone.now(),
                configuration__mapping_state__batch=str(batch.pk),
            ).only("pk", "configuration").first()
            if edit_draft:
                context["edit_draft"] = edit_draft
                context["has_location_step"] = any(
                    key in edit_draft.configuration["mapping_state"] for key in ("campus", "building")
                )
        elif context["in_progress"]:
            context["stage"] = "Process"
        elif batch.status not in (ImportBatch.Status.CANCELLED, ImportBatch.Status.EXPIRED):
            context["stage"] = "Results"
    if private:
        rows = batch.rows.all()
        page = Paginator(rows, 25).get_page(request.GET.get("page"))
        for row in page.object_list:
            values = row.plan_data.get("creation_values") or row.input_data
            row.display_values = decode_source_values(values) if values else {}
            if batch.kind == ImportBatch.Kind.STUDENTS:
                creation = row.plan_data.get("creation_state") or {}
                academic = row.plan_data.get("academic_plan") or {}
                state = academic.get("expected_state") or {}
                row.resolved_campus = (creation.get("campus") or state.get("campus") or {}).get("name")
                validated = creation.get("validated_values", {})
                building = validated.get("building_id") or state.get("building")
                row.resolved_building = (building or {}).get("name")
                if validated.get("admission_status") and validated.get("eligibility_status"):
                    row.admission_label = Student.AdmissionStatus(validated["admission_status"]).label
                    row.eligibility_label = Student.EligibilityStatus(validated["eligibility_status"]).label
                    row.display_values.pop("admission_status", None)
                    row.display_values.pop("eligibility_status", None)
                for field in ("campus_id", "building_id"):
                    row.display_values.pop(field, None)
            row.display_errors = [
                ("Row" if name == "__all__" else name.replace("_", " ").capitalize(), errors)
                for name, errors in row.validation_errors.items()
            ]
        planned = rows.exclude(planned_action="").values("planned_action").annotate(total=Count("pk"))
        identifier = "student_id" if batch.kind == ImportBatch.Kind.STUDENTS else "staff_id"
        context.update(
            page_obj=page,
            planned={item["planned_action"]: item["total"] for item in planned},
            ready_count=rows.filter(plan_data__readiness__ready=True).count(),
            duplicate_count=rows.filter(
                Q(**{f"validation_errors__{identifier}__contains": [DUPLICATE_IDENTIFIER_MESSAGE]})
                | Q(validation_errors__account_email__contains=[DUPLICATE_EMAIL_MESSAGE]),
            ).count(),
            can_validate=batch.status in UNCONFIRMED,
        )
    context["attention"] = batch.status in (
        ImportBatch.Status.FAILED, ImportBatch.Status.COMPLETED_WITH_ERRORS, ImportBatch.Status.VALIDATION_FAILED,
    )
    if owner:
        context["credential_count"] = available_credential_count(batch)
        context["reauth_form"] = ReauthenticationForm()
    return _render_page(request, "profiles/imports/detail.html", context, status=status)


@admin_import_view
@require_safe
def detail(request, batch_id):
    batch = get_object_or_404(ImportBatch.objects.select_related("created_by"), pk=batch_id)
    return _detail(request, batch)


@admin_import_view
@require_POST
def batch_action(request, batch_id, action):
    operations = {
        "validate": ImportBatchService.validate_batch,
        "confirm": ImportBatchService.confirm,
        "cancel": ImportBatchService.cancel,
    }
    if action not in operations:
        raise Http404
    batch = get_object_or_404(ImportBatch, pk=batch_id, created_by=request.import_admin)
    form = RevisionForm(request.POST)
    if not form.is_valid():
        return _detail(request, batch, error="The preview revision is required.", status=400)

    options = {"expected_revision": form.cleaned_data["expected_revision"]}
    if action == "confirm":
        options["approve_partial"] = form.cleaned_data["approve_partial"]
    try:
        with transaction.atomic():
            operations[action](actor=request.import_admin, batch_id=batch_id, **options)
            if action in ("confirm", "cancel"):
                ImportUpload.objects.filter(
                    owner=request.import_admin, configuration__mapping_state__batch=str(batch_id),
                ).delete()
    except (PermissionDenied, NotFoundError):
        raise
    except DomainError as exc:
        batch.refresh_from_db()
        return _detail(request, batch, error=str(exc), status=409)
    return redirect("profiles:import-detail", batch_id)


def _download(content, content_type, filename):
    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Referrer-Policy"] = "no-referrer"
    return response


@sensitive_variables()
def _csv_download(filename, headers, rows):
    response = _download("\ufeff", "text/csv; charset=utf-8", filename)
    writer = csv.writer(response)
    writer.writerow([safe_spreadsheet_cell(header) for header in headers])
    for row in rows:
        writer.writerow([safe_spreadsheet_cell(value) for value in row])
    return response


@admin_import_view
@require_safe
def template_download(request, kind, file_format):
    kind = _kind_or_404(kind)
    try:
        advanced = request.GET.get("variant") == "advanced"
        filename = template_filename(kind=kind, file_format=file_format, advanced=advanced)
        content = generate_import_template(kind=kind, file_format=file_format, advanced=advanced)
    except ValueError as exc:
        raise Http404 from exc
    content_type = "text/csv; charset=utf-8"
    if file_format == "xlsx":
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return _download(content, content_type, filename)


@admin_import_view
@require_safe
@sensitive_variables()
def report(request, batch_id, report_type):
    batch = get_object_or_404(ImportBatch, pk=batch_id, created_by=request.import_admin)
    if not report_available(batch, timezone.now()):
        raise Http404
    if report_type == "summary":
        def summary_rows():
            for row in batch.rows.iterator(chunk_size=250):
                errors = [
                    f"{name}: {message}"
                    for name, messages in row.validation_errors.items() for message in messages
                ]
                yield (
                    row.row_number, row.institutional_id, row.planned_action,
                    row.get_status_display(), row.result_message or " | ".join(errors),
                )
        return _csv_download(
            "import-results.csv", ("source_row", "institutional_id", "action", "status", "details"),
            summary_rows(),
        )
    if report_type != "correction":
        raise Http404

    rows = batch.rows.filter(
        status__in=[ImportBatchRow.Status.INVALID, ImportBatchRow.Status.FAILED],
        payload_cleared_at__isnull=True,
    )
    headers = list(template_columns(batch.kind.lower()))
    headers.extend(name for name in batch.column_mapping if name not in headers)

    def correction_rows():
        for row in rows.iterator(chunk_size=250):
            values = decode_source_values(row.input_data)
            yield [values.get(header) for header in headers]

    return _csv_download("import-corrections.csv", headers, correction_rows())


@admin_import_view
@require_POST
@sensitive_post_parameters()
@sensitive_variables()
def credentials(request, batch_id):
    batch = get_object_or_404(ImportBatch, pk=batch_id, created_by=request.import_admin)
    form = ReauthenticationForm(request.POST)
    if not form.is_valid():
        return _detail(request, batch, error="Enter your current administrator password.", status=400)
    try:
        receipt = deliver_credentials(
            actor=request.import_admin, batch_id=batch_id, password=form.cleaned_data["password"],
        )
    except (PermissionDenied, NotFoundError):
        raise
    except (DomainError, CredentialKeyError) as exc:
        return _detail(request, batch, error=str(exc), status=409)
    if not receipt:
        return _detail(request, batch, error="No current credentials are available.", status=409)
    return _csv_download("import-credentials.csv", ("institutional_id", "temporary_password"), receipt)
