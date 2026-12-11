"""Progressive enhancement for ordinary People and academic forms."""

from copy import copy
from urllib.parse import urlencode, urlsplit

from django.core.exceptions import PermissionDenied
from django.http import Http404, QueryDict
from django.template.loader import render_to_string
from django.urls import resolve, reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.utils.functional import cached_property


class ProfileFormDialogMixin:
    """Render the same authorized form in a dialog or standalone workspace."""

    dialog_directory = ""
    dialog_detail = ""
    dialog_size = "wide"

    @cached_property
    def dialog_origin(self):
        raw_origin = self.request.GET.get("dialog_origin", "")
        if not raw_origin or len(raw_origin) > 4096 or not raw_origin.startswith("/"):
            return ""
        try:
            origin = urlsplit(raw_origin)
        except ValueError:
            return ""
        allowed_paths = {reverse(self.dialog_directory)}
        if self.dialog_detail:
            allowed_paths.add(reverse(self.dialog_detail, kwargs={"pk": self.kwargs["pk"]}))
        if origin.netloc or origin.scheme or origin.fragment or origin.path not in allowed_paths:
            return ""
        return origin.geturl()

    @property
    def wants_dialog(self):
        return bool(
            self.dialog_origin
            and self.request.headers.get("X-Workspace-Dialog") == "1"
            and self.request.method == "GET"
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if self.wants_dialog or (self.request.method == "POST" and self.dialog_origin):
            # Filters and existing lifecycle dialogs may use the same field names.
            kwargs["prefix"] = "workspace-dialog"
        return kwargs

    def get_success_url(self):
        return self.dialog_origin or super().get_success_url()

    def dialog_context(self, context):
        return {
            **context,
            "dialog_size": self.dialog_size,
            "dialog_fields": self.template_name.replace(".html", "_fields.html"),
            "dialog_action": self.request.path + "?" + urlencode({"dialog_origin": self.dialog_origin}),
        }

    def render_to_response(self, context, **kwargs):
        if self.wants_dialog:
            response = self.response_class(
                request=self.request,
                template="includes/workspace_form_dialog.html",
                context=self.dialog_context(context),
                **kwargs,
            )
            add_never_cache_headers(response)
        else:
            response = super().render_to_response(context, **kwargs)
        patch_vary_headers(response, ("X-Workspace-Dialog",))
        return response

    def form_invalid(self, form):
        if self.dialog_origin:
            origin = urlsplit(self.dialog_origin)
            match = resolve(origin.path)
            # Run the existing workspace view as a read, including its own access checks.
            display_request = copy(self.request)
            display_request.method = "GET"
            display_request.path = display_request.path_info = origin.path
            display_request.GET = QueryDict(origin.query)
            display_request.resolver_match = match
            try:
                response = match.func(display_request, **match.kwargs)
            except (Http404, PermissionDenied):
                return super().form_invalid(form)

            if response.status_code == 200 and hasattr(response, "context_data"):
                response.context_data["workspace_form_dialog"] = render_to_string(
                    "includes/workspace_form_dialog.html",
                    self.dialog_context(self.get_context_data(form=form)),
                    request=self.request,
                )
                response.context_data["workspace_form_origin"] = self.dialog_origin
                response.context_data["workspace_form_url"] = self.request.path
                response.status_code = 422
                add_never_cache_headers(response)
                return response

        return super().form_invalid(form)
