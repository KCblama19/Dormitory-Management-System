"""Compatibility entry point for the existing DMS authentication settings."""

from apps.accounts.backends.profile_identifier_backend import ProfileIdentifierBackend


class MultiIdentifierBackend(ProfileIdentifierBackend):
    """Resolve IDs from Profiles, never from duplicate fields on User.

    Keep this class name because existing installations may already reference
    ``apps.accounts.backends.auth_backends.MultiIdentifierBackend``.
    """
