"""Emit only allowlisted operational fields, including for Django errors."""

import json
import logging
from datetime import datetime, timezone
from time import monotonic
from uuid import uuid4


logger = logging.getLogger("campusdorm.operations")


def event(name, *, level=logging.INFO, request=None, **fields):
    if request is not None:
        match = request.resolver_match
        fields["route"] = match.view_name if match else "unresolved"
        fields["request_id"] = getattr(request, "operational_request_id", None)
    logger.log(level, name, extra={"event": name, "operational": fields})


class OperationalFormatter(logging.Formatter):
    fields = {
        "request_id", "route", "status", "duration_ms", "job_id", "outcome",
        "task", "rows", "queue_depth", "oldest_queued_seconds", "processing",
        "failed", "stalled", "blocked",
    }

    def format(self, record):
        data = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "severity": record.levelname,
            "event": getattr(record, "event", "django_security" if record.name.startswith(
                "django.security",
            ) else "django_event"),
        }
        for field, value in getattr(record, "operational", {}).items():
            if field in self.fields and value is not None:
                data[field] = value
        request = getattr(record, "request", None)
        if request is not None:
            data["request_id"] = getattr(request, "operational_request_id", None)
            match = request.resolver_match
            data["route"] = match.view_name if match else "unresolved"
        status = getattr(record, "status_code", None)
        if isinstance(status, int):
            data["status"] = status
        # Django messages, exception text and tracebacks can contain private
        # request values. The production handler deliberately omits them.
        return json.dumps(data, separators=(",", ":"))


class RequestTelemetryMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = monotonic()
        request.operational_request_id = uuid4().hex
        response = self.get_response(request)
        response["X-Request-ID"] = request.operational_request_id
        event(
            "http_request", request=request, status=response.status_code,
            duration_ms=round((monotonic() - start) * 1000, 2),
            level=logging.ERROR if response.status_code >= 500 else logging.INFO,
        )
        return response
