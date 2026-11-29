"""Permission checks and mixins for organization management."""

from functools import wraps
from django.contrib.auth.mixins import UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from apps.membership.models import Membership
from .models import Organization


def get_user_membership(user, organization):
    """Get a user's membership for an organization.

    Args:
        user: The User instance
        organization: The Organization instance

    Returns:
        Membership instance or None if not a member
    """
    if not user.is_authenticated:
        return None

    try:
        return Membership.objects.get(
            user=user,
            organization=organization,
            status=Membership.ACTIVE
        )
    except Membership.DoesNotExist:
        return None


def is_org_owner(user, organization):
    """Check if user is an organization owner.

    Args:
        user: The User instance
        organization: The Organization instance

    Returns:
        bool: True if user has owner permission level
    """
    membership = get_user_membership(user, organization)
    return membership is not None and membership.permission_level == Membership.OWNER


def is_org_admin(user, organization):
    """Check if user is an organization admin (owner or admin).

    Args:
        user: The User instance
        organization: The Organization instance

    Returns:
        bool: True if user has owner or admin permission level
    """
    membership = get_user_membership(user, organization)
    return membership is not None and membership.permission_level in [
        Membership.OWNER,
        Membership.ADMIN
    ]


def can_manage_members(user, organization):
    """Check if user can manage organization members.

    Args:
        user: The User instance
        organization: The Organization instance

    Returns:
        bool: True if user can manage members (Owner, Admin, or Manager permission level)
    """
    membership = get_user_membership(user, organization)
    return membership is not None and membership.permission_level in [
        Membership.OWNER,
        Membership.ADMIN,
        Membership.MANAGER
    ]


def can_edit_organization(user, organization):
    """Check if user can edit organization details.

    Args:
        user: The User instance
        organization: The Organization instance

    Returns:
        bool: True if user can edit (Owner or Admin)
    """
    return is_org_admin(user, organization)


def is_org_member(user, organization):
    """Check if user is a member of the organization.

    Args:
        user: The User instance
        organization: The Organization instance

    Returns:
        bool: True if user is an active member
    """
    return get_user_membership(user, organization) is not None


def can_create_sub_organization(user, parent_team):
    """Check if user can create sub-organizations (squad, club, practice group).

    Sub-organizations can only be created by team owners, admins, or managers.

    Args:
        user: The User instance
        parent_team: The parent Team organization

    Returns:
        bool: True if user can create sub-organizations
    """
    if parent_team.type != Organization.TEAM:
        return False

    return can_manage_members(user, parent_team)



# Permission-level assignment rules
#
# Only Owners and Admins assign permission levels (see the permission matrix in CLAUDE.md).
# Nobody can grant a level above their own, only Owners grant or change Owner, and nobody
# changes their own level (an Owner who wants to step down asks another Owner).

LEVEL_RANK = {
    Membership.MEMBER: 0,
    Membership.MANAGER: 1,
    Membership.ADMIN: 2,
    Membership.OWNER: 3,
}


def assignable_levels(actor_membership):
    """Return the permission levels the actor may grant, lowest first.

    Owners may grant any level, Admins up to Admin, Managers only Member (when inviting,
    approving a join request or importing), and everyone else nothing.

    Args:
        actor_membership: The acting user's active Membership, or None

    Returns:
        list[str]: Permission level values the actor may assign
    """
    if actor_membership is None:
        return []
    level = actor_membership.permission_level
    if level == Membership.OWNER:
        return [Membership.MEMBER, Membership.MANAGER, Membership.ADMIN, Membership.OWNER]
    if level == Membership.ADMIN:
        return [Membership.MEMBER, Membership.MANAGER, Membership.ADMIN]
    if level == Membership.MANAGER:
        return [Membership.MEMBER]
    return []


def can_change_permission_level(actor_membership, target_membership):
    """Check whether the actor may change the target member's permission level.

    Args:
        actor_membership: The acting user's active Membership, or None
        target_membership: The Membership being changed

    Returns:
        bool: True for Owners and Admins acting on someone else, except Admins acting on an Owner
    """
    if actor_membership is None or actor_membership.organization_id != target_membership.organization_id:
        return False
    if actor_membership.pk == target_membership.pk:
        return False
    if actor_membership.permission_level not in (Membership.OWNER, Membership.ADMIN):
        return False
    if target_membership.permission_level == Membership.OWNER:
        return actor_membership.permission_level == Membership.OWNER
    return True


def can_remove_member(actor_membership, target_membership):
    """Check whether the actor may remove the target member from the organization.

    Owners may remove anyone; everyone else only members ranked below them, so Admins
    remove Managers and Members, and Managers remove Members. Leaving is a separate view.

    Args:
        actor_membership: The acting user's active Membership, or None
        target_membership: The Membership being removed

    Returns:
        bool: True if the removal is allowed
    """
    if actor_membership is None or actor_membership.organization_id != target_membership.organization_id:
        return False
    if actor_membership.pk == target_membership.pk:
        return False
    if actor_membership.permission_level == Membership.OWNER:
        return True
    if actor_membership.permission_level not in (Membership.ADMIN, Membership.MANAGER):
        return False
    return LEVEL_RANK[target_membership.permission_level] < LEVEL_RANK[actor_membership.permission_level]


# View Mixins

class OrgOwnerRequiredMixin(UserPassesTestMixin):
    """Mixin that requires user to be organization owner."""

    def test_func(self):
        """Test if user is organization owner."""
        organization = self.get_organization()
        return is_org_owner(self.request.user, organization)

    def get_organization(self):
        """Get the organization from URL kwargs or object."""
        if hasattr(self, 'object') and self.object:
            if isinstance(self.object, Organization):
                return self.object
            # If object is a Membership
            if hasattr(self.object, 'organization'):
                return self.object.organization

        # Try to get from URL kwargs
        org_slug = self.kwargs.get('slug') or self.kwargs.get('org_slug')
        if org_slug:
            return get_object_or_404(Organization, slug=org_slug)

        org_id = self.kwargs.get('org_id')
        if org_id:
            return get_object_or_404(Organization, pk=org_id)

        raise ValueError("Cannot determine organization from view")


class OrgAdminRequiredMixin(UserPassesTestMixin):
    """Mixin that requires user to be organization admin (owner or admin)."""

    def test_func(self):
        """Test if user is organization admin."""
        organization = self.get_organization()
        return is_org_admin(self.request.user, organization)

    def get_organization(self):
        """Get the organization from URL kwargs or object."""
        if hasattr(self, 'object') and self.object:
            if isinstance(self.object, Organization):
                return self.object
            if hasattr(self.object, 'organization'):
                return self.object.organization

        org_slug = self.kwargs.get('slug') or self.kwargs.get('org_slug')
        if org_slug:
            return get_object_or_404(Organization, slug=org_slug)

        org_id = self.kwargs.get('org_id')
        if org_id:
            return get_object_or_404(Organization, pk=org_id)

        raise ValueError("Cannot determine organization from view")


class OrgMemberManagerRequiredMixin(UserPassesTestMixin):
    """Mixin that requires user to be able to manage members."""

    def test_func(self):
        """Test if user can manage members."""
        organization = self.get_organization()
        return can_manage_members(self.request.user, organization)

    def get_organization(self):
        """Get the organization from URL kwargs or object."""
        if hasattr(self, 'object') and self.object:
            if isinstance(self.object, Organization):
                return self.object
            if hasattr(self.object, 'organization'):
                return self.object.organization

        org_slug = self.kwargs.get('slug') or self.kwargs.get('org_slug')
        if org_slug:
            return get_object_or_404(Organization, slug=org_slug)

        org_id = self.kwargs.get('org_id')
        if org_id:
            return get_object_or_404(Organization, pk=org_id)

        raise ValueError("Cannot determine organization from view")


class OrgMemberRequiredMixin(UserPassesTestMixin):
    """Mixin that requires user to be an organization member."""

    def test_func(self):
        """Test if user is organization member."""
        organization = self.get_organization()
        return is_org_member(self.request.user, organization)

    def get_organization(self):
        """Get the organization from URL kwargs or object."""
        if hasattr(self, 'object') and self.object:
            if isinstance(self.object, Organization):
                return self.object
            if hasattr(self.object, 'organization'):
                return self.object.organization

        org_slug = self.kwargs.get('slug') or self.kwargs.get('org_slug')
        if org_slug:
            return get_object_or_404(Organization, slug=org_slug)

        org_id = self.kwargs.get('org_id')
        if org_id:
            return get_object_or_404(Organization, pk=org_id)

        raise ValueError("Cannot determine organization from view")


# Function-based view decorators

def org_owner_required(view_func):
    """Decorator that requires user to be organization owner."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        org_slug = kwargs.get('slug') or kwargs.get('org_slug')
        org_id = kwargs.get('org_id')

        if org_slug:
            organization = get_object_or_404(Organization, slug=org_slug)
        elif org_id:
            organization = get_object_or_404(Organization, pk=org_id)
        else:
            raise ValueError("Cannot determine organization")

        if not is_org_owner(request.user, organization):
            raise PermissionDenied("You must be an organization owner to perform this action.")

        return view_func(request, *args, **kwargs)
    return wrapper


def org_admin_required(view_func):
    """Decorator that requires user to be organization admin."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        org_slug = kwargs.get('slug') or kwargs.get('org_slug')
        org_id = kwargs.get('org_id')

        if org_slug:
            organization = get_object_or_404(Organization, slug=org_slug)
        elif org_id:
            organization = get_object_or_404(Organization, pk=org_id)
        else:
            raise ValueError("Cannot determine organization")

        if not is_org_admin(request.user, organization):
            raise PermissionDenied("You must be an organization admin to perform this action.")

        return view_func(request, *args, **kwargs)
    return wrapper


def org_member_manager_required(view_func):
    """Decorator that requires user to be able to manage members."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        org_slug = kwargs.get('slug') or kwargs.get('org_slug')
        org_id = kwargs.get('org_id')

        if org_slug:
            organization = get_object_or_404(Organization, slug=org_slug)
        elif org_id:
            organization = get_object_or_404(Organization, pk=org_id)
        else:
            raise ValueError("Cannot determine organization")

        if not can_manage_members(request.user, organization):
            raise PermissionDenied("You must be able to manage members to perform this action.")

        return view_func(request, *args, **kwargs)
    return wrapper
