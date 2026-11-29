"""Who may grant, change and remove permission levels (Owner > Admin > Manager > Member).

Covers the escalation paths found in review: a Manager promoting themselves to Owner,
inviting Admins, removing Admins/Owners, deciding on existing memberships, and CSV
import granting Owner or editing users from other organizations.
"""

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.membership.models import Membership
from apps.organizations.models import Organization
from apps.organizations.permissions import (
    assignable_levels,
    can_change_permission_level,
    can_remove_member,
)

User = get_user_model()

SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def make_user(username, **extra):
    return User.objects.create_user(
        username=username, email=f"{username}@example.com", password="pw", first_name=username.title(), last_name="Rider", **extra
    )


@override_settings(STORAGES=SIMPLE_STATIC, ALLOWED_HOSTS=["testserver", "localhost"])
class PermissionLevelTestBase(TestCase):
    """A team with one member at each level."""

    def setUp(self):
        self.team = Organization.objects.create(type=Organization.TEAM, name="Golden Riders", slug="golden-riders")
        self.users = {}
        self.memberships = {}
        for level in (Membership.OWNER, Membership.ADMIN, Membership.MANAGER, Membership.MEMBER):
            user = make_user(level)
            self.users[level] = user
            self.memberships[level] = Membership.objects.create(
                user=user, organization=self.team, permission_level=level, status=Membership.ACTIVE
            )

    def level_of(self, level):
        return Membership.objects.get(pk=self.memberships[level].pk).permission_level


class RuleTests(PermissionLevelTestBase):
    """The helper functions encode the permission matrix."""

    def test_assignable_levels(self):
        m = self.memberships
        self.assertEqual(assignable_levels(m[Membership.OWNER])[-1], Membership.OWNER)
        self.assertNotIn(Membership.OWNER, assignable_levels(m[Membership.ADMIN]))
        self.assertEqual(assignable_levels(m[Membership.MANAGER]), [Membership.MEMBER])
        self.assertEqual(assignable_levels(m[Membership.MEMBER]), [])
        self.assertEqual(assignable_levels(None), [])

    def test_change_level_rules(self):
        m = self.memberships
        self.assertTrue(can_change_permission_level(m[Membership.OWNER], m[Membership.ADMIN]))
        self.assertTrue(can_change_permission_level(m[Membership.ADMIN], m[Membership.MANAGER]))
        self.assertFalse(can_change_permission_level(m[Membership.ADMIN], m[Membership.OWNER]))
        self.assertFalse(can_change_permission_level(m[Membership.MANAGER], m[Membership.MEMBER]))
        self.assertFalse(can_change_permission_level(m[Membership.OWNER], m[Membership.OWNER]))  # self

    def test_remove_rules(self):
        m = self.memberships
        self.assertTrue(can_remove_member(m[Membership.OWNER], m[Membership.ADMIN]))
        self.assertTrue(can_remove_member(m[Membership.ADMIN], m[Membership.MANAGER]))
        self.assertTrue(can_remove_member(m[Membership.MANAGER], m[Membership.MEMBER]))
        self.assertFalse(can_remove_member(m[Membership.MANAGER], m[Membership.ADMIN]))
        self.assertFalse(can_remove_member(m[Membership.ADMIN], m[Membership.OWNER]))
        self.assertFalse(can_remove_member(m[Membership.MEMBER], m[Membership.MEMBER]))


class RoleUpdateViewTests(PermissionLevelTestBase):
    """The change-permission-level page."""

    def post_level(self, actor_level, target_level, new_level):
        self.client.force_login(self.users[actor_level])
        url = reverse("membership:role_update", kwargs={"membership_id": self.memberships[target_level].pk})
        return self.client.post(url, {"permission_level": new_level})

    def test_manager_cannot_promote_self_to_owner(self):
        response = self.post_level(Membership.MANAGER, Membership.MANAGER, Membership.OWNER)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.level_of(Membership.MANAGER), Membership.MANAGER)

    def test_manager_cannot_promote_member(self):
        response = self.post_level(Membership.MANAGER, Membership.MEMBER, Membership.ADMIN)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.level_of(Membership.MEMBER), Membership.MEMBER)

    def test_admin_cannot_grant_owner(self):
        response = self.post_level(Membership.ADMIN, Membership.MEMBER, Membership.OWNER)
        self.assertEqual(response.status_code, 200)  # form re-rendered with an error
        self.assertEqual(self.level_of(Membership.MEMBER), Membership.MEMBER)

    def test_admin_cannot_demote_owner(self):
        response = self.post_level(Membership.ADMIN, Membership.OWNER, Membership.MEMBER)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.level_of(Membership.OWNER), Membership.OWNER)

    def test_admin_can_promote_member_to_manager(self):
        response = self.post_level(Membership.ADMIN, Membership.MEMBER, Membership.MANAGER)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.level_of(Membership.MEMBER), Membership.MANAGER)

    def test_owner_can_grant_owner(self):
        response = self.post_level(Membership.OWNER, Membership.ADMIN, Membership.OWNER)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.level_of(Membership.ADMIN), Membership.OWNER)


class InviteAndRemoveViewTests(PermissionLevelTestBase):
    """Invites and removals respect rank."""

    def test_manager_cannot_invite_admin(self):
        outsider = make_user("outsider")
        self.client.force_login(self.users[Membership.MANAGER])
        self.client.post(
            reverse("membership:invite", kwargs={"slug": self.team.slug}),
            {"user_identifier": outsider.username, "permission_level": Membership.ADMIN},
        )
        self.assertFalse(Membership.objects.filter(user=outsider, organization=self.team).exists())

    def test_manager_can_invite_member(self):
        outsider = make_user("outsider")
        self.client.force_login(self.users[Membership.MANAGER])
        self.client.post(
            reverse("membership:invite", kwargs={"slug": self.team.slug}),
            {"user_identifier": outsider.username, "permission_level": Membership.MEMBER},
        )
        self.assertEqual(
            Membership.objects.get(user=outsider, organization=self.team).permission_level, Membership.MEMBER
        )

    def test_manager_cannot_remove_admin(self):
        self.client.force_login(self.users[Membership.MANAGER])
        url = reverse("membership:member_remove", kwargs={"membership_id": self.memberships[Membership.ADMIN].pk})
        response = self.client.post(url)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Membership.objects.filter(pk=self.memberships[Membership.ADMIN].pk).exists())

    def test_manager_can_remove_member(self):
        self.client.force_login(self.users[Membership.MANAGER])
        url = reverse("membership:member_remove", kwargs={"membership_id": self.memberships[Membership.MEMBER].pk})
        self.client.post(url)
        self.assertFalse(Membership.objects.filter(pk=self.memberships[Membership.MEMBER].pk).exists())


class RequestDecisionViewTests(PermissionLevelTestBase):
    """Join-request decisions only apply to pending requests."""

    def test_cannot_decide_on_existing_member(self):
        self.client.force_login(self.users[Membership.MANAGER])
        url = reverse("membership:request_decision", kwargs={"membership_id": self.memberships[Membership.OWNER].pk})
        response = self.client.post(url, {"action": "reject", "permission_level": Membership.MEMBER})
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Membership.objects.filter(pk=self.memberships[Membership.OWNER].pk).exists())

    def test_manager_approves_as_member_only(self):
        applicant = make_user("applicant")
        request_membership = Membership.objects.create(
            user=applicant, organization=self.team, permission_level=Membership.MEMBER, status=Membership.PROSPECT
        )
        self.client.force_login(self.users[Membership.MANAGER])
        url = reverse("membership:request_decision", kwargs={"membership_id": request_membership.pk})
        self.client.post(url, {"action": "approve", "permission_level": Membership.MANAGER})
        request_membership.refresh_from_db()
        self.assertEqual(request_membership.status, Membership.PROSPECT)  # invalid choice, nothing saved

        self.client.post(url, {"action": "approve", "permission_level": Membership.MEMBER})
        request_membership.refresh_from_db()
        self.assertEqual(request_membership.status, Membership.ACTIVE)
        self.assertEqual(request_membership.permission_level, Membership.MEMBER)


class CSVImportTests(PermissionLevelTestBase):
    """CSV import can't escalate, can't edit other users, and isolates bad rows."""

    HEADER = "email,first_name,last_name,username,permission_level,status\n"

    def import_csv(self, actor_level, body):
        self.client.force_login(self.users[actor_level])
        upload = SimpleUploadedFile("members.csv", (self.HEADER + body).encode(), content_type="text/csv")
        return self.client.post(
            reverse("organizations:import_members_csv", kwargs={"slug": self.team.slug}), {"csv_file": upload}
        )

    def test_manager_cannot_make_self_owner(self):
        self.import_csv(Membership.MANAGER, "manager@example.com,M,R,manager,owner,active\n")
        self.assertEqual(self.level_of(Membership.MANAGER), Membership.MANAGER)

    def test_manager_cannot_add_admin(self):
        self.import_csv(Membership.MANAGER, "new@example.com,New,Person,,admin,active\n")
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_manager_cannot_deactivate_owner(self):
        self.import_csv(Membership.MANAGER, "owner@example.com,O,R,owner,member,inactive\n")
        owner = Membership.objects.get(pk=self.memberships[Membership.OWNER].pk)
        self.assertEqual((owner.permission_level, owner.status), (Membership.OWNER, Membership.ACTIVE))

    def test_existing_user_profile_is_not_edited(self):
        other_team = Organization.objects.create(type=Organization.TEAM, name="Other Team", slug="other-team")
        stranger = make_user("stranger")
        Membership.objects.create(user=stranger, organization=other_team)
        self.import_csv(Membership.MANAGER, "stranger@example.com,Hacked,Name,,member,active\n")
        stranger.refresh_from_db()
        self.assertEqual((stranger.first_name, stranger.last_name), ("Stranger", "Rider"))
        self.assertTrue(Membership.objects.filter(user=stranger, organization=self.team).exists())

    def test_bad_row_does_not_block_later_rows(self):
        # "member" username already exists, so the second row's account needs a new username.
        self.import_csv(
            Membership.ADMIN,
            "x@example.com,,,,member,active\n"  # missing names -> error
            "member2@example.com,Second,Member,member,member,active\n"
            "third@example.com,Third,Person,,manager,active\n",
        )
        second = User.objects.get(email="member2@example.com")
        self.assertNotEqual(second.username, "member")
        self.assertTrue(Membership.objects.filter(user=second, organization=self.team).exists())
        third = Membership.objects.get(user__email="third@example.com", organization=self.team)
        self.assertEqual(third.permission_level, Membership.MANAGER)
        self.assertFalse(User.objects.filter(email="x@example.com").exists())

    def test_owner_can_grant_owner_by_csv(self):
        self.import_csv(Membership.OWNER, "admin@example.com,A,R,admin,owner,active\n")
        self.assertEqual(self.level_of(Membership.ADMIN), Membership.OWNER)


class RequestDecisionPageTests(PermissionLevelTestBase):
    """The Review page for a pending join request renders and drives the decision."""

    def setUp(self):
        super().setUp()
        self.applicant = make_user("applicant", phone_verified=False)
        self.request_membership = Membership.objects.create(
            user=self.applicant, organization=self.team, permission_level=Membership.MEMBER, status=Membership.PROSPECT
        )
        self.url = reverse("membership:request_decision", kwargs={"membership_id": self.request_membership.pk})

    def test_admin_sees_review_page(self):
        self.client.force_login(self.users[Membership.ADMIN])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "membership/request_decision.html")
        self.assertContains(response, "Review Join Request")
        self.assertContains(response, "Applicant Rider")
        self.assertContains(response, "applicant@example.com")
        self.assertContains(response, 'value="approve"')
        self.assertContains(response, 'value="reject"')
        # Admins may approve as Member or Manager, so they get a choice.
        self.assertContains(response, '<select name="permission_level"')
        self.assertContains(response, f'<option value="{Membership.MANAGER}"')

    def test_manager_gets_member_only(self):
        self.client.force_login(self.users[Membership.MANAGER])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<select name="permission_level"')
        self.assertContains(response, f'type="hidden" name="permission_level" value="{Membership.MEMBER}"')

    def test_member_cannot_open_review_page(self):
        self.client.force_login(self.users[Membership.MEMBER])
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_outsider_cannot_open_review_page(self):
        self.client.force_login(make_user("outsider"))
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_shows_other_active_organizations(self):
        other = Organization.objects.create(type=Organization.TEAM, name="Mesa Movers", slug="mesa-movers")
        Membership.objects.create(user=self.applicant, organization=other, status=Membership.ACTIVE)
        self.client.force_login(self.users[Membership.ADMIN])
        self.assertContains(self.client.get(self.url), "Mesa Movers")

    def test_warns_when_verification_required(self):
        self.team.require_verified_phone = True
        self.team.save()
        self.client.force_login(self.users[Membership.ADMIN])
        self.assertContains(self.client.get(self.url), "requires a verified")

    def test_admin_approves_as_manager(self):
        self.client.force_login(self.users[Membership.ADMIN])
        response = self.client.post(self.url, {"action": "approve", "permission_level": Membership.MANAGER})
        self.assertRedirects(response, reverse("membership:request_list", kwargs={"slug": self.team.slug}))
        self.request_membership.refresh_from_db()
        self.assertEqual(self.request_membership.status, Membership.ACTIVE)
        self.assertEqual(self.request_membership.permission_level, Membership.MANAGER)

    def test_admin_rejects(self):
        self.client.force_login(self.users[Membership.ADMIN])
        response = self.client.post(self.url, {"action": "reject", "permission_level": Membership.MEMBER})
        self.assertRedirects(response, reverse("membership:request_list", kwargs={"slug": self.team.slug}))
        self.assertFalse(Membership.objects.filter(pk=self.request_membership.pk).exists())

    def test_request_list_links_to_review_page(self):
        self.client.force_login(self.users[Membership.ADMIN])
        response = self.client.get(reverse("membership:request_list", kwargs={"slug": self.team.slug}))
        self.assertContains(response, self.url)
