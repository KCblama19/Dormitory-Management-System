from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from apps.core.models.audit import AuditRecord
from apps.core.policies.base import BasePolicy

from .forms import AuditFilters
from .selectors import directory, legacy_history, present


def audit_access(view):
    @never_cache
    @login_required
    @require_safe
    def authorized(request, *args, **kwargs):
        if not BasePolicy.is_global_admin(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return authorized


@audit_access
def index(request):
    filters = AuditFilters(request.GET)
    valid = filters.is_valid()
    legacy = filters.cleaned_data.get("source") == "admin"
    query = directory(filters.cleaned_data, legacy=legacy)
    page = Paginator(query if valid else query.none(), 25).get_page(request.GET.get("page"))
    return render(request, "audit/index.html", {
        "filters": filters,
        "page_obj": page,
        "rows": [present(row, legacy=legacy) for row in page],
    })


@audit_access
def detail(request, pk, legacy=False):
    row = get_object_or_404(legacy_history() if legacy else AuditRecord, pk=pk)
    return render(request, "audit/detail.html", {"row": present(row, legacy=legacy, detail=True)})
