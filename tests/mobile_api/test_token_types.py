"""Only access tokens authenticate mobile API requests; refresh tokens only refresh."""

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.mobile_api.jwt_utils import (
    generate_access_token,
    generate_refresh_token,
    get_user_from_token,
)

User = get_user_model()

ME_URL = "/api/mobile/auth/me"
REFRESH_URL = "/api/mobile/auth/refresh"


class TokenTypeTestCase(TestCase):
    """A refresh token must not work as a bearer access token."""

    def setUp(self):
        """Create an active user."""
        self.user = User.objects.create_user(
            username="rider",
            email="rider@example.com",
            password="pw-12345-long",  # ruff: ignore[hardcoded-password-func-arg]
            first_name="Road",
            last_name="Rider",
        )

    def _get_me(self, token):
        return self.client.get(ME_URL, HTTP_AUTHORIZATION=f"Bearer {token}")

    def test_access_token_authenticates(self):
        """An access token is accepted on a protected endpoint."""
        response = self._get_me(generate_access_token(self.user))
        self.assertEqual(response.status_code, 200)

    def test_refresh_token_rejected_as_access_token(self):
        """A refresh token is refused on a protected endpoint."""
        response = self._get_me(generate_refresh_token(self.user))
        self.assertEqual(response.status_code, 401)
        self.assertIsNone(get_user_from_token(generate_refresh_token(self.user)))

    def test_inactive_user_access_token_rejected(self):
        """An access token for a deactivated user no longer authenticates."""
        token = generate_access_token(self.user)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self._get_me(token).status_code, 401)

    def test_refresh_endpoint_accepts_refresh_token(self):
        """The refresh endpoint still issues new tokens from a refresh token."""
        response = self.client.post(
            REFRESH_URL,
            data={"refresh": generate_refresh_token(self.user)},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        new_access = response.json()["access"]
        self.assertEqual(self._get_me(new_access).status_code, 200)

    def test_refresh_endpoint_rejects_access_token(self):
        """The refresh endpoint refuses an access token."""
        response = self.client.post(
            REFRESH_URL,
            data={"refresh": generate_access_token(self.user)},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 401)
