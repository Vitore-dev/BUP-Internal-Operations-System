"""Gentle reminders for whoever is holding a review. Run daily by a scheduled task (see send_review_reminders)."""

import datetime as dt

from django.utils import timezone

from .access import issue_access, link_url
from .models import Review


def due_for_reminder(review, now, days):
    """True when someone is holding the review and it has sat for `days` days without a reminder in that time."""
    if review.holder() is None:
        return False
    limit = now - dt.timedelta(days=days)
    if review.status_changed_at > limit:
        return False
    return review.last_reminded_at is None or review.last_reminded_at <= limit


def send_reminders(days=5, now=None):
    """Remind everyone who is holding a stalled review. Returns how many were reminded."""
    from core.notifications import notify
    from .workflow import _event
    now = now or timezone.now()
    sent = 0
    for review in Review.objects.exclude(status__in=['COMPLETE', 'CLOSED', 'PI_DECLINED']).select_related('employee', 'cycle'):
        if not due_for_reminder(review, now, days):
            continue
        who = review.holder()
        context = {'review': review, 'holder': who, 'reminder': True}
        if who == 'supervisor':
            context['link'] = link_url(issue_access(review, 'SUPERVISOR', review.supervisor_email))
        elif who == 'pi':
            context['link'] = link_url(issue_access(review, 'PI', review.pi_email))
        notify('review_reminder', recipient=None, context=context)
        review.last_reminded_at = now
        review.save()
        _event(review, 'system', 'reminder', f'Reminder sent to the {who}.')
        sent += 1
    return sent
