"""Tests for /healthz and the deploy info (commit + deploy time) in the footer."""

from unittest import mock

from django.test import TestCase, override_settings

from league_gotta_bike import context_processors

SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(ALLOWED_HOSTS=["teams.gotta.bike"], STORAGES=SIMPLE_STATIC)
class HealthzTests(TestCase):
    """/healthz must answer Railway's healthcheck, whose Host is not in ALLOWED_HOSTS."""

    def test_ok_for_railway_healthcheck_host(self):
        """Railway's healthcheck host gets a 200 instead of DisallowedHost's 400."""
        response = self.client.get("/healthz", HTTP_HOST="healthcheck.railway.app")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_trailing_slash(self):
        """/healthz/ works too."""
        response = self.client.get("/healthz/", HTTP_HOST="teams.gotta.bike")
        self.assertEqual(response.status_code, 200)

    def test_other_paths_still_validate_host(self):
        """The bypass is only for /healthz."""
        response = self.client.get("/accounts/login/", HTTP_HOST="healthcheck.railway.app")
        self.assertEqual(response.status_code, 400)

    def test_database_down_returns_503(self):
        """An unreachable database makes the check fail."""
        with mock.patch("league_gotta_bike.health.connection.cursor", side_effect=RuntimeError("down")):
            response = self.client.get("/healthz", HTTP_HOST="teams.gotta.bike")
        self.assertEqual(response.status_code, 503)


@override_settings(STORAGES=SIMPLE_STATIC)
class DeployInfoFooterTests(TestCase):
    """The footer shows the short commit and the deploy time when they are known."""

    def test_footer_shows_commit_and_time(self):
        """Both values render, with the commit linking to GitHub."""
        sha = "d7aad4e2d0c4b702548ec5baafe8367eaa2819a5"
        with (
            mock.patch.object(context_processors, "_COMMIT_SHA", sha),
            mock.patch.object(context_processors, "_DEPLOYED_AT", "2026-11-28 18:41 UTC"),
        ):
            response = self.client.get("/accounts/login/")
        self.assertContains(response, f"/commit/{sha}")
        self.assertContains(response, ">d7aad4e</a>")
        self.assertContains(response, "deployed 2026-11-28 18:41 UTC")

    def test_footer_hidden_without_deploy_info(self):
        """Local runs without the env vars show nothing."""
        with (
            mock.patch.object(context_processors, "_COMMIT_SHA", ""),
            mock.patch.object(context_processors, "_DEPLOYED_AT", ""),
        ):
            response = self.client.get("/accounts/login/")
        self.assertNotContains(response, "Deploy info")
