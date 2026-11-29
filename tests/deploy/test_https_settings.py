"""Tests for the production HTTPS settings and the SECRET_KEY guard."""

import json
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase, TestCase, override_settings

from league_gotta_bike.checks import check_secret_key

ROOT = Path(__file__).resolve().parents[2]

SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# What production gets when DEBUG=False (mirrors the block in settings.py).
PRODUCTION_HTTPS = {
    "SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https"),
    "SECURE_SSL_REDIRECT": True,
    "SECURE_REDIRECT_EXEMPT": [r"^healthz/?$"],
    "SESSION_COOKIE_SECURE": True,
    "CSRF_COOKIE_SECURE": True,
    "SECURE_HSTS_SECONDS": 3600,
}


def _load_settings(env):
    """Import settings in a fresh interpreter with the given environment and return key values."""
    names = [
        "DEBUG",
        "SECURE_PROXY_SSL_HEADER",
        "SECURE_SSL_REDIRECT",
        "SECURE_REDIRECT_EXEMPT",
        "SESSION_COOKIE_SECURE",
        "CSRF_COOKIE_SECURE",
        "SECURE_HSTS_SECONDS",
        "SECURE_HSTS_INCLUDE_SUBDOMAINS",
        "SECURE_HSTS_PRELOAD",
    ]
    code = (
        "import json; from league_gotta_bike import settings as s; "
        f"print(json.dumps({{n: getattr(s, n, None) for n in {names!r}}}))"
    )
    full_env = {**os.environ, "LOGFIRE_TOKEN": "", **env}
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=full_env, capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


class SettingsBlockTests(SimpleTestCase):
    """settings.py turns HTTPS hardening on only when DEBUG is False."""

    def test_production_values(self):
        values = _load_settings({"DEBUG": "False"})
        self.assertEqual(values["SECURE_PROXY_SSL_HEADER"], ["HTTP_X_FORWARDED_PROTO", "https"])
        self.assertTrue(values["SECURE_SSL_REDIRECT"])
        self.assertTrue(values["SESSION_COOKIE_SECURE"])
        self.assertTrue(values["CSRF_COOKIE_SECURE"])
        self.assertEqual(values["SECURE_HSTS_SECONDS"], 3600)
        self.assertFalse(values["SECURE_HSTS_INCLUDE_SUBDOMAINS"])
        self.assertFalse(values["SECURE_HSTS_PRELOAD"])

    def test_hsts_is_configurable(self):
        values = _load_settings({"DEBUG": "False", "SECURE_HSTS_SECONDS": "604800"})
        self.assertEqual(values["SECURE_HSTS_SECONDS"], 604800)

    def test_debug_leaves_http_alone(self):
        values = _load_settings({"DEBUG": "True"})
        self.assertIsNone(values["SECURE_PROXY_SSL_HEADER"])
        self.assertIsNone(values["SECURE_SSL_REDIRECT"])
        self.assertIsNone(values["SECURE_HSTS_SECONDS"])


@override_settings(ALLOWED_HOSTS=["teams.gotta.bike"], STORAGES=SIMPLE_STATIC, **PRODUCTION_HTTPS)
class HttpsBehaviourTests(TestCase):
    """How requests behave behind Railway's proxy with the production settings."""

    def test_plain_http_redirects_to_https(self):
        response = self.client.get("/accounts/login/", HTTP_HOST="teams.gotta.bike")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "https://teams.gotta.bike/accounts/login/")

    def test_forwarded_https_is_served_with_hsts(self):
        response = self.client.get("/accounts/login/", HTTP_HOST="teams.gotta.bike", HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Strict-Transport-Security"], "max-age=3600")

    def test_healthz_over_plain_http_is_not_redirected(self):
        """Railway's healthcheck uses plain HTTP and its own Host."""
        response = self.client.get("/healthz", HTTP_HOST="healthcheck.railway.app")
        self.assertEqual(response.status_code, 200)

    def test_redirect_exemption_covers_healthz(self):
        """Even past HealthCheckMiddleware, SecurityMiddleware would not redirect /healthz."""
        from django.http import HttpResponse
        from django.middleware.security import SecurityMiddleware
        from django.test import RequestFactory

        mw = SecurityMiddleware(lambda r: HttpResponse("ok"))
        for path in ("/healthz", "/healthz/"):
            request = RequestFactory().get(path, HTTP_HOST="teams.gotta.bike")
            self.assertIsNone(mw.process_request(request), path)

    def test_cookies_are_secure(self):
        response = self.client.get("/accounts/login/", HTTP_HOST="teams.gotta.bike", HTTP_X_FORWARDED_PROTO="https")
        self.assertTrue(response.cookies["csrftoken"]["secure"])


class SecretKeyCheckTests(SimpleTestCase):
    """The system check that stops a deploy using an insecure SECRET_KEY."""

    @override_settings(DEBUG=False, SECRET_KEY="django-insecure-change-this-in-production")
    def test_insecure_default_is_refused(self):
        self.assertEqual([e.id for e in check_secret_key(None)], ["league_gotta_bike.E001"])

    @override_settings(DEBUG=False, SECRET_KEY="your-secret-key-here-change-in-production")
    def test_example_placeholder_is_refused(self):
        self.assertEqual(len(check_secret_key(None)), 1)

    @override_settings(DEBUG=False, SECRET_KEY="short")
    def test_short_key_is_refused(self):
        self.assertEqual(len(check_secret_key(None)), 1)

    @override_settings(DEBUG=False, SECRET_KEY="k" * 50)
    def test_real_key_passes(self):
        self.assertEqual(check_secret_key(None), [])

    @override_settings(DEBUG=True, SECRET_KEY="django-insecure-change-this-in-production")
    def test_debug_allows_default(self):
        self.assertEqual(check_secret_key(None), [])
