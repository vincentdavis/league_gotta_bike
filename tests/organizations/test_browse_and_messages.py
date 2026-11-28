"""Tests for Browse search (signed-in users) and site-wide flash messages."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.events.models import Event
from apps.organizations.models import Organization

User = get_user_model()

SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=SIMPLE_STATIC)
class BrowseSearchTests(TestCase):
    """Searching from /browse/ must work for signed-in users."""

    def setUp(self):
        """Create a user and the organizations under test."""
        self.user = User.objects.create_user(username="rider", email="rider@example.com", first_name="R", last_name="D")
        Organization.objects.create(type=Organization.LEAGUE, name="Alpine Cycling League", slug="alpine")
        Organization.objects.create(type=Organization.LEAGUE, name="Desert Racing League", slug="desert")

    def test_signed_in_search_stays_on_browse_and_filters(self):
        """Signed-in search on /browse/ returns filtered results."""
        self.client.force_login(self.user)
        url = reverse("organizations:browse_organizations")
        response = self.client.get(url, {"q": "Alpine"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alpine Cycling League")
        self.assertNotContains(response, "Desert Racing League")

    def test_search_form_and_clear_link_target_browse(self):
        """The form and Clear link submit to /browse/, not the redirecting root."""
        self.client.force_login(self.user)
        url = reverse("organizations:browse_organizations")
        response = self.client.get(url, {"q": "Alpine"})
        self.assertContains(response, f'action="{url}"')
        self.assertContains(response, f'href="{url}" class="btn btn-ghost"')

    def test_root_still_redirects_signed_in_users_home(self):
        """The root URL keeps sending signed-in users to their home page."""
        self.client.force_login(self.user)
        response = self.client.get(reverse("organizations:league_list"))
        self.assertRedirects(response, reverse("accounts:home"), fetch_redirect_response=False)


@override_settings(STORAGES=SIMPLE_STATIC)
class SiteMessagesTests(TestCase):
    """base.html renders Django messages once, on every page."""

    def setUp(self):
        """Create a user and the organizations under test."""
        self.user = User.objects.create_user(username="rider", email="rider@example.com", first_name="R", last_name="D")
        self.team = Organization.objects.create(type=Organization.TEAM, name="Golden HS", slug="golden-hs")
        start = timezone.now() + timedelta(days=3)
        self.event = Event.objects.create(
            organization=self.team,
            title="Hill repeats",
            event_type=Event.PRACTICE,
            start_datetime=start,
            end_datetime=start + timedelta(hours=2),
            view_permissions=Event.MEMBERS,
            created_by=self.user,
        )

    def test_message_shows_on_page_that_never_rendered_messages(self):
        """A non-member opening a members-only event sees why they were bounced."""
        self.client.force_login(self.user)
        response = self.client.get(reverse("events:event_detail", args=[self.event.pk]), follow=True)
        self.assertContains(response, "You must be a member of this organization to view this event.", count=1)
        self.assertContains(response, 'role="alert"')

    def test_message_rendered_once_on_allauth_page(self):
        """Pages that used to render messages themselves don't show them twice."""
        self.client.force_login(self.user)
        response = self.client.post(reverse("account_logout"), follow=True)
        self.assertContains(response, "You have signed out.", count=1)
        self.assertContains(response, 'role="status"')

    def test_messages_are_consumed(self):
        """A message shows once and is gone on the next page."""
        self.client.force_login(self.user)
        self.client.get(reverse("events:event_detail", args=[self.event.pk]), follow=True)
        response = self.client.get(reverse("organizations:browse_organizations"))
        self.assertNotContains(response, "You must be a member")
