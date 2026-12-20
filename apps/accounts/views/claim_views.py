"""Session-based claim wizard for university-provisioned accounts.

Claiming requires three successful steps for the *same* account:
  1. Institutional ID + temporary password
  2. Date-of-birth verification
  3. A new password

The session records completion of each step; knowing an account UUID alone
must never authorize step 3.
"""
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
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
from config.operational_logging import event


CLAIM_WINDOW = timedelta(minutes=15)
MAX_DOB_ATTEMPTS = 5
_CLAIM_KEYS = (
    "claim_user_id",
    "claim_verified_at",
    "claim_auth_hash",
    "claim_dob_verified",
    "claim_dob_attempts",
)


def _clear_claim(request):
    """Remove only the claim wizard's state, not the user's other session data."""
    for key in _CLAIM_KEYS:
        request.session.pop(key, None)


def _claim_user(request, *, require_dob: bool = False) -> User | None:
    """
    Return an eligible account for a valid claim session.

    The session must belong to the same account and password
    state that passed the original credential verification.
    """
    raw_id = request.session.get("claim_user_id")
    verified_at = request.session.get("claim_verified_at")
    auth_hash = request.session.get("claim_auth_hash")

    if (
        not raw_id
        or not isinstance(verified_at, (int, float))
        or not isinstance(auth_hash, str)
        or not auth_hash
    ):
        return None

    try:
        account_id = UUID(str(raw_id))
        age = timezone.now().timestamp() - verified_at

    except (TypeError, ValueError, OverflowError):
        return None

    if not 0 <= age <= CLAIM_WINDOW.total_seconds():
        return None

    if (
        require_dob
        and request.session.get("claim_dob_verified") is not True
    ):
        return None

    user = User.objects.filter(
        pk=account_id,
        is_active=True,
        is_claimed=False,
        accountStatus=User.AccountStatus.ACTIVE,
    ).first()

    if user is None:
        return None

    # Changing the temporary password invalidates the proof
    # established during the original credential verification.
    if not constant_time_compare(
        auth_hash,
        user.get_session_auth_hash(),
    ):
        return None

    return user

class ClaimSessionMixin:
    """Protect later stages of the account claiming workflow."""

    require_dob = False

    @method_decorator(never_cache)
    def dispatch(self, request, *args, **kwargs):
        # Let ClaimFormView handle authenticated users before
        # attempting to validate an anonymous claim session.
        if request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)

        user = _claim_user(
            request,
            require_dob=self.require_dob,
        )

        if user is None:
            _clear_claim(request)

            messages.error(
                request,
                "Verification expired. Please start again.",
            )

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

    def form_invalid(self, form):
        event("authentication_verification", request=self.request, outcome="rejected")
        return super().form_invalid(form)
    
    @method_decorator(never_cache)
    @method_decorator(sensitive_post_parameters())
    def dispatch(self, request, *args, **kwargs):
        """Account claiming is available only outside authenticated sessions."""
        if request.user.is_authenticated:
            _clear_claim(request)
            return redirect("accounts:dashboard")

        return super().dispatch(request, *args, **kwargs)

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
    
class VerifyCredentialsView(ClaimFormView):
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
    
    def post(self, request, *args, **kwargs):
        """A new credential submission invalidates previous verification."""
        _clear_claim(request)

        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        """Establish a fresh claim session after verifying credentials."""
        user = ClaimService.verify_user_credentials(
            identifier=form.cleaned_data["identifier"],
            temp_password=form.cleaned_data["temp_password"],
        )

        if user is None:
            form.add_error(
                None,
                "Invalid institutional ID or temporary password.",
            )

            return self.form_invalid(form)

        # Rotate the session identifier before establishing
        # authorization for the remaining claiming stages.
        self.request.session.cycle_key()

        self.request.session["claim_user_id"] = str(user.pk)

        self.request.session["claim_verified_at"] = (
            timezone.now().timestamp()
        )

        self.request.session["claim_auth_hash"] = (
            user.get_session_auth_hash()
        )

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
    
    def post(self, request, *args, **kwargs):
        """Require fresh identity verification after another DOB submission."""
        self.request.session["claim_dob_verified"] = False

        return super().post(request, *args, **kwargs)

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
            event("authentication_verification", request=self.request, outcome="session_limit")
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
                expected_auth_hash=self.request.session["claim_auth_hash"],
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
