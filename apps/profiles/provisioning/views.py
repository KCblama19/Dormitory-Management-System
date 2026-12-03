"""Shared web presentation for institutional credential operations."""

from django.contrib import messages
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    UserPassesTestMixin,
)
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables

from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from apps.core.policies import AccountPolicy
from apps.profiles.provisioning.credential_service import (
    CredentialReissueService,
)
from apps.profiles.provisioning.forms import CredentialReissueForm
from apps.profiles.provisioning.service import ProvisioningResult
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.student_models import Student


def profile_identity(profile: Student | Staff) -> tuple[str, str]:
    """Return the resource type and its institutional identifier."""

    if isinstance(profile, Student):
        return "student", profile.student_id

    return "staff", profile.staff_id


@sensitive_variables()
def render_credential_receipt(
    request: HttpRequest,
    *,
    result: ProvisioningResult,
    reissued: bool = False,
) -> HttpResponse:
    """Disclose newly issued credentials only in the current response."""

    kind, identifier = profile_identity(result.profile)

    title = (
        "Temporary password reissued"
        if reissued
        else f"{kind.capitalize()} provisioned successfully"
    )

    response = render(
        request,
        "profiles/provisioning/receipt.html",
        {
            "title": title,
            "profile_type": kind.capitalize(),
            "full_name": result.profile.full_name,
            "institutional_id": identifier,
            "temporary_password": result.temporary_password,
            "reissued": reissued,
            "profile_url": reverse(
                f"profiles:{kind}-detail",
                kwargs={"pk": result.profile.pk},
            ),
            "provision_url": reverse(
                f"profiles:{kind}-create",
            ),
        },
    )

    add_never_cache_headers(response)

    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"

    # Permit local receipt JavaScript but no third-party scripts,
    # network connections, embedded frames or form submissions.
    response["Content-Security-Policy"] = (
        "default-src 'none'; "
        "script-src 'self'; "
        "style-src 'self' https://cdn.jsdelivr.net; "
        "font-src 'self' https://cdn.jsdelivr.net; "
        "img-src 'self' data:; "
        "base-uri 'none'; "
        "frame-ancestors 'none'; "
        "form-action 'none'"
    )

    return response


def credential_management_context(
    *,
    actor,
    profile: Student | Staff,
) -> dict | None:
    """Prepare an eligible credential replacement confirmation."""

    service = CredentialReissueService

    if not service.can_manage_credentials(actor, profile):
        return None

    account = profile.user

    if service.get_reissue_blocker(
        profile=profile,
        account=account,
    ):
        return None

    kind, identifier = profile_identity(profile)

    return {
        "full_name": profile.full_name,
        "identifier": identifier,
        "url": reverse(
            f"profiles:{kind}-reissue-credentials",
            kwargs={"pk": profile.pk},
        ),
        "form": CredentialReissueForm(
            initial={
                "expected_token": service.confirmation_token(
                    profile=profile,
                    account=account,
                ),
            },
            auto_id="id_credential_reissue_%s",
        ),
    }


@method_decorator(never_cache, name="dispatch")
class CredentialReissueView(
    LoginRequiredMixin,
    UserPassesTestMixin,
    View,
):
    """Handle an administrator's confirmed credential replacement."""

    http_method_names = ["post", "options"]

    profile_model = None

    def test_func(self) -> bool:
        return AccountPolicy.is_global_admin(self.request.user)

    @sensitive_variables()
    def post(
        self,
        request: HttpRequest,
        pk: int,
    ) -> HttpResponse:

        profile = get_object_or_404(
            self.profile_model,
            pk=pk,
        )

        kind, _ = profile_identity(profile)

        profile_url = reverse(
            f"profiles:{kind}-detail",
            kwargs={"pk": profile.pk},
        )

        failure_url = f"{profile_url}#account-information"

        form = CredentialReissueForm(request.POST)

        if not form.is_valid():
            messages.error(
                request,
                "Invalid credential confirmation. Review the current profile.",
            )
            return redirect(failure_url)

        try:
            result = CredentialReissueService.reissue(
                actor=request.user,
                profile=profile,
                **form.cleaned_data,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))
            return redirect(failure_url)

        return render_credential_receipt(
            request,
            result=result,
            reissued=True,
        )


class StudentCredentialReissueView(CredentialReissueView):
    profile_model = Student


class StaffCredentialReissueView(CredentialReissueView):
    profile_model = Staff