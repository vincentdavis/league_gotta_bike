"""Mobile API login: MFA must be enforced and failed logins rate limited."""

import time

from allauth.account.models import EmailAddress
from allauth.mfa import app_settings as mfa_settings
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

LOGIN_URL = "/api/mobile/auth/login"
PASSWORD = "correct-horse-battery-staple"  # ruff: ignore[hardcoded-password-string]
WRONG_PASSWORD = "wrong"  # ruff: ignore[hardcoded-password-string]


def current_totp(secret: str) -> str:
    """Return the TOTP code for the current time step."""
    counter = int(time.time()) // mfa_settings.TOTP_PERIOD
    return format_hotp_value(hotp_value(secret, counter))


class MobileLoginTestCase(TestCase):
    """POST /api/mobile/auth/login."""

    def setUp(self):
        """Create a verified user and clear the rate limit cache."""
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="rider",
            email="rider@example.com",
            password=PASSWORD,
            first_name="Ride",
            last_name="R",
        )
        EmailAddress.objects.create(user=self.user, email=self.user.email, verified=True, primary=True)

    def tearDown(self):
        """Clear the rate limit cache."""
        cache.clear()

    def login(self, password=PASSWORD, mfa_code=None, username="rider"):
        """Post a login request."""
        body = {"username": username, "password": password}
        if mfa_code is not None:
            body["mfa_code"] = mfa_code
        return self.client.post(LOGIN_URL, body, content_type="application/json")

    def enable_totp(self) -> str:
        """Give the user a TOTP authenticator and return its secret."""
        secret = generate_totp_secret()
        TOTP.activate(self.user, secret)
        return secret

    # --- no MFA ---

    def test_login_without_mfa_returns_tokens(self):
        """Login without mfa returns tokens."""
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())

    def test_wrong_password_is_401(self):
        """Wrong password is 401."""
        response = self.login(password=WRONG_PASSWORD)
        self.assertEqual(response.status_code, 401)

    # --- MFA ---

    def test_mfa_user_without_code_gets_mfa_required(self):
        """Mfa user without code gets mfa required."""
        self.enable_totp()
        response = self.login()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "mfa_required")
        self.assertNotIn("access", response.json())

    def test_mfa_user_with_wrong_code_is_rejected(self):
        """Mfa user with wrong code is rejected."""
        self.enable_totp()
        response = self.login(mfa_code="000000")
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("access", response.json())

    def test_mfa_user_with_valid_totp_gets_tokens(self):
        """Mfa user with valid totp gets tokens."""
        secret = self.enable_totp()
        response = self.login(mfa_code=current_totp(secret))
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())

    def test_totp_code_cannot_be_reused(self):
        """Totp code cannot be reused."""
        secret = self.enable_totp()
        code = current_totp(secret)
        self.assertEqual(self.login(mfa_code=code).status_code, 200)
        self.assertEqual(self.login(mfa_code=code).status_code, 401)

    def test_recovery_code_works_once(self):
        """Recovery code works once."""
        self.enable_totp()
        code = RecoveryCodes.activate(self.user).get_unused_codes()[0]
        self.assertEqual(self.login(mfa_code=code).status_code, 200)
        self.assertEqual(self.login(mfa_code=code).status_code, 401)

    def test_wrong_password_with_mfa_does_not_reveal_mfa(self):
        """Wrong password with mfa does not reveal mfa."""
        self.enable_totp()
        response = self.login(password=WRONG_PASSWORD)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "Invalid credentials")

    def test_webauthn_only_user_cannot_log_in(self):
        """Webauthn only user cannot log in."""
        Authenticator.objects.create(user=self.user, type=Authenticator.Type.WEBAUTHN, data={})
        response = self.login()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "mfa_unsupported")
        self.assertNotIn("access", response.json())

    # --- rate limits ---

    def test_repeated_wrong_passwords_are_rate_limited(self):
        """Repeated wrong passwords are rate limited."""
        statuses = [self.login(password=WRONG_PASSWORD).status_code for _ in range(6)]
        self.assertEqual(statuses[:5], [401] * 5)
        self.assertEqual(statuses[5], 429)
        # Even the right password is refused while limited.
        self.assertEqual(self.login().status_code, 429)

    def test_successful_logins_are_not_rate_limited(self):
        """Successful logins are not rate limited."""
        for _ in range(8):
            self.assertEqual(self.login().status_code, 200)

    def test_repeated_wrong_mfa_codes_are_rate_limited(self):
        """Repeated wrong mfa codes are rate limited."""
        secret = self.enable_totp()
        statuses = [self.login(mfa_code="000000").status_code for _ in range(6)]
        self.assertEqual(statuses[:5], [401] * 5)
        self.assertEqual(statuses[5], 429)
        # A correct code is refused while limited, so codes cannot be brute forced.
        self.assertEqual(self.login(mfa_code=current_totp(secret)).status_code, 429)
