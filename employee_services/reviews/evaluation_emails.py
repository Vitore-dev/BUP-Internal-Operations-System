"""
Who is emailed what for a Performance Evaluation. Builders only: sending, logging and the test-mode
safety rules (EMAIL_REDIRECT_TO) live in core/mailer.py. An email names the people and the round and says
what is needed. The only email that carries the evaluation itself is the released PDF to the employee,
marked confidential, with copies to the supervisor and HR.
"""

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse

logger = logging.getLogger('employee_services.reviews.evaluation_emails')


def _base():
    return getattr(settings, 'SITE_BASE_URL', 'http://localhost:8000').rstrip('/')


def _hr_url(evaluation):
    return _base() + reverse('reviews:eval_hr_detail', args=[evaluation.pk])


def _hr_board_url(round):
    return _base() + reverse('reviews:eval_hr_round', args=[round.pk])


def _days():
    return int(getattr(settings, 'REVIEW_LINK_DAYS', 30))


def _hr_addresses():
    users = get_user_model().objects.filter(role='HR', is_archived=False, is_active=True).exclude(email='')
    return [u.email for u in users]


def _spec(to, subject, heading, paragraphs, details, label=None, url=None, attachments=(), related_id=None):
    return {'to': to, 'subject': subject, 'heading': heading, 'paragraphs': list(paragraphs), 'details': list(details),
            'button_label': label, 'button_url': url, 'attachments': list(attachments), 'related_id': related_id}


def _pdf(evaluation):
    try:
        from .evaluation_pdf import generate_evaluation_pdf
        name = ''.join(c if c.isalnum() else '_' for c in evaluation.employee_name).strip('_') or 'employee'
        return [(f"Performance_Evaluation_{name}.pdf", generate_evaluation_pdf(evaluation).getvalue(), 'application/pdf')]
    except Exception:
        logger.exception("Could not build the evaluation PDF for evaluation %s", evaluation.pk)
        return []


def _dear(first, last):
    """"Dear Jane" for Jane Moyo, "Dear Dr Smith" for Dr John Smith."""
    from .evaluation_workflow import TITLES
    words = (first or '').split()
    if len(words) > 1 and words[0].lower() in TITLES:
        return f"Dear {words[0]} {last}," if last else f"Dear {first},"
    return f"Dear {first},"


def _names(evaluations):
    return ', '.join(e.employee_name for e in evaluations)


def emails_for(event, recipient, ctx):
    out = []

    if event in ('evaluation_invite_supervisor', 'evaluation_reminder_supervisor'):
        round, first, people = ctx['round'], ctx['supervisor'], ctx['evaluations']
        again = ctx.get('resend') or ctx.get('reminder')
        prefix = 'Reminder: ' if again else ''
        count = len(people)
        out.append(_spec(
            [first.supervisor_email], f"{prefix}{round.name}: {count} evaluation{'s' if count != 1 else ''} to complete",
            'Evaluations are waiting for you',
            [_dear(first.supervisor_first_name, first.supervisor_last_name),
             f"Please complete a performance evaluation for each of the following people: {_names(people)}.",
             "You do not need to sign in. The button below opens your private page, which shows only your own staff. "
             f"The link is personal to you, so please do not forward it. It works for {_days()} days.",
             "Please review each form with the staff member before you submit it."
             + (f" The deadline is {round.deadline.strftime('%d %B %Y')}." if round.deadline else '')],
            [("Round", round.name), ("Evaluations", str(count))], label='Open my evaluations', url=ctx['link'],
            related_id=first.pk))

    elif event == 'evaluation_supervisor_link':
        round, people = ctx['round'], ctx['evaluations']
        first = ctx['first_name']
        lines = [_dear(first, ctx['last_name']),
                 f"Here is your private link for the {round.name}. Use it to add the people you supervise and to complete an evaluation for each of them.",
                 "You do not need to sign in. The link is personal to you, so please do not forward it. "
                 f"It works for {_days()} days, and a new request replaces it."]
        if people:
            lines.append(f"You already have evaluations waiting for: {_names(people)}.")
        if round.deadline:
            lines.append(f"The deadline is {round.deadline.strftime('%d %B %Y')}.")
        out.append(_spec([ctx['email']], f"{round.name}: your private link", 'Your private link',
                         lines, [("Round", round.name)], label='Open my evaluations', url=ctx['link'], related_id=round.pk))

    elif event == 'evaluation_submitted':
        e = ctx['evaluation']
        out.append(_spec(_hr_addresses(), f"{e.round.name}: {e.employee_name}'s evaluation is ready for you",
                         'An evaluation is waiting for HR',
                         [f"{e.supervisor_name} has submitted and signed the evaluation for {e.employee_name}.",
                          "Nothing has been sent to the employee. Please read it, then release it to the employee or send it back to the supervisor."],
                         [("Employee", e.employee_name), ("Supervisor", e.supervisor_name), ("Round", e.round.name)],
                         label='Open the evaluation', url=_hr_url(e), related_id=e.pk))

    elif event == 'evaluation_released':
        e, corrected = ctx['evaluation'], ctx.get('corrected')
        attachments = _pdf(e)
        details = [("Employee", e.employee_name), ("Supervisor", e.supervisor_name), ("Round", e.round.name)]
        if corrected:
            subject = f"CONFIDENTIAL: corrected copy of your performance evaluation ({e.round.name})"
            lines = [_dear(e.employee_first_name, e.employee_last_name),
                     "This is a corrected copy of your performance evaluation. It replaces the copy you received earlier, "
                     "so please disregard that one.",
                     "The evaluation is attached as a PDF. It is confidential, so please do not forward it."]
        else:
            subject = f"CONFIDENTIAL: your performance evaluation ({e.round.name})"
            lines = [_dear(e.employee_first_name, e.employee_last_name),
                     f"Your supervisor, {e.supervisor_name}, has completed your performance evaluation, and it is attached as a PDF.",
                     "It is confidential, so please do not forward it. If you have questions about it, please speak to your supervisor or to HR."]
        out.append(_spec([e.employee_email], subject, 'Your performance evaluation', lines, details,
                         attachments=attachments, related_id=e.pk))
        copy_to = [a for a in [e.supervisor_email] + _hr_addresses() if a]
        out.append(_spec(copy_to, f"Copy: {subject}", 'A copy of the released evaluation',
                         [f"{e.employee_name}'s evaluation has been released to {e.employee_email}."
                          + (" It is a corrected copy that replaces the earlier one." if corrected else ''),
                          "The PDF is attached for your records. It is confidential."],
                         details, attachments=attachments, related_id=e.pk))

    elif event == 'evaluation_sent_back':
        e, note = ctx['evaluation'], ctx.get('note', '')
        if ctx.get('was_released'):
            lead = (f"HR has reopened the evaluation for {e.employee_name} for a correction. When you submit it again, HR will release "
                    "a corrected copy to the employee.")
        else:
            lead = f"HR has sent back the evaluation for {e.employee_name}. The employee has not seen it."
        out.append(_spec([e.supervisor_email], f"{e.round.name}: {e.employee_name}'s evaluation needs a change",
                         'HR has asked for a change',
                         [_dear(e.supervisor_first_name, e.supervisor_last_name), lead, f"HR wrote: {note}",
                          "Your link is below. It shows all your staff for this round."],
                         [("Employee", e.employee_name), ("Round", e.round.name)],
                         label='Open my evaluations', url=ctx['link'], related_id=e.pk))

    elif event == 'evaluation_reminder_hr':
        waiting = ctx['evaluations']
        first = waiting[0]
        out.append(_spec(_hr_addresses(), f"Reminder: {len(waiting)} evaluation{'s' if len(waiting) != 1 else ''} waiting for release",
                         'Evaluations are waiting for HR',
                         [f"These evaluations have been waiting for HR to release them or send them back: {_names(waiting)}.",
                          "The employees have not received anything yet."],
                         [("Waiting", str(len(waiting))), ("Round", first.round.name)],
                         label='Open the board', url=_hr_board_url(first.round), related_id=first.pk))

    return out
