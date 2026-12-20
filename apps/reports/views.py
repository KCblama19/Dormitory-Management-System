import csv

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from apps.core.policies.base import BasePolicy
from apps.profiles.bulk_import.csv_export import safe_spreadsheet_cell

from .catalog import INVENTORY_COLUMNS, REPORTS, inventory_values, timestamp
from .forms import ReportFilters
from .policy import ADMIN_REPORTS, report_buildings
from .selectors import inventory_summary, selected_buildings


PAGE_SIZE = 25
PRINT_LIMIT = 500


class CsvBuffer:
    def write(self, value):
        return value


def csv_response(report, key, query):
    writer = csv.writer(CsvBuffer())

    def chunks():
        yield "\ufeff" + writer.writerow(report.columns)
        for record in query.iterator(chunk_size=500):
            yield writer.writerow(safe_spreadsheet_cell(cell) for cell in report.cells(record))

    response = StreamingHttpResponse(chunks(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="campusdorm-{key}.csv"'
    return response


def report_url(key, params):
    return reverse("reports:report", args=[key], query=params)


@never_cache
@login_required
@require_safe
def workspace(request, key="occupancy"):
    if key not in REPORTS:
        raise Http404
    buildings = report_buildings(request.user, key)
    report = REPORTS[key]
    administrator = BasePolicy.is_global_admin(request.user)
    filters = ReportFilters(request.GET, report=report, buildings=buildings, administrator=administrator)
    valid = filters.is_valid()
    output = request.GET.get("format", "")
    if output not in {"", "csv", "print"}:
        raise Http404
    if not valid and output:
        # Avoid silently widening a forged or stale scope on direct output requests.
        raise PermissionDenied

    params = {name: filters[name].value() for name in filters.fields if filters.cleaned_data.get(name)}
    navigation = []
    for target, entry in REPORTS.items():
        if target in ADMIN_REPORTS and not administrator:
            continue
        retained = {}
        if report.location and entry.location:
            retained.update({k: v for k, v in params.items() if k in {"university", "campus", "building"}})
        if report.history and entry.history:
            retained.update({k: v for k, v in params.items() if k in {"from_date", "to_date"}})
        navigation.append((entry.title, report_url(target, params if target == key else retained), target == key))

    query = None
    if valid:
        buildings = selected_buildings(buildings, filters.cleaned_data)
        query = report.query(buildings, filters.cleaned_data, request.user)
    if output == "csv":
        return csv_response(report, key, query)

    page = None
    records = []
    print_limited = False
    if output == "print":
        records = list(query[:PRINT_LIMIT + 1])
        if len(records) > PRINT_LIMIT:
            print_limited = True
            records = []
    elif valid:
        page = Paginator(query, PAGE_SIZE).get_page(request.GET.get("page"))
        records = page
    summary = ()
    if valid and key == "occupancy" and not print_limited:
        summary = list(zip((label for _, label in INVENTORY_COLUMNS), inventory_values(inventory_summary(buildings))))
    rows = [
        (report.cells(record), report.detail(record) if report.detail and not output else "")
        for record in records
    ]
    scope = BasePolicy.managed_building(request.user)
    context = {
        "report": report, "filters": filters, "applied": list(filters.applied()), "scope": scope,
        "navigation": navigation, "rows": rows, "page_obj": page, "summary": summary,
        "details": bool(report.detail and not output), "valid": valid,
        "csv_url": report_url(key, {**params, "format": "csv"}),
        "print_url": report_url(key, {**params, "format": "print"}),
        "report_url": report_url(key, params),
        "clear_url": report_url(key, {}),
        "generated": timestamp(timezone.now()), "print_limited": print_limited, "print_limit": PRINT_LIMIT,
    }
    template = "reports/print.html" if output == "print" else "reports/workspace.html"
    return render(request, template, context, status=422 if print_limited else 200 if valid else 400)
