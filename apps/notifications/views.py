from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .destinations import destination
from .selectors import inbox


@login_required(login_url="accounts:login")
@require_GET
@never_cache
def feed(request):
    unread = request.GET.get("view") == "unread"
    records = inbox(request.user)
    displayed = records.filter(read_at__isnull=True) if unread else records
    page = Paginator(displayed, 20).get_page(request.GET.get("page"))
    context = {"page": page, "unread_view": unread}
    if unread:
        context["notification_preview"] = {"unread": page.paginator.count, "recent": records[:5]}
    return render(request, "notifications/feed.html", context)


@login_required(login_url="accounts:login")
@require_POST
def mark_read(request, pk=None):
    records = inbox(request.user)
    if pk is not None:
        get_object_or_404(records.only("pk"), pk=pk)
        records = records.filter(pk=pk)
    records.filter(read_at__isnull=True).update(read_at=timezone.now())
    messages.success(request, _("Notifications marked as read.") if pk is None else _("Notification marked as read."))
    url = reverse("notifications:feed")
    if request.POST.get("view") == "unread":
        url += "?view=unread"
    elif request.POST.get("page", "").isdecimal():
        url += f"?page={request.POST['page']}"
    return redirect(url)


@login_required(login_url="accounts:login")
@require_GET
@never_cache
def open_notification(request, pk):
    record = get_object_or_404(inbox(request.user), pk=pk)
    try:
        url = destination(request.user, record)
    except (ValidationError, ValueError):
        url = None
    if url:
        return redirect(url)
    messages.info(request, _("The related record is no longer available."))
    return redirect("notifications:feed")
