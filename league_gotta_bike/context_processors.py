"""Context processors for making settings available in templates."""

import os

from constance import config
from django.conf import settings


def mfa_settings(request):
    """Make MFA settings available in all templates."""
    return {
        "MFA_PASSKEY_LOGIN_ENABLED": getattr(settings, "MFA_PASSKEY_LOGIN_ENABLED", False),
        "MFA_PASSKEY_SIGNUP_ENABLED": getattr(settings, "MFA_PASSKEY_SIGNUP_ENABLED", False),
    }


def site_settings(request):
    """Make constance site settings available in all templates."""
    return {
        "SITE_NAME": config.SITE_NAME,
        "SITE_MESSAGE": config.SITE_MESSAGE,
    }


# Read once per process. Railway sets RAILWAY_GIT_COMMIT_SHA for GitHub-sourced deploys;
# entrypoint.sh sets DEPLOYED_AT (UTC) when the container starts.
_COMMIT_SHA = os.environ.get("RAILWAY_GIT_COMMIT_SHA", "")
_DEPLOYED_AT = os.environ.get("DEPLOYED_AT", "")


def deploy_info(request):
    """Expose the deployed commit and deploy time (UTC) for the footer."""
    return {
        "DEPLOY_COMMIT": _COMMIT_SHA,
        "DEPLOY_COMMIT_SHORT": _COMMIT_SHA[:7],
        "DEPLOYED_AT": _DEPLOYED_AT,
    }
