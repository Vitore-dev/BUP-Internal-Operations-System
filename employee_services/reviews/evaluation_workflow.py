"""
Every step of a Performance Evaluation, and the rules for each. Same style as workflow.py: the pages
only collect input and call these functions, which check the state, raise WorkflowError with a plain
message, change the status, record the step and send the emails. Nothing here knows about web pages.

The path of an evaluation:
  WITH_SUPERVISOR -> WAITING_HR -> RELEASED          (HR releases it; only then does the employee get it)
with HR able to send it back to the supervisor (before or after release), change a person, or close it.
"""

import datetime as dt
import hashlib
import re
import secrets

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from core.notifications import notify
from .evaluation_models import (Evaluation, EvaluationAccess, EvaluationEvent, EvaluationRound,
                                EvaluationSubmission)
from .workflow import WorkflowError, clean_email

S = Evaluation.Status
RATINGS = list(range(1, 11))
GOAL_CHOICES = [(value, label) for value, label in Evaluation.PreviousGoals.choices]
GOAL_KEYS = {value for value, _ in GOAL_CHOICES}
CERTIFICATION = "I certify that this form was reviewed collaboratively and in full with the staff member evaluated above."
SIGNATURE_STATEMENT = "I understand that typing my name here is a legal representation of my signature."


# ── links ───────────────────────────────────────────────────────────

def _hash(raw):
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def link_url(raw):
    base = getattr(settings, 'SITE_BASE_URL', 'http://localhost:8000').rstrip('/')
    return base + reverse('reviews:eval_link', args=[raw])


def revoke_links(round, email=None):
    links = EvaluationAccess.objects.filter(round=round, revoked_at__isnull=True)
    if email:
        links = links.filter(email=email.strip().lower())
    links.update(revoked_at=timezone.now())


def issue_link(round, email, first_name='', last_name=''):
    """Replace the supervisor's earlier link for this round with a new one. Returns the secret for the email."""
    email = (email or '').strip().lower()
    if not first_name:
        earlier = EvaluationAccess.objects.filter(round=round, email=email).first()
        if earlier is not None:
            first_name, last_name = earlier.first_name, earlier.last_name
    revoke_links(round, email)
    raw = secrets.token_urlsafe(32)
    days = int(getattr(settings, 'REVIEW_LINK_DAYS', 30))
    EvaluationAccess.objects.create(round=round, email=email, first_name=first_name, last_name=last_name, token_hash=_hash(raw),
                                    expires_at=timezone.now() + dt.timedelta(days=days))
    return raw


def join_url(round):
    """The one link HR sends to every supervisor. It carries no identity: each supervisor says who they are."""
    base = getattr(settings, 'SITE_BASE_URL', 'http://localhost:8000').rstrip('/')
    return base + reverse('reviews:eval_join', args=[round.code])


def find_round(code):
    if not code or len(code) > 64:
        return None
    return EvaluationRound.objects.filter(code=code).first()


JOIN_COOLDOWN_SECONDS = 120


def join_round(round, first_name, last_name, email):
    """
    A supervisor opens the shared link and says who they are. Their own private link is emailed to the
    address they give, which proves the address is theirs (and means anyone else's address cannot be
    used to see their staff). Asking again within two minutes is refused, so nobody can be spammed.
    """
    if not round.is_open:
        raise WorkflowError(f'"{round.name}" is closed. Please contact HR.')
    first, last = _text(first_name), _text(last_name)
    if not first or not last:
        raise WorkflowError('Please enter your first name and your last name.')
    email = _need_email(email, 'supervisor (you)')
    recent = EvaluationAccess.objects.filter(round=round, email=email).first()
    if recent is not None and (timezone.now() - recent.created_at).total_seconds() < JOIN_COOLDOWN_SECONDS:
        raise WorkflowError('A link was emailed to this address a moment ago. Please check your inbox (and junk folder), or try again in two minutes.')
    raw = issue_link(round, email, first, last)
    mine = list(Evaluation.objects.filter(round=round, supervisor_email=email).exclude(status=S.CLOSED))
    notify('evaluation_supervisor_link', recipient=None,
           context={'round': round, 'first_name': first, 'last_name': last, 'email': email, 'evaluations': mine, 'link': link_url(raw)})


def add_staff(access, first_name, last_name, email, job_title, actor):
    """The supervisor adds one person they supervise. Returns the new evaluation."""
    round = access.round
    if not round.is_open:
        raise WorkflowError(f'"{round.name}" is closed, so no more evaluations can be started. Please contact HR.')
    first, last = _text(first_name), _text(last_name)
    if not first or not last:
        raise WorkflowError("Please enter the staff member's first name and last name.")
    email = _need_email(email, 'staff member')
    if email == access.email:
        raise WorkflowError('You cannot evaluate yourself. Please enter your staff member\'s own email address.')
    if Evaluation.objects.filter(round=round, employee_email=email).exists():
        raise WorkflowError('This person already has an evaluation in this round. If it is not listed on your page, please contact HR.')
    sup_first, sup_last = access.first_name, access.last_name
    if not sup_first:
        known = Evaluation.objects.filter(round=round, supervisor_email=access.email).first()
        if known is not None:
            sup_first, sup_last = known.supervisor_first_name, known.supervisor_last_name
    if not sup_first:
        raise WorkflowError('Your name is missing from this link. Please open the round link again and enter your name.')
    now = timezone.now()
    evaluation = Evaluation.objects.create(
        round=round, employee_first_name=first, employee_last_name=last, employee_email=email, employee_job_title=_text(job_title),
        supervisor_first_name=sup_first, supervisor_last_name=sup_last, supervisor_email=access.email, invited_at=now)
    _event(evaluation, actor, 'added_by_supervisor', f'{sup_first} {sup_last} <{access.email}> added {first} {last}.')
    return evaluation


def find_link(raw):
    """Look a link up by its secret. None for anything wrong: unknown, replaced, expired, or the round is closed."""
    if not raw or len(raw) > 200:
        return None
    access = EvaluationAccess.objects.filter(token_hash=_hash(raw)).first()
    if access is None or access.revoked_at is not None or access.expires_at <= timezone.now():
        return None
    return access


def evaluations_for(access):
    """Only this supervisor's own staff, matched on the address the link was sent to."""
    return list(Evaluation.objects.filter(round=access.round, supervisor_email=access.email).exclude(status=S.CLOSED))


# ── small helpers ───────────────────────────────────────────────────

def _event(evaluation, actor, action, note='', ip=None):
    EvaluationEvent.objects.create(evaluation=evaluation, actor=actor, action=action, note=note, ip_address=ip)


def _move(evaluation, status):
    evaluation.status = status
    evaluation.status_changed_at = timezone.now()
    evaluation.save()


def _require(evaluation, *allowed):
    if evaluation.status not in allowed:
        raise WorkflowError('This step is not available right now. The evaluation has moved on, so please refresh the page.')


def _need_email(value, label):
    email = clean_email(value)
    if not email:
        raise WorkflowError(f"Please enter a valid email address for the {label}.")
    return email


def _text(value):
    return (value or '').strip()


# ── HR opens a round and lists who is supervised by whom ────────────

def create_round(name, deadline, created_by):
    name = _text(name)
    if not name:
        raise WorkflowError('Please give the round a name.')
    return EvaluationRound.objects.create(name=name, deadline=deadline, created_by=created_by)


def set_round_open(round, is_open):
    round.is_open = bool(is_open)
    round.save()


TITLES = {'dr', 'dr.', 'prof', 'prof.', 'professor', 'mr', 'mr.', 'mrs', 'mrs.', 'ms', 'ms.', 'miss', 'mx', 'rev', 'rev.'}


def _split_name(full):
    """First and last name. A leading title stays with the first name, so "Dr John Smith" is ("Dr John", "Smith")."""
    parts = _text(full).split()
    cut = 1
    while cut < len(parts) - 1 and parts[cut - 1].lower() in TITLES:
        cut += 1
    if len(parts) < 2 or cut >= len(parts) or parts[cut - 1].lower() in TITLES:
        return None
    return ' '.join(parts[:cut]), ' '.join(parts[cut:])


def parse_assignments(text):
    """
    One person per line: employee name, employee email, supervisor name, supervisor email. The columns can be
    separated by tabs (pasted from Excel), commas or semicolons. Returns (rows, errors); a row that has a
    problem is reported by line number and left out.
    """
    rows, errors = [], []
    for number, line in enumerate((text or '').splitlines(), start=1):
        if not line.strip():
            continue
        cells = [c.strip() for c in re.split(r'\t|;|,', line)]
        cells = [c for c in cells]
        if len(cells) < 4:
            errors.append(f"Line {number}: expected four columns (employee name, employee email, supervisor name, supervisor email).")
            continue
        employee, employee_email, supervisor, supervisor_email = cells[:4]
        if employee.lower().replace(' ', '') in ('employeename', 'employee', 'name'):
            continue  # a pasted header row
        emp, sup = _split_name(employee), _split_name(supervisor)
        employee_email, supervisor_email = clean_email(employee_email), clean_email(supervisor_email)
        problem = None
        if not emp:
            problem = 'the employee needs a first and a last name'
        elif not employee_email:
            problem = "the employee's email is not valid"
        elif not sup:
            problem = 'the supervisor needs a first and a last name'
        elif not supervisor_email:
            problem = "the supervisor's email is not valid"
        elif supervisor_email == employee_email:
            problem = 'the employee and the supervisor cannot be the same person'
        if problem:
            errors.append(f"Line {number}: {problem}.")
            continue
        rows.append({'employee_first_name': emp[0], 'employee_last_name': emp[1], 'employee_email': employee_email,
                     'supervisor_first_name': sup[0], 'supervisor_last_name': sup[1], 'supervisor_email': supervisor_email})
    return rows, errors


def add_assignments(round, rows, actor):
    """Create one evaluation per row. Someone already in this round is skipped. Returns (added, skipped names)."""
    if not rows:
        raise WorkflowError('There is nobody to add. Paste at least one line.')
    have = {e.employee_email for e in Evaluation.objects.filter(round=round)}
    added, skipped = [], []
    with transaction.atomic():
        for row in rows:
            if row['employee_email'] in have:
                skipped.append(f"{row['employee_first_name']} {row['employee_last_name']}")
                continue
            have.add(row['employee_email'])
            evaluation = Evaluation.objects.create(round=round, **row)
            _event(evaluation, actor, 'added', f"Supervisor: {evaluation.supervisor_name} <{evaluation.supervisor_email}>.")
            added.append(evaluation)
    return added, skipped


def send_invites(round, actor, only_new=True):
    """
    Email each supervisor one link to their own staff. By default only supervisors who have not been
    emailed yet (so adding two more people later does not re-send everyone's mail). Returns how many were emailed.
    """
    pending = [e for e in Evaluation.objects.filter(round=round, status=S.WITH_SUPERVISOR)]
    if only_new:
        pending = [e for e in pending if e.invited_at is None]
    by_supervisor = {}
    for e in pending:
        by_supervisor.setdefault(e.supervisor_email, []).append(e)
    for email, group in by_supervisor.items():
        _invite_one(round, email, group, actor)
    return len(by_supervisor)


def _invite_one(round, email, group, actor, resend=False):
    raw = issue_link(round, email)
    everyone = [e for e in Evaluation.objects.filter(round=round, supervisor_email=email, status=S.WITH_SUPERVISOR)]
    notify('evaluation_invite_supervisor', recipient=None,
           context={'round': round, 'supervisor': group[0], 'evaluations': everyone or group, 'link': link_url(raw), 'resend': resend})
    now = timezone.now()
    for e in group:
        if e.invited_at is None:
            e.invited_at = now
            e.status_changed_at = now
            e.save()
        _event(e, actor, 'link_resent' if resend else 'invited', f'Link emailed to {email}.')
    return raw


def resend_link(round, supervisor_email, actor):
    """A fresh email with a fresh link (the old one stops working) to one supervisor."""
    email = (supervisor_email or '').strip().lower()
    group = [e for e in Evaluation.objects.filter(round=round, supervisor_email=email, status=S.WITH_SUPERVISOR)]
    if not group:
        raise WorkflowError('That supervisor has nothing outstanding in this round.')
    _invite_one(round, email, group, actor, resend=True)


def new_link_to_copy(round, supervisor_email, actor):
    """For HR to paste into their own email: a fresh link, shown once. The old link stops working."""
    email = (supervisor_email or '').strip().lower()
    group = [e for e in Evaluation.objects.filter(round=round, supervisor_email=email, status=S.WITH_SUPERVISOR)]
    if not group:
        raise WorkflowError('That supervisor has nothing outstanding in this round.')
    raw = issue_link(round, email)
    now = timezone.now()
    for e in group:
        if e.invited_at is None:
            e.invited_at = now
            e.status_changed_at = now
            e.save()
        _event(e, actor, 'link_copied', f'HR copied a new link for {email}.')
    return link_url(raw), group


# ── the supervisor ──────────────────────────────────────────────────

FORM_FIELDS = ('employee_job_title', 'supervisor_job_title', 'supervisor_department', 'comments', 'upcoming_goals',
               'excelled', 'can_improve')


def parse_form(post):
    """Read the supervisor's page into a dict. Nothing is checked or saved here."""
    data = {name: _text(post.get(name)) for name in FORM_FIELDS}
    data['employee_email'] = _text(post.get('employee_email')).lower()
    data['previous_goals'] = _text(post.get('previous_goals'))
    data['overall_rating'] = _text(post.get('overall_rating'))
    data['evaluation_date'] = _text(post.get('evaluation_date'))
    data['signed_name'] = _text(post.get('signed_name'))
    data['confirm_email'] = bool(post.get('confirm_email'))
    data['certify'] = bool(post.get('certify'))
    return data


def _apply(evaluation, data):
    """Copy the fields onto the evaluation without checking that the form is complete (used for drafts)."""
    for name in FORM_FIELDS:
        setattr(evaluation, name, _text(data.get(name)))
    email = clean_email(data.get('employee_email'))
    if email:
        evaluation.employee_email = email
    evaluation.previous_goals = data.get('previous_goals') if data.get('previous_goals') in GOAL_KEYS else ''
    rating = _text(data.get('overall_rating'))
    evaluation.overall_rating = int(rating) if rating.isdigit() and int(rating) in RATINGS else None
    raw_date = _text(data.get('evaluation_date'))
    try:
        evaluation.evaluation_date = dt.date.fromisoformat(raw_date) if raw_date else None
    except ValueError:
        evaluation.evaluation_date = None


def save_draft(evaluation, data, actor):
    _require(evaluation, S.WITH_SUPERVISOR)
    _apply(evaluation, data)
    evaluation.save()


def check_complete(data):
    """Raise WorkflowError, in plain words, for the first thing missing or wrong."""
    raw_date = _text(data.get('evaluation_date'))
    if not raw_date:
        raise WorkflowError('Please enter the date of the evaluation.')
    try:
        dt.date.fromisoformat(raw_date)
    except ValueError:
        raise WorkflowError('The date of the evaluation is not a valid date.')
    rating = _text(data.get('overall_rating'))
    if not (rating.isdigit() and int(rating) in RATINGS):
        raise WorkflowError('Please choose an overall rating from 1 to 10.')
    if data.get('previous_goals') not in GOAL_KEYS:
        raise WorkflowError('Please say whether the goals for the previous review period were met.')
    if not _text(data.get('comments')):
        if data.get('previous_goals') == 'NOT_MET':
            raise WorkflowError('Because the goals were not met, please explain in the comments.')
        raise WorkflowError('Please write your comments.')
    if not _text(data.get('upcoming_goals')):
        raise WorkflowError('Please write the goals for the upcoming review period.')
    if not _text(data.get('employee_job_title')):
        raise WorkflowError("Please enter the employee's job title.")
    if not _text(data.get('supervisor_job_title')):
        raise WorkflowError('Please enter your job title.')
    if not _text(data.get('supervisor_department')):
        raise WorkflowError('Please enter your department.')
    _need_email(data.get('employee_email'), 'employee')
    if not data.get('confirm_email'):
        raise WorkflowError("Please tick the box to confirm that the employee's email address is correct.")
    if not data.get('certify'):
        raise WorkflowError('Please tick the certification that the form was reviewed with the staff member.')
    if len(_text(data.get('signed_name'))) < 2:
        raise WorkflowError('Please type your full name to sign.')


def snapshot(evaluation):
    """The form as the employee would see it, as plain data."""
    return {
        'employee': evaluation.employee_name, 'employee_email': evaluation.employee_email,
        'employee_job_title': evaluation.employee_job_title, 'supervisor': evaluation.supervisor_name,
        'supervisor_job_title': evaluation.supervisor_job_title, 'supervisor_department': evaluation.supervisor_department,
        'evaluation_date': evaluation.evaluation_date.isoformat() if evaluation.evaluation_date else '',
        'overall_rating': evaluation.overall_rating, 'previous_goals': evaluation.previous_goals,
        'comments': evaluation.comments, 'upcoming_goals': evaluation.upcoming_goals,
        'excelled': evaluation.excelled, 'can_improve': evaluation.can_improve,
    }


def submit(evaluation, data, ip, actor):
    """The supervisor finishes and signs. The form locks and HR is told (without the content)."""
    _require(evaluation, S.WITH_SUPERVISOR)
    check_complete(data)
    _apply(evaluation, data)
    now = timezone.now()
    name = _text(data['signed_name'])
    evaluation.signed_name, evaluation.signed_at, evaluation.signed_ip = name, now, ip
    evaluation.return_note, evaluation.return_from = '', ''
    number = EvaluationSubmission.objects.filter(evaluation=evaluation).count() + 1
    EvaluationSubmission.objects.create(evaluation=evaluation, number=number, content=snapshot(evaluation),
                                        signed_name=name, signed_ip=ip, submitted_at=now)
    _move(evaluation, S.WAITING_HR)
    _event(evaluation, actor, 'submitted', f'Version {number} submitted and signed as "{name}".', ip)
    notify('evaluation_submitted', recipient=None, context={'evaluation': evaluation, 'version': number})


# ── HR ──────────────────────────────────────────────────────────────

def hr_release(evaluation, actor):
    """HR confirms: the employee is emailed the PDF, the supervisor and HR get a copy, and the form is locked."""
    _require(evaluation, S.WAITING_HR)
    if not clean_email(evaluation.employee_email):
        raise WorkflowError("The employee's email address is not valid. Please correct it first.")
    corrected = evaluation.release_count > 0
    evaluation.release_count += 1
    evaluation.released_at = timezone.now()
    _move(evaluation, S.RELEASED)
    _event(evaluation, actor, 'released', f'Version {evaluation.release_count} released to {evaluation.employee_email}.'
           + (' This replaces the earlier copy.' if corrected else ''))
    notify('evaluation_released', recipient=None, context={'evaluation': evaluation, 'corrected': corrected})


def hr_send_back(evaluation, note, actor):
    """Back to the supervisor, before or after release. The supervisor is emailed their link again."""
    _require(evaluation, S.WAITING_HR, S.RELEASED)
    note = _text(note)
    if not note:
        raise WorkflowError('Please say what the supervisor needs to change.')
    was_released = evaluation.status == S.RELEASED
    evaluation.return_note, evaluation.return_from = note, 'HR'
    _move(evaluation, S.WITH_SUPERVISOR)
    _event(evaluation, actor, 'reopened' if was_released else 'sent_back', note)
    raw = issue_link(evaluation.round, evaluation.supervisor_email)
    notify('evaluation_sent_back', recipient=None,
           context={'evaluation': evaluation, 'link': link_url(raw), 'note': note, 'was_released': was_released})


def hr_change_supervisor(evaluation, first_name, last_name, email, actor):
    """Correct the supervisor. The old link no longer shows this person; if they hold it now, the new one is emailed."""
    _require(evaluation, S.WITH_SUPERVISOR, S.WAITING_HR)
    email = _need_email(email, 'supervisor')
    if email == evaluation.employee_email:
        raise WorkflowError('The supervisor cannot be the employee.')
    evaluation.supervisor_first_name = _text(first_name) or evaluation.supervisor_first_name
    evaluation.supervisor_last_name = _text(last_name) or evaluation.supervisor_last_name
    evaluation.supervisor_email = email
    evaluation.save()
    _event(evaluation, actor, 'supervisor_changed', f'The supervisor is now {evaluation.supervisor_name} <{email}>.')
    if evaluation.status == S.WITH_SUPERVISOR and evaluation.invited_at is not None:
        group = [e for e in Evaluation.objects.filter(round=evaluation.round, supervisor_email=email, status=S.WITH_SUPERVISOR)]
        _invite_one(evaluation.round, email, group, actor)


def hr_change_employee(evaluation, first_name, last_name, email, actor):
    """Correct the employee's name or address. Allowed until released."""
    _require(evaluation, S.WITH_SUPERVISOR, S.WAITING_HR)
    email = _need_email(email, 'employee')
    if email == evaluation.supervisor_email:
        raise WorkflowError('The employee cannot be their own supervisor.')
    evaluation.employee_first_name = _text(first_name) or evaluation.employee_first_name
    evaluation.employee_last_name = _text(last_name) or evaluation.employee_last_name
    evaluation.employee_email = email
    evaluation.save()
    _event(evaluation, actor, 'employee_changed', f'The employee is now {evaluation.employee_name} <{email}>.')


def hr_close(evaluation, note, actor):
    if evaluation.status == S.CLOSED:
        raise WorkflowError('This evaluation is already closed.')
    note = _text(note)
    if not note:
        raise WorkflowError('Please say why you are closing this evaluation.')
    _move(evaluation, S.CLOSED)
    _event(evaluation, actor, 'closed', note)


# ── reminders ───────────────────────────────────────────────────────

def _quiet_for(evaluation, limit):
    if evaluation.status_changed_at > limit:
        return False
    return evaluation.last_reminded_at is None or evaluation.last_reminded_at <= limit


def send_reminders(days=5, now=None):
    """
    Remind supervisors who have outstanding evaluations (one email each, listing them) and HR about
    forms that have been waiting for release. Returns the number of emails sent.
    """
    now = now or timezone.now()
    limit = now - dt.timedelta(days=days)
    sent = 0
    open_rounds = {r.pk: r for r in EvaluationRound.objects.filter(is_open=True)}

    with_supervisor = [e for e in Evaluation.objects.filter(status=S.WITH_SUPERVISOR)
                       if e.round_id in open_rounds and e.invited_at is not None and _quiet_for(e, limit)]
    groups = {}
    for e in with_supervisor:
        groups.setdefault((e.round_id, e.supervisor_email), []).append(e)
    for (round_id, email), group in groups.items():
        round = open_rounds[round_id]
        raw = issue_link(round, email)
        notify('evaluation_reminder_supervisor', recipient=None,
               context={'round': round, 'supervisor': group[0], 'evaluations': group, 'link': link_url(raw), 'reminder': True})
        for e in group:
            e.last_reminded_at = now
            e.save()
            _event(e, 'system', 'reminder', 'Reminder sent to the supervisor.')
        sent += 1

    waiting = [e for e in Evaluation.objects.filter(status=S.WAITING_HR)
               if e.round_id in open_rounds and _quiet_for(e, limit)]
    if waiting:
        notify('evaluation_reminder_hr', recipient=None, context={'evaluations': waiting, 'reminder': True})
        for e in waiting:
            e.last_reminded_at = now
            e.save()
            _event(e, 'system', 'reminder', 'Reminder sent to HR to release this evaluation.')
        sent += 1
    return sent
