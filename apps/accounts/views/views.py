"""Authentication screens for the Django-rendered DMS application."""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.accounts.forms.login_form import LoginForm


class DashBoardView(LoginRequiredMixin, TemplateView):
    template_name = "accounts/dashboard.html"
    login_url = reverse_lazy("accounts:login")


class LogInView(FormView):
    """Use the login form's validated user without duplicating authentication."""

    template_name = "accounts/login.html"
    form_class = LoginForm
    success_url = reverse_lazy("accounts:dashboard")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("accounts:dashboard")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["request"] = self.request
        return kwargs

    def form_valid(self, form):
        login(self.request, form.user)
        messages.success(self.request, "You are now signed in.")
        return super().form_valid(form)


class LogoutView(View):
    """Log out via POST only; GET must not change session state."""

    def post(self, request, *args, **kwargs):
        logout(request)
        messages.success(request, "You have signed out.")
        return redirect("accounts:login")
