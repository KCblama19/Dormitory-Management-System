import logging

from django.db import DatabaseError, connections
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from config.operational_logging import event


@never_cache
@require_safe
def liveness(request):
    return JsonResponse({"status": "ok"})


@never_cache
@require_safe
def readiness(request):
    # Use a fresh health-only connection with bounded connection and SQL
    # startup settings. Keep the normal request connection untouched.
    database = connections["default"].copy(alias="readiness")
    options = database.settings_dict.setdefault("OPTIONS", {})
    options["connect_timeout"] = 2
    options["options"] = f'{options.get("options", "")} -c statement_timeout=1000'
    try:
        with database.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        event("database_probe", request=request, outcome="unavailable", level=logging.WARNING)
        return JsonResponse({"status": "unavailable"}, status=503)
    finally:
        database.close()
    return JsonResponse({"status": "ok"})
