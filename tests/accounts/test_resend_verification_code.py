"""The "Resend code" button on the email verification code page.

Emails go to Django's in-memory outbox; nothing is sent for real.
"""

import re
import secrets

from allauth.account.internal.flows.email_verification import (
    consume_email_verification_rate_limit,
)
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

CONFIRM_URL = "/accounts/confirm-email/"


def _code_from(message):
    """Pull the verification code out of an email body."""
    match = re.search(r"^\s*([A-Z0-9]{4}-[A-Z0-9]{4})\s*$", message.body, re.MULTILINE)
    assert match, message.body
    return match.group(1)


# Tests run with DEBUG=False, so swap out the manifest storage (no collectstatic here).
@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class ResendVerificationCodeTestCase(TestCase):
    """Resending a code during signup works instead of returning a 500."""

    def setUp(self):
        """Sign up, which leaves a pending email verification in the session."""
        cache.clear()  # allauth rate limits live in the cache
        password = secrets.token_urlsafe(16)
        response = self.client.post(
            reverse("account_signup"),
            {
                "email": "resend@example.com",
                "username": "resenduser",
                "first_name": "Re",
                "last_name": "Send",
                "password1": password,
                "password2": password,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.first_code = _code_from(mail.outbox[0])
        cache.clear()  # skip allauth's few-second per-address email limit

    def resend(self):
        """Press the Resend button."""
        return self.client.post(CONFIRM_URL, {"action": "resend"})

    def test_page_shows_resend_button(self):
        """The page offers the resend button right after signup."""
        response = self.client.get(CONFIRM_URL)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_resend"])
        self.assertContains(response, 'name="action" value="resend"')

    def test_resend_sends_a_new_code_that_verifies(self):
        """Resend emails a fresh code, and that code verifies the address."""
        response = self.resend()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], CONFIRM_URL)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].to, ["resend@example.com"])

        page = self.client.get(CONFIRM_URL)
        self.assertContains(page, "A new verification code has been sent")
        self.assertFalse(page.context["can_resend"])  # cooldown

        new_code = _code_from(mail.outbox[1])
        response = self.client.post(CONFIRM_URL, {"action": "verify", "code": new_code})
        self.assertEqual(response.status_code, 302)
        user = get_user_model().objects.get(username="resenduser")
        self.assertTrue(EmailAddress.objects.get(user=user, email="resend@example.com").verified)

    def test_second_resend_within_cooldown_is_refused(self):
        """A second resend inside 60 seconds sends nothing."""
        self.resend()
        response = self.resend()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 2)
        page = self.client.get(CONFIRM_URL)
        self.assertContains(page, "Please wait at least 60 seconds")

    def test_resend_right_after_an_email_shows_a_message_not_a_429(self):
        """Hitting allauth's per-address email limit shows a message, not a 429 page."""
        # Use up the per-address limit as a just-sent email would.
        request = RequestFactory().get("/")
        request.user = None
        consume_email_verification_rate_limit(request, "resend@example.com")
        response = self.resend()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        page = self.client.get(CONFIRM_URL)
        self.assertContains(page, "Please wait a few seconds")
