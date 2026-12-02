"""Secure credential generation for institutional account provisioning."""

import secrets


def generate_temporary_password() -> str:
    """
    Generate a cryptographically secure temporary claim password.

    Twenty-four random bytes provide 192 bits of randomness.
    URL-safe encoding makes the credential convenient to distribute
    without introducing whitespace or problematic punctuation.

    The caller must hash the password before storing it and must
    restrict any plaintext disclosure to the authorized workflow.
    """

    return "P" + secrets.token_urlsafe(24)