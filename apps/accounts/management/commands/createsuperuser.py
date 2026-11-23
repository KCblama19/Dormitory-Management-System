"""Use Django's createsuperuser prompts for username, email, and date of birth.

An admin email is sufficient; an institutional staff ID is optional. Additional
admin accounts can also be provisioned with the interactive create_user command.
"""

from django.contrib.auth.management.commands.createsuperuser import Command  # noqa: F401
