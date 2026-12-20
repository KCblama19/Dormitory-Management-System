from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe, require_http_methods
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.profiles.academic_catalog.imports import (
    CATALOGS, CATALOG_LIMITS, execute_catalog_import, parse_catalog_upload, preview_catalog_import,
)
from apps.profiles.bulk_import.tabular import ImportFileError
from apps.profiles.bulk_import.templates import _csv_template


def _catalog(request, kind):
    if not AcademicPolicy.can_manage_academic_catalog(request.user):
        raise HttpPermissionDenied
    if kind not in CATALOGS:
        raise Http404
    return CATALOGS[kind]


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def catalog_import(request, kind):
    catalog = _catalog(request, kind)
    context = {
        "catalog": catalog, "kind": kind, "max_rows": CATALOG_LIMITS.max_rows,
        "back_url": reverse(f"profiles:{catalog.route}"),
    }
    if request.method == "POST":
        try:
            if request.POST.get("action") == "confirm":
                count = execute_catalog_import(
                    actor=request.user, kind=kind, token=request.POST.get("review", ""),
                )
                messages.success(request, f"Created {count} catalog records.")
                return redirect(f"profiles:{catalog.route}")
            upload = request.FILES.get("catalog_file")
            if not upload or getattr(request, "roster_too_large", False):
                raise ValidationError("Choose a CSV or XLSX file within the upload limit.")
            rows = parse_catalog_upload(upload, catalog)
            context["rows"], context["review"] = preview_catalog_import(
                actor=request.user, kind=kind, rows=rows,
            )
        except PermissionDenied as exc:
            raise HttpPermissionDenied from exc
        except (ConflictError, NotFoundError, ValidationError, ImportFileError) as exc:
            context["error"] = getattr(exc, "message", str(exc))
    return render(request, "profiles/academic_catalog/import.html", context)


catalog_import.bounded_roster_upload = True


@never_cache
@login_required
@require_safe
def catalog_template(request, kind, file_format):
    catalog = _catalog(request, kind)
    if file_format == "csv":
        content = _csv_template(catalog.columns)
        content_type = "text/csv; charset=utf-8"
    elif file_format == "xlsx":
        with BytesIO() as output:
            workbook = Workbook()
            try:
                sheet = workbook.active
                sheet.title = catalog.label
                sheet.append(catalog.columns)
                sheet.freeze_panes = "A2"
                for index, column in enumerate(catalog.columns, start=1):
                    dimension = sheet.column_dimensions[get_column_letter(index)]
                    dimension.width = max(18, len(column) + 4)
                    dimension.number_format = "@"
                workbook.save(output)
                content = output.getvalue()
            finally:
                workbook.close()
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        raise Http404
    return HttpResponse(content, content_type=content_type, headers={
        "Content-Disposition": f'attachment; filename="{kind}-template.{file_format}"',
    })
