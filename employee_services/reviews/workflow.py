"""
Every step of a review, and the rules for each.

The pages only collect input and call these functions. Each function checks that the review is in
the right state for the step, raises WorkflowError with a plain message when something is missing
or not allowed, then changes the status, records the step in the review's history, and sends the
emails. Nothing here knows about web pages.

How a round works: HR opens it and emails everyone one shared link. Each employee signs in with
that link and gets their own review (join_cycle). From there the path of a review is:
  WITH_EMPLOYEE -> WITH_SUPERVISOR -> AWAITING_EMPLOYEE_SIGN -> AWAITING_SUPERVISOR_SIGN
  -> AWAITING_PI_INVITE -> AWAITING_PI_SIGN -> COMPLETE
with send-backs from the supervisor (to the employee) and from the employee (to the supervisor),
and HR able to resend, change a person, reopen or close. HR is emailed once, when the PI signs.
"""

import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.notifications import notify
from .access import issue_access, revoke_access, link_url
from .constants import COMPETENCIES, OBJECTIVE_ROWS, RATING_KEYS
from .models import Review, ReviewCycle, ReviewEvent, ReviewObjective, ReviewCompetency, ReviewSignature

S = Review.Status
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class WorkflowError(Exception):
    """Something is missing or not allowed. The message is shown to the person as written."""


# ── small helpers ───────────────────────────────────────────────────

def clean_email(value):
    value = (value or '').strip().lower()
    return value if EMAIL_RE.match(value) else None


def _event(review, actor, action, note='', ip=None):
    ReviewEvent.objects.create(review=review, actor=actor, action=action, note=note, ip_address=ip)


def _move(review, status):
    review.status = status
    review.status_changed_at = timezone.now()
    review.save()


def _require(review, *allowed):
    if review.status not in allowed:
        raise WorkflowError('This step is not available right now. The review has moved on, so please refresh the page.')


def _own_addresses(review):
    employee = review.employee
    return {a.strip().lower() for a in (getattr(employee, 'email', ''), employee.username) if a}


def _check_invitee(review, email, label, different_from=()):
    email = clean_email(email)
    if not email:
        raise WorkflowError(f"Please enter a valid email address for the {label}.")
    if email in _own_addresses(review):
        raise WorkflowError(f"You can't invite yourself as the {label}.")
    if email in {a.strip().lower() for a in different_from if a}:
        raise WorkflowError(f"The {label} has to be a different person from the other people on this review.")
    return email


def _typed_name(value):
    value = (value or '').strip()
    if len(value) < 2:
        raise WorkflowError('Please type your full name to sign.')
    return value


def _sign(review, role, typed_name, email, ip):
    ReviewSignature.objects.create(review=review, role=role, typed_name=typed_name, email=email or '', ip_address=ip)


# ── HR opens a round; each employee starts their own ────────────────

def create_cycle(name, kind, deadline, created_by):
    """HR opens a round. Nothing is sent: HR copies the round's link and emails it to everyone."""
    name = (name or '').strip()
    if not name:
        raise WorkflowError('Please give the round a name.')
    return ReviewCycle.objects.create(name=name, kind=kind, deadline=deadline, created_by=created_by)


def start_review(cycle, employee, how='joined'):
    """Create the review and its fixed rows (8 objectives, 8 competencies). Does not email."""
    with transaction.atomic():
        review = Review.objects.create(cycle=cycle, employee=employee, department=getattr(employee, 'department', '') or '')
        for position in range(1, OBJECTIVE_ROWS + 1):
            ReviewObjective.objects.create(review=review, position=position)
        for position, (key, label, _) in enumerate(COMPETENCIES, start=1):
            ReviewCompetency.objects.create(review=review, position=position, key=key, label=label)
        _event(review, review.employee_name, how, f'Started their review from the link for "{cycle.name}".')
    return review


def join_cycle(cycle, employee):
    """
    An employee opens the round's shared link and starts. Returns (review, created).
    Opening it again just returns the review they already have, so nobody can end up with two.
    """
    existing = Review.objects.filter(cycle=cycle, employee=employee).first()
    if existing is not None:
        return existing, False
    if not cycle.is_open:
        raise WorkflowError(f'"{cycle.name}" is closed, so new reviews can no longer be started. Please contact HR.')
    try:
        return start_review(cycle, employee), True
    except IntegrityError:
        # Two clicks at once: the other one won. Use the review it made.
        return Review.objects.get(cycle=cycle, employee=employee), False


def set_cycle_open(cycle, is_open):
    cycle.is_open = bool(is_open)
    cycle.save()


def not_started(cycle, people):
    """The people (from the list given) who have not started their review in this round, in the list's order."""
    started = {r.employee_id for r in cycle.reviews.all()}
    return [p for p in people if p.pk not in started]


# ── the employee (Part I) ───────────────────────────────────────────

def save_part1(review, details, objectives):
    """details: dict of the Employee Details fields. objectives: list of (position, objective, progress)."""
    _require(review, S.WITH_EMPLOYEE)
    review.department = details.get('department', '')
    review.job_title = details.get('job_title', '')
    review.review_date = details.get('review_date')
    review.supervisor_name = details.get('supervisor_name', '')
    review.supervisor_job_title = details.get('supervisor_job_title', '')
    review.supervisor_email = (details.get('supervisor_email') or '').strip().lower()
    by_position = {row.position: row for row in review.objectives.all()}
    for position, objective, progress in objectives:
        row = by_position.get(position)
        if row is not None:
            row.objective, row.progress = objective, progress
            row.save()
    review.save()


def address_notice(review, email):
    """
    A quiet hint shown beside an address that is about to receive a review: it is outside the employee's
    own organisation. Often fine (a PI at UPenn), but it is where a typo does the most harm.
    """
    own = (getattr(review.employee, 'email', '') or '').strip().lower()
    if '@' not in own or not email or '@' not in email:
        return ''
    if email.rsplit('@', 1)[1] != own.rsplit('@', 1)[1]:
        return f"This address ends in @{email.rsplit('@', 1)[1]}, which is not @{own.rsplit('@', 1)[1]}. That is fine if it is right, so please read it letter by letter."
    return ''


def check_ready_for_supervisor(review):
    """Everything the employee must have done before Part I can go on. Returns the supervisor's clean address."""
    _require(review, S.WITH_EMPLOYEE)
    if not review.supervisor_name.strip() or not review.supervisor_job_title.strip():
        raise WorkflowError("Please give your supervisor's name and job title.")
    if not any(row.objective.strip() for row in review.objectives.all()):
        raise WorkflowError('Please list at least one objective in Part I before sending it on.')
    return _check_invitee(review, review.supervisor_email, 'supervisor')


def submit_to_supervisor(review, actor, confirmed_email=None):
    """
    The employee sends Part I to the supervisor they named. `confirmed_email` is the address the employee
    was shown and approved; if the form has changed since, nothing is sent.
    """
    email = check_ready_for_supervisor(review)
    if confirmed_email is not None and clean_email(confirmed_email) != email:
        raise WorkflowError('The supervisor address changed after you confirmed it. Please check it again.')
    review.supervisor_email = email
    review.return_note, review.return_from = '', ''
    _move(review, S.WITH_SUPERVISOR)
    raw = issue_access(review, 'SUPERVISOR', email)
    _event(review, actor, 'sent_to_supervisor', f'Sent to {review.supervisor_name} <{email}>.')
    notify('review_invite_supervisor', recipient=None, context={'review': review, 'link': link_url(raw)})


# ── the supervisor (Part II) ────────────────────────────────────────

def save_part2(review, rating, development_needs, general_comments, competency_comments):
    """competency_comments: dict of competency key -> comment."""
    _require(review, S.WITH_SUPERVISOR)
    review.overall_rating = rating if rating in RATING_KEYS else ''
    review.development_needs = development_needs
    review.general_comments = general_comments
    review.save()
    for row in review.competencies.all():
        if row.key in competency_comments:
            row.comment = competency_comments[row.key]
            row.save()


def send_back_to_employee(review, note, actor):
    _require(review, S.WITH_SUPERVISOR)
    note = (note or '').strip()
    if not note:
        raise WorkflowError('Please say what the employee needs to change.')
    review.return_note, review.return_from = note, 'SUPERVISOR'
    _move(review, S.WITH_EMPLOYEE)
    revoke_access(review, 'SUPERVISOR')
    _event(review, actor, 'sent_back_to_employee', note)
    notify('review_returned', recipient=review.employee, context={'review': review})


def complete_content(review, actor):
    """The supervisor finishes Part II. The form is then locked and goes to the employee to sign."""
    _require(review, S.WITH_SUPERVISOR)
    if review.overall_rating not in RATING_KEYS:
        raise WorkflowError('Please choose the overall progress evaluation before finishing.')
    _move(review, S.AWAITING_EMPLOYEE_SIGN)
    _event(review, actor, 'content_complete', 'Part II completed. The form is now locked for signing.')
    notify('review_ready_to_sign', recipient=review.employee, context={'review': review})


# ── signing ─────────────────────────────────────────────────────────

def employee_request_changes(review, note, actor):
    """Before signing, the employee asks the supervisor to change something."""
    _require(review, S.AWAITING_EMPLOYEE_SIGN)
    note = (note or '').strip()
    if not note:
        raise WorkflowError('Please say what you would like changed.')
    review.return_note, review.return_from = note, 'EMPLOYEE'
    _move(review, S.WITH_SUPERVISOR)
    raw = issue_access(review, 'SUPERVISOR', review.supervisor_email)
    _event(review, actor, 'employee_requested_changes', note)
    notify('review_changes_requested', recipient=None, context={'review': review, 'link': link_url(raw)})


def employee_sign(review, typed_name, comment, ip, actor):
    _require(review, S.AWAITING_EMPLOYEE_SIGN)
    typed_name = _typed_name(typed_name)
    _sign(review, 'EMPLOYEE', typed_name, getattr(review.employee, 'email', ''), ip)
    review.employee_comment = (comment or '').strip()
    _move(review, S.AWAITING_SUPERVISOR_SIGN)
    raw = issue_access(review, 'SUPERVISOR', review.supervisor_email)
    _event(review, actor, 'employee_signed', f'Signed as "{typed_name}".', ip)
    notify('review_supervisor_turn', recipient=None, context={'review': review, 'link': link_url(raw)})


def supervisor_sign(review, typed_name, ip):
    _require(review, S.AWAITING_SUPERVISOR_SIGN)
    typed_name = _typed_name(typed_name)
    _sign(review, 'SUPERVISOR', typed_name, review.supervisor_email, ip)
    _move(review, S.AWAITING_PI_INVITE)
    _event(review, review.supervisor_email, 'supervisor_signed', f'Signed as "{typed_name}".', ip)


def check_pi_invite(review, pi_name, pi_email):
    """Validate the PI's name and address. Returns (name, clean address). Used before asking the supervisor to confirm."""
    _require(review, S.AWAITING_PI_INVITE)
    pi_name = (pi_name or '').strip()
    if not pi_name:
        raise WorkflowError("Please give the PI's name.")
    email = _check_invitee(review, pi_email, 'PI', different_from=(review.supervisor_email,))
    return pi_name, email


def invite_pi(review, pi_name, pi_email):
    """After signing, the supervisor types the PI's email and confirms it. The PI sees the form only now."""
    pi_name, email = check_pi_invite(review, pi_name, pi_email)
    review.pi_name, review.pi_email = pi_name, email
    _move(review, S.AWAITING_PI_SIGN)
    raw = issue_access(review, 'PI', email)
    _event(review, review.supervisor_email, 'pi_invited', f'Invited {pi_name} <{email}>.')
    notify('review_invite_pi', recipient=None, context={'review': review, 'link': link_url(raw)})


def pi_sign(review, typed_name, ip):
    """The last signature. The review is complete, locked for good, and goes to everyone and to HR."""
    _require(review, S.AWAITING_PI_SIGN)
    typed_name = _typed_name(typed_name)
    _sign(review, 'PI', typed_name, review.pi_email, ip)
    review.completed_at = timezone.now()
    _move(review, S.COMPLETE)
    revoke_access(review)
    _event(review, review.pi_email, 'pi_signed', f'Signed as "{typed_name}". The review is complete.', ip)
    notify('review_complete', recipient=None, context={'review': review})


def pi_decline(review, reason, ip):
    _require(review, S.AWAITING_PI_SIGN)
    reason = (reason or '').strip()
    if not reason:
        raise WorkflowError('Please say why you are not signing.')
    _move(review, S.PI_DECLINED)
    revoke_access(review, 'PI')
    _event(review, review.pi_email, 'pi_declined', reason, ip)
    notify('review_pi_declined', recipient=None, context={'review': review, 'reason': reason})


# ── HR ──────────────────────────────────────────────────────────────

_SUPERVISOR_STATES = (S.WITH_SUPERVISOR, S.AWAITING_SUPERVISOR_SIGN, S.AWAITING_PI_INVITE)


def hr_resend(review, role, actor):
    """Send the person a fresh link (and cancel their old one)."""
    if role == 'EMPLOYEE':
        _require(review, S.WITH_EMPLOYEE, S.AWAITING_EMPLOYEE_SIGN)
        notify('review_reminder', recipient=None, context={'review': review, 'holder': 'employee', 'reminder': True})
    elif role == 'SUPERVISOR':
        _require(review, *_SUPERVISOR_STATES)
        raw = issue_access(review, 'SUPERVISOR', review.supervisor_email)
        notify('review_invite_supervisor', recipient=None, context={'review': review, 'link': link_url(raw), 'resend': True})
    elif role == 'PI':
        _require(review, S.AWAITING_PI_SIGN)
        raw = issue_access(review, 'PI', review.pi_email)
        notify('review_invite_pi', recipient=None, context={'review': review, 'link': link_url(raw), 'resend': True})
    else:
        raise WorkflowError('Unknown person.')
    _event(review, actor, 'resent', f'Link resent to the {role.lower()}.')


def hr_change_person(review, role, name, email, actor):
    """Correct the supervisor's or PI's address. The old link dies; if they hold the form now, they are emailed again."""
    if role == 'SUPERVISOR':
        _require(review, *_SUPERVISOR_STATES, S.AWAITING_EMPLOYEE_SIGN, S.WITH_EMPLOYEE)
        email = _check_invitee(review, email, 'supervisor')
        review.supervisor_name = (name or review.supervisor_name).strip()
        review.supervisor_email = email
        revoke_access(review, 'SUPERVISOR')
        review.save()
        if review.status in _SUPERVISOR_STATES:
            raw = issue_access(review, 'SUPERVISOR', email)
            notify('review_invite_supervisor', recipient=None, context={'review': review, 'link': link_url(raw)})
    elif role == 'PI':
        _require(review, S.AWAITING_PI_SIGN, S.AWAITING_PI_INVITE)
        email = _check_invitee(review, email, 'PI', different_from=(review.supervisor_email,))
        review.pi_name = (name or review.pi_name).strip()
        review.pi_email = email
        revoke_access(review, 'PI')
        review.save()
        if review.status == S.AWAITING_PI_SIGN:
            raw = issue_access(review, 'PI', email)
            notify('review_invite_pi', recipient=None, context={'review': review, 'link': link_url(raw)})
    else:
        raise WorkflowError('Unknown person.')
    _event(review, actor, 'person_changed', f'The {role.lower()} is now {name or ""} <{email}>.')


def hr_reopen(review, note, actor):
    """Send a locked or signed review back to the supervisor. Every signature is discarded, because the content may change."""
    _require(review, S.AWAITING_EMPLOYEE_SIGN, S.AWAITING_SUPERVISOR_SIGN, S.AWAITING_PI_INVITE,
             S.AWAITING_PI_SIGN, S.PI_DECLINED, S.COMPLETE)
    note = (note or '').strip()
    if not note:
        raise WorkflowError('Please say why you are reopening this review.')
    review.signatures.all().delete()
    review.return_note, review.return_from = note, 'HR'
    review.completed_at = None
    revoke_access(review)
    _move(review, S.WITH_SUPERVISOR)
    raw = issue_access(review, 'SUPERVISOR', review.supervisor_email)
    _event(review, actor, 'reopened', note)
    notify('review_reopened', recipient=None, context={'review': review, 'link': link_url(raw), 'note': note})


def hr_close(review, note, actor):
    """Close a review that will not be finished. Every link stops working."""
    if review.status in (S.COMPLETE, S.CLOSED):
        raise WorkflowError('This review is already finished.')
    note = (note or '').strip()
    if not note:
        raise WorkflowError('Please say why you are closing this review.')
    revoke_access(review)
    _move(review, S.CLOSED)
    _event(review, actor, 'closed', note)
    notify('review_closed', recipient=review.employee, context={'review': review, 'note': note})
