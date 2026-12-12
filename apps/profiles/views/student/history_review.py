from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.core.exceptions import ConflictError, ValidationError
from apps.core.forms import StyledFormMixin
from apps.core.policies import AcademicPolicy
from apps.profiles.student.services.history_review_service import confirm_history_review, history_review_pair


class PairForm(StyledFormMixin, forms.Form):
    kind = forms.ChoiceField(choices=[("campus", "Campus placement"), ("enrollment", "Program enrollment")])
    primary_id = forms.IntegerField(min_value=1, label="Continuous source record ID")
    annual_id = forms.IntegerField(min_value=1, label="Annual record ID")


@login_required
@require_http_methods(["GET", "POST"])
def review_history(request):
    if not AcademicPolicy.is_global_admin(request.user):
        raise HttpPermissionDenied
    form = PairForm(request.POST if request.method == "POST" else request.GET or None)
    context = {"form": form}
    if form.is_valid():
        pair = form.cleaned_data
        salt = f"profiles.history-review.{request.user.pk}"
        try:
            evidence = history_review_pair(actor=request.user, **pair)
            if request.method == "POST":
                snapshot = signing.loads(request.POST.get("review", ""), salt=salt)
                if snapshot["pair"] != pair:
                    raise ConflictError("The selected records changed. Review them again.")
                confirm_history_review(actor=request.user, **pair, evidence=snapshot["evidence"],
                                       reason=request.POST.get("reason", ""))
                messages.success(request, "Academic history decision recorded.")
                return redirect("profiles:history-review")
            context.update(evidence=evidence, review=signing.dumps({"pair": pair, "evidence": evidence}, salt=salt))
        except signing.BadSignature:
            form.add_error(None, "Open the record comparison before confirming.")
        except (ConflictError, ValidationError) as exc:
            form.add_error(None, str(exc))
    return render(request, "profiles/academic_year/history_review.html", context)
