"""MFA management pages: allauth serves them at /accounts/2fa/."""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


# Tests run with DEBUG=False, so swap out the manifest storage (no collectstatic here).
@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class MfaUrlsTestCase(TestCase):
    """MFA pages render, and the old /accounts/mfa/ path redirects."""

    def setUp(self):
        """Log in a user without MFA set up."""
        self.user = get_user_model().objects.create_user(
            username="mfauser",
            email="mfa@example.com",
            first_name="Mfa",
            last_name="User",
        )
        self.client.force_login(self.user)

    def test_mfa_index_renders(self):
        """The MFA overview page renders."""
        response = self.client.get(reverse("mfa_index"))
        self.assertEqual(response.status_code, 200)

    def test_legacy_mfa_url_redirects(self):
        """/accounts/mfa/ redirects to /accounts/2fa/."""
        response = self.client.get("/accounts/mfa/")
        self.assertRedirects(response, "/accounts/2fa/", fetch_redirect_response=False)

    def test_legacy_mfa_subpath_redirects(self):
        """Sub-paths and query strings carry over in the redirect."""
        response = self.client.get("/accounts/mfa/webauthn/?next=/x/")
        self.assertRedirects(
            response, "/accounts/2fa/webauthn/?next=/x/", fetch_redirect_response=False
        )

    def test_passkey_list_renders(self):
        """The passkey list renders (it needs django.contrib.humanize)."""
        response = self.client.get(reverse("mfa_list_webauthn"))
        self.assertEqual(response.status_code, 200)
