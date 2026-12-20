"""Authentication screens for the Django-rendered DMS application."""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import FormView, TemplateView

from apps.accounts.dashboard import dashboard_context
from apps.accounts.forms.login_form import LoginForm
from config.operational_logging import event


class DashBoardView(LoginRequiredMixin, TemplateView):
    """Render the authenticated workspace."""

    template_name = "accounts/dashboard.html"
    login_url = reverse_lazy("accounts:login")

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs, **dashboard_context(self.request.user, self.request.GET))

class LogInView(FormView):
    """Authenticate an activated institutional account."""

    template_name = "accounts/login.html"
    form_class = LoginForm
    success_url = reverse_lazy("accounts:dashboard")

    @method_decorator(never_cache)
    @method_decorator(sensitive_post_parameters())
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("accounts:dashboard")

        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self) -> dict:
        """Provide the current request to the authentication form."""
        kwargs = super().get_form_kwargs()
        kwargs["request"] = self.request

        return kwargs

    def get_redirect_url(self) -> str:
        """
        Return the requested destination only when it is safe.

        I prefer the submitted form value and fall back to the
        query parameter. External hosts and insecure redirects
        from HTTPS requests are rejected.
        """
        redirect_url = self.request.POST.get(
            "next",
            self.request.GET.get("next", ""),
        )

        if url_has_allowed_host_and_scheme(
            url=redirect_url,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            return redirect_url

        return ""

    def get_context_data(self, **kwargs) -> dict:
        """Preserve the validated destination across form submissions."""
        context = super().get_context_data(**kwargs)
        context["next"] = self.get_redirect_url()

        return context

    def get_success_url(self) -> str:
        """Return to the requested page or the default workspace."""
        return self.get_redirect_url() or super().get_success_url()

    def form_invalid(self, form):
        event("authentication_verification", request=self.request, outcome="rejected")
        return super().form_invalid(form)

    def form_valid(self, form):
        """Establish an authenticated session using the validated user."""
        login(self.request, form.user)

        messages.success(
            self.request,
            "You are now signed in.",
        )

        return super().form_valid(form)


class LogoutView(View):
    """Terminate the authenticated session through POST only."""

    @method_decorator(never_cache)
    def post(self, request, *args, **kwargs):
        logout(request)

        messages.success(
            request,
            "You have signed out.",
        )

        return redirect("accounts:login")
