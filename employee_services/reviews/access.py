"""
Links for the supervisor and the PI, who do not sign in.

The secret in a link is random and goes only to the person it is emailed to. Only its hash is stored.
A link lasts 30 days by default, works for several visits, and stops working when it is replaced,
revoked, expires, the review is finished, or HR changes the address it was sent to.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone


def hash_token(raw):
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def link_days():
    return int(getattr(settings, 'REVIEW_LINK_DAYS', 30))


def link_url(raw):
    base = getattr(settings, 'SITE_BASE_URL', 'http://localhost:8000').rstrip('/')
    return base + reverse('reviews:link', args=[raw])


def join_url(cycle):
    """The one link HR sends to everyone. It carries no identity: each person signs in to use it."""
    base = getattr(settings, 'SITE_BASE_URL', 'http://localhost:8000').rstrip('/')
    return base + reverse('reviews:join', args=[cycle.code])


def revoke_access(review, role=None):
    """Kill the unrevoked links for this review (for one role, or for everyone)."""
    from .models import ReviewAccess
    links = ReviewAccess.objects.filter(review=review, revoked_at__isnull=True)
    if role:
        links = links.filter(role=role)
    links.update(revoked_at=timezone.now())


def issue_access(review, role, email):
    """Replace any earlier link for this role with a new one. Returns the secret to put in the email."""
    from .models import ReviewAccess
    revoke_access(review, role)
    raw = secrets.token_urlsafe(32)
    ReviewAccess.objects.create(
        review=review, role=role, email=(email or '').strip().lower(), token_hash=hash_token(raw),
        expires_at=timezone.now() + timedelta(days=link_days()),
    )
    return raw


def access_is_usable(access, now=None):
    """Usable only while: not revoked, not expired, the review is not finished, and the address still matches."""
    now = now or timezone.now()
    review = access.review
    if access.revoked_at is not None or access.expires_at <= now:
        return False
    if review.status in ('COMPLETE', 'CLOSED'):
        return False
    current = review.supervisor_email if access.role == 'SUPERVISOR' else review.pi_email
    return bool(current) and current.strip().lower() == access.email


def find_access(raw):
    """Look a link up by its secret. None for anything wrong: unknown, replaced, expired, finished."""
    if not raw or len(raw) > 200:
        return None
    from .models import ReviewAccess
    access = ReviewAccess.objects.select_related('review').filter(token_hash=hash_token(raw)).first()
    if access is None or not access_is_usable(access):
        return None
    return access
