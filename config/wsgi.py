"""
WSGI config for dorm_system project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import atexit
import os

from django.core.wsgi import get_wsgi_application
from config.operational_logging import event

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()
event("application_start", task="wsgi")
atexit.register(event, "application_stop", task="wsgi")
