"""Views for user account management."""

from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.generic import FormView, TemplateView

import logfire
from allauth.account.internal.flows.email_verification import (
    consume_email_verification_rate_limit,
)
from allauth.account.views import ConfirmEmailVerificationCodeView
from allauth.core.exceptions import RateLimited

from apps.membership.models import Membership
from apps.messaging.models import ChatRoom
from apps.events.models import Event, EventAttendee
from apps.organizations.models import Organization

from allauth.account.models import EmailAddress

from .forms import UserProfileForm


@login_required
def profile(request):
    """Display and edit user profile.

    Shows user information with edit form and list of organization memberships.
    Only accessible by the authenticated user for their own profile.
    """
    if request.method == 'POST':
        form = UserProfileForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Profile updated successfully!')
            return redirect('accounts:profile')
    else:
        form = UserProfileForm(instance=request.user)

    # Get user's memberships with related organization data
    memberships = Membership.objects.filter(
        user=request.user
    ).select_related(
        'organization',
        'organization__parent'
    ).order_by('-modified_date')

    email_verified = EmailAddress.objects.filter(
        user=request.user, email=request.user.email, verified=True
    ).exists()

    context = {
        'form': form,
        'memberships': memberships,
        'email_verified': email_verified,
    }

    return render(request, 'accounts/profile.html', context)


class CustomConfirmEmailVerificationCodeView(ConfirmEmailVerificationCodeView):
    """Email verification code page with a "Resend code" button.

    Resending reuses allauth's pending verification process (``self._process``,
    set up in ``dispatch``), so the new code goes to the same signup or email
    change. On top of allauth's per-process resend cap
    (``ACCOUNT_EMAIL_VERIFICATION_SUPPORTS_RESEND``) we enforce a 60-second
    cooldown between resends.
    """

    RESEND_COOLDOWN = timedelta(seconds=60)
    RESEND_SESSION_KEY = 'last_verification_resend'

    def _resend_cooldown_active(self):
        last_resend = self.request.session.get(self.RESEND_SESSION_KEY)
        if not last_resend:
            return False
        try:
            last_resend_time = datetime.fromisoformat(last_resend)
        except (TypeError, ValueError):
            return False
        return timezone.now() - last_resend_time <= self.RESEND_COOLDOWN

    def get_context_data(self, **kwargs):
        """Hide the resend button while the cooldown runs or the cap is reached."""
        context = super().get_context_data(**kwargs)
        cooldown_active = self._resend_cooldown_active()
        context['resend_cooldown_active'] = cooldown_active
        context['can_resend'] = context.get('can_resend', False) and not cooldown_active
        return context

    def post(self, request, *args, **kwargs):
        """Handle both code confirmation and resend requests."""
        if request.POST.get('action') == 'resend':
            return self.handle_resend(request)
        return super().post(request, *args, **kwargs)

    def handle_resend(self, request):
        """Send a new code for the pending verification, then redirect back."""
        redirect_to = self.passthrough_next_url(request.path)

        if self._resend_cooldown_active():
            messages.warning(
                request,
                'Please wait at least 60 seconds before requesting another code.'
            )
            return redirect(redirect_to)

        if not self._process.can_resend:
            messages.error(
                request,
                'You have reached the maximum number of resends. Please try signing up again.'
            )
            return redirect(redirect_to)

        # allauth allows one verification email per address every few seconds and
        # answers with a bare 429 page when exceeded; show a message instead.
        if not consume_email_verification_rate_limit(request, self._process.email, dry_run=True):
            messages.warning(request, 'Please wait a few seconds before requesting another code.')
            return redirect(redirect_to)

        try:
            self._process.resend()
        except RateLimited:
            messages.error(request, 'Too many attempts. Please try again later.')
            return redirect(redirect_to)

        request.session[self.RESEND_SESSION_KEY] = timezone.now().isoformat()
        email = self._process.email
        logfire.info('Email verification code resent', user_id=getattr(self._process.user, 'pk', None))
        messages.success(request, f'A new verification code has been sent to {email}.')
        return redirect(redirect_to)


class AccountHomeView(LoginRequiredMixin, TemplateView):
    """Home page for logged-in users showing organizations, chat rooms, and events."""
    template_name = 'accounts/home.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user

        # Get user's organizations (leagues and teams only)
        user_memberships = Membership.objects.filter(
            user=user,
            status=Membership.ACTIVE
        ).filter(
            Q(organization__type=Organization.LEAGUE) |
            Q(organization__type=Organization.TEAM)
        ).select_related(
            'organization',
            'organization__parent'
        ).prefetch_related(
            'organization__sponsors'
        ).order_by('-join_date')

        context['user_memberships'] = user_memberships

        # Get user's accessible chat rooms with unread counts
        chat_rooms = ChatRoom.get_user_chat_rooms(user).select_related('organization')

        # Annotate each room with unread count
        chat_rooms_with_counts = []
        for room in chat_rooms[:10]:  # Limit to 10 most recent
            room.unread_count = room.get_unread_count(user)
            chat_rooms_with_counts.append(room)

        context['chat_rooms'] = chat_rooms_with_counts

        # Get upcoming events from user's organizations
        user_org_ids = Membership.objects.filter(
            user=user,
            status=Membership.ACTIVE
        ).values_list('organization_id', flat=True)

        # Get events starting from midnight today (shows all events for today)
        today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)

        upcoming_events = Event.objects.filter(
            organization_id__in=user_org_ids,
            status=Event.PUBLISHED,
            start_datetime__gte=today_start
        ).select_related('organization').order_by('start_datetime')[:10]

        # Annotate events with user's RSVP status
        events_with_rsvp = []
        for event in upcoming_events:
            try:
                attendee = EventAttendee.objects.get(event=event, user=user)
                event.user_rsvp_status = attendee.status
                event.user_attendee = attendee
            except EventAttendee.DoesNotExist:
                event.user_rsvp_status = EventAttendee.NO_RESPONSE
                event.user_attendee = None
            events_with_rsvp.append(event)

        context['upcoming_events'] = events_with_rsvp

        return context
