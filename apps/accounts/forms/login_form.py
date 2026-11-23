"""Multi-identifier login form for the DMS authentication backend."""

from django import forms
from django.contrib.auth import authenticate


class LoginForm(forms.Form):
    identifier = forms.CharField(max_length=254)
    password = forms.CharField(widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop("request", None)
        super().__init__(*args, **kwargs)
        self.user = None

    def clean_identifier(self):
        return self.cleaned_data["identifier"].strip()

    def clean(self):
        data = super().clean()
        if not data.get("identifier") or not data.get("password"):
            return data
        user = authenticate(
            request=self.request,
            username=data["identifier"], password=data["password"],
        )
        # Defense in depth: even if another backend allows it, an unclaimed
        # user cannot log in by presenting their temporary claim password.
        if (
            user is None or not user.is_claimed or not user.is_active
            or user.accountStatus != user.AccountStatus.ACTIVE
        ):
            raise forms.ValidationError("Invalid credentials or account not activated.")
        self.user = user
        return data
