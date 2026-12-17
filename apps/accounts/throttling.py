"""PostgreSQL-backed budgets shared by every application process."""

from ipaddress import ip_address, ip_network

from django.conf import settings
from django.db import DatabaseError, connection
from django.http import HttpResponse
from django.utils.cache import add_never_cache_headers
from django.utils.crypto import salted_hmac

from apps.accounts.models import AuthThrottleBucket
from config.operational_logging import event


WINDOW_SECONDS = 15 * 60
LIMITS = {
    "accounts:login": (240, 16, "identifier"),
    "admin:login": (120, 16, "username"),
    "accounts:verify-credentials": (120, 12, "identifier"),
    "accounts:verify-dob": (120, 15, None),
    "accounts:update-password": (120, 15, None),
}


def _source(request):
    try:
        peer = ip_address(request.META.get("REMOTE_ADDR", ""))
        if peer.compressed in settings.AUTH_THROTTLE_TRUSTED_PROXIES:
            peer = ip_address(request.META.get("HTTP_X_REAL_IP", ""))
    except ValueError:
        return "unknown"
    if peer.version == 6 and peer.ipv4_mapped:
        peer = peer.ipv4_mapped
    prefix = 32 if peer.version == 4 else 64
    return str(ip_network((peer, prefix), strict=False))


def _consume(key, limit):
    digest = salted_hmac("campusdorm.auth-throttle", key, algorithm="sha256").hexdigest()
    table = connection.ops.quote_name(AuthThrottleBucket._meta.db_table)
    # Use the database clock and increment in a single statement. Saturate
    # counters at the first denied attempt to keep hostile repeats bounded.
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            INSERT INTO {table} (key, hits, expires_at)
            VALUES (%s, 1, statement_timestamp() + make_interval(secs => %s))
            ON CONFLICT (key) DO UPDATE SET
                hits = CASE WHEN {table}.expires_at <= statement_timestamp()
                    THEN 1 ELSE LEAST({table}.hits + 1, %s) END,
                expires_at = CASE WHEN {table}.expires_at <= statement_timestamp()
                    THEN excluded.expires_at ELSE {table}.expires_at END
            RETURNING hits
            """,
            [digest, WINDOW_SECONDS, limit + 1],
        )
        return cursor.fetchone()[0] <= limit


class AuthenticationThrottleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if not settings.AUTH_THROTTLE_ENABLED or request.method != "POST":
            return None
        route = request.resolver_match.view_name
        if route not in LIMITS:
            return None
        network_limit, scoped_limit, identifier_field = LIMITS[route]
        source = _source(request)
        network_key = f"{route}|{source}"
        try:
            allowed = _consume(network_key, network_limit)
            if allowed:
                identifier = (
                    request.POST.get(identifier_field, "").strip().casefold()[:254]
                    if identifier_field else request.session.get("claim_user_id") or "unverified"
                )
                allowed = _consume(f"{network_key}|{identifier}", scoped_limit)
        except DatabaseError:
            event("authentication_throttle", request=request, outcome="database_unavailable")
            response = HttpResponse("Sign-in verification is temporarily unavailable.", status=503)
        else:
            if allowed:
                return None
            event("authentication_throttle", request=request, outcome="limited")
            response = HttpResponse("Too many attempts. Try again shortly.", status=429)
            response["Retry-After"] = WINDOW_SECONDS
        add_never_cache_headers(response)
        return response
