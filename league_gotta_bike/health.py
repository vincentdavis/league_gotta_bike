"""Health check served at /healthz for Railway's deploy healthcheck.

It runs as the first middleware so it answers before Django validates the Host header:
Railway's healthcheck sends ``Host: healthcheck.railway.app``, which is not in
ALLOWED_HOSTS, so any normal view would return 400.
"""

from django.db import connection
from django.http import JsonResponse

HEALTHZ_PATH = "/healthz"


class HealthCheckMiddleware:
    """Return 200 if the app and database are up, 503 if the database is unreachable."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        """Answer /healthz directly; pass every other request through."""
        if request.path_info.rstrip("/") != HEALTHZ_PATH:
            return self.get_response(request)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception as exc:
            return JsonResponse({"status": "error", "database": str(exc.__class__.__name__)}, status=503)
        return JsonResponse({"status": "ok"})
