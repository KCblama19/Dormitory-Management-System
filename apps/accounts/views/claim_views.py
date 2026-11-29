"""Session-based claim wizard for university-provisioned accounts.

Claiming requires three successful steps for the *same* account:
  1. Institutional ID + temporary password
  2. Date-of-birth verification
  3. A new password

The session records completion of each step; knowing an account UUID alone
must never authorize step 3.
"""

from datetime import timedelta
from uuid import UUID

from django.contrib import messages
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import FormView

from apps.accounts.forms.claim_forms import (
    UpdateUserPasswordForm,
    VerifyUserCredentialsForm,
    VerifyUserDOBForm,
)
from apps.accounts.models import User
from apps.accounts.services.claim_service import ClaimService


CLAIM_WINDOW = timedelta(minutes=15)
MAX_DOB_ATTEMPTS = 5
_CLAIM_KEYS = (
    "claim_user_id", "claim_verified_at", "claim_dob_verified", "claim_dob_attempts",
)


def _clear_claim(request):
    """Remove only the claim wizard's state, not the user's other session data."""
    for key in _CLAIM_KEYS:
        request.session.pop(key, None)


def _claim_user(request, *, require_dob=False):
    """Return an eligible account only for a valid, non-expired claim session."""
    raw_id = request.session.get("claim_user_id")
    verified_at = request.session.get("claim_verified_at")
    if not raw_id or not isinstance(verified_at, (int, float)):
        return None

    try:
        account_id = UUID(str(raw_id))
        age = timezone.now().timestamp() - verified_at
    except (TypeError, ValueError, OverflowError):
        return None

    if age < 0 or age > CLAIM_WINDOW.total_seconds():
        return None

    if require_dob and request.session.get("claim_dob_verified") is not True:
        return None

    return User.objects.filter(
        pk=account_id,
        is_active=True,
        is_claimed=False,
        accountStatus=User.AccountStatus.ACTIVE,
    ).first()


class ClaimSessionMixin:
    """Reject a direct request to a later claim step without proof."""

    require_dob = False

    def dispatch(self, request, *args, **kwargs):
        user = _claim_user(request, require_dob=self.require_dob)
        if user is None:
            _clear_claim(request)
            messages.error(request, "Verification expired. Please start again.")
            return redirect("accounts:verify-credentials")
        self.claim_user = user
        return super().dispatch(request, *args, **kwargs)

class ClaimFormView(FormView):
    """Provide consistent presentation for the three claiming stages.

    I keep workflow presentation separate from claim-session
    verification and account activation logic.
    """

    template_name = "accounts/claim_account.html"

    workflow_steps = (
        ("verify_credentials", "Credentials"),
        ("verify_date_of_birth", "Verify identity"),
        ("update_password", "Set password"),
    )

    def get_context_data(self, **kwargs) -> dict:
        """Describe workflow progress using the current server-side stage."""
        context = super().get_context_data(**kwargs)

        step_keys = [key for key, _ in self.workflow_steps]
        current_index = step_keys.index(context["step"])

        steps = []

        for index, (_, label) in enumerate(self.workflow_steps):
            if index < current_index:
                state = "completed"
            elif index == current_index:
                state = "current"
            else:
                state = "upcoming"

            steps.append(
                {
                    "label": label,
                    "state": state,
                }
            )

        context.update(
            steps=steps,
            current_step=current_index + 1,
        )

        return context
    
class VerifyCredentialsView(FormView):
    template_name="accounts/claim_account.html"
    form_class = VerifyUserCredentialsForm
    success_url = reverse_lazy("accounts:verify-dob")
    extra_context = {
        "step": "verify_credentials",
        "title": "Verify your credentials",
        "description": (
            "Enter your institutional ID and the temporary password "
            "provided by your university."
        ),
        "submit_label": "Continue",
    }

    def form_valid(self, form):
        user = ClaimService.verify_user_credentials(
            identifier=form.cleaned_data["identifier"],
            temp_password=form.cleaned_data["temp_password"],
        )
        if user is None:
            form.add_error(None, "Invalid institutional ID or temporary password.")
            return self.form_invalid(form)

        # A new claim attempt cannot inherit DOB verification from an older one.
        _clear_claim(self.request)
        self.request.session.cycle_key()
        self.request.session["claim_user_id"] = str(user.pk)
        self.request.session["claim_verified_at"] = timezone.now().timestamp()
        self.request.session["claim_dob_verified"] = False
        self.request.session["claim_dob_attempts"] = 0
        return super().form_valid(form)


class VerifyUserDOBView(ClaimSessionMixin, ClaimFormView):
    template_name="accounts/claim_account.html"
    form_class = VerifyUserDOBForm
    success_url = reverse_lazy("accounts:update-password")

    extra_context = {
        "step": "verify_date_of_birth",
        "title": "Verify your identity",
        "description": (
            "Confirm your date of birth to verify that this "
            "institutional account belongs to you."
        ),
        "submit_label": "Continue",
    }

    def form_valid(self, form):
        if ClaimService.verify_user_DOB(
            user=self.claim_user,
            date_of_birth=form.cleaned_data["date_of_birth"],
        ):
            self.request.session["claim_dob_verified"] = True
            return super().form_valid(form)

        attempts = self.request.session.get("claim_dob_attempts", 0) + 1
        self.request.session["claim_dob_attempts"] = attempts
        if attempts >= MAX_DOB_ATTEMPTS:
            _clear_claim(self.request)
            messages.error(self.request, "Too many attempts. Start verification again.")
            return redirect("accounts:verify-credentials")

        form.add_error("date_of_birth", "Date of birth does not match our records.")
        return self.form_invalid(form)


class UpdatePasswordView(ClaimSessionMixin, ClaimFormView):
    template_name="accounts/claim_account.html"
    form_class = UpdateUserPasswordForm
    success_url = reverse_lazy("accounts:login")
    require_dob = True

    extra_context = {
        "step": "update_password",
        "title": "Set your account password",
        "description": (
            "Choose a secure password to replace your temporary "
            "password and activate your account."
        ),
        "submit_label": "Activate account",
    }

    def form_valid(self, form):
        try:
            updated = ClaimService.update_user_password(
                user=self.claim_user,
                new_password=form.cleaned_data["new_password"],
            )
        except DjangoValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)

        if updated is None:
            _clear_claim(self.request)
            messages.error(self.request, "This account can no longer be claimed.")
            return redirect("accounts:verify-credentials")

        _clear_claim(self.request)
        messages.success(self.request, "Account claimed. You can now sign in.")
        return super().form_valid(form)
