"""System checks for production configuration.

``manage.py migrate`` runs system checks, and entrypoint.sh runs migrate with ``set -e`` before
starting Daphne, so an Error here stops a misconfigured deploy before it takes traffic.
The Docker build has no SECRET_KEY: collectstatic skips checks on its own, and the Dockerfile
runs `tailwind --skip-checks build`.
"""

from django.conf import settings
from django.core.checks import Error, register

# Values that are known placeholders, never real keys.
PLACEHOLDER_SECRET_KEYS = {
    "your-secret-key-here-change-in-production",  # .env.example
}


@register("security", deploy=False)
def check_secret_key(app_configs, **kwargs):
    """Refuse the built-in insecure SECRET_KEY (or a placeholder) when DEBUG is off."""
    if settings.DEBUG:
        return []
    key = settings.SECRET_KEY or ""
    if key.startswith("django-insecure") or key in PLACEHOLDER_SECRET_KEYS or len(key) < 32:
        return [
            Error(
                "SECRET_KEY is missing, too short, or an insecure default while DEBUG is False.",
                hint="Set a long random SECRET_KEY environment variable, e.g. from "
                "`python -c 'from django.core.management.utils import get_random_secret_key as g; print(g())'`.",
                id="league_gotta_bike.E001",
            )
        ]
    return []
