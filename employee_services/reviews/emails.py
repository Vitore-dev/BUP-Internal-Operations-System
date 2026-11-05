"""
Who is emailed what, at each step of a review. HR is emailed once for a finished review (when the PI
signs, with the signed PDF), and when a PI declines, because then HR has to step in. HR is not emailed
about the steps in between; the HR board shows those. Builders only: sending, logging and the test-mode
safety rules live in core/mailer.py. An email names the person and the review and says what is
needed. It never contains any of the review's content.
"""

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse

logger = logging.getLogger('employee_services.reviews.emails')


def _base():
    return getattr(settings, 'SITE_BASE_URL', 'http://localhost:8000').rstrip('/')


def _employee_url(review):
    return _base() + reverse('reviews:employee_review', args=[review.pk])


def _hr_url(review):
    return _base() + reverse('reviews:hr_review', args=[review.pk])


def _days():
    return int(getattr(settings, 'REVIEW_LINK_DAYS', 30))


def _hr_addresses():
    users = get_user_model().objects.filter(role='HR', is_archived=False, is_active=True).exclude(email='')
    return [u.email for u in users]


def _employee_address(review):
    return (getattr(review.employee, 'email', '') or '').strip()


def _spec(to, subject, heading, paragraphs, review, label=None, url=None, attachments=()):
    return {
        'to': to, 'subject': subject, 'heading': heading, 'paragraphs': list(paragraphs),
        'details': [("Employee", review.employee_name), ("Review", review.cycle.name)],
        'button_label': label, 'button_url': url, 'attachments': list(attachments), 'related_id': review.pk,
    }


def _pdf(review):
    try:
        from .pdf import generate_review_pdf
        name = ''.join(c if c.isalnum() else '_' for c in review.employee_name).strip('_') or 'employee'
        return [(f"{review.cycle.kind.title().replace('_', '-')}_Review_{name}.pdf", generate_review_pdf(review).getvalue(), 'application/pdf')]
    except Exception:
        logger.exception("Could not build the review PDF for review %s", review.pk)
        return []


def emails_for(event, recipient, ctx):
    review = ctx.get('review')
    if review is None:
        return []
    cycle = review.cycle
    employee = review.employee_name
    link = ctx.get('link')
    prefix = 'Reminder: ' if (ctx.get('resend') or ctx.get('reminder')) else ''
    out = []

    if event == 'review_invite_supervisor':
        out.append(_spec([review.supervisor_email], f"{prefix}{cycle.name}: your input is needed for {employee}",
                         "A review is waiting for you",
                         [f"Dear {review.supervisor_name},",
                          f"{employee} has asked you to take part in their {cycle.name}.",
                          "Open the link below to read their objectives and complete your part. You do not need to sign in.",
                          f"The link works for {_days()} days."],
                         review, "Open the review", link))

    elif event == 'review_returned':
        to = _employee_address(review)
        if to:
            out.append(_spec([to], f"Your {cycle.name} was sent back to you", "Your supervisor sent your review back",
                             [f"{review.supervisor_name} would like you to change something before the review goes on.",
                              f"Note: {review.return_note}"],
                             review, "Open my review", _employee_url(review)))

    elif event == 'review_changes_requested':
        out.append(_spec([review.supervisor_email], f"{cycle.name}: {employee} asked for a change",
                         "A change was requested",
                         [f"Dear {review.supervisor_name},",
                          f"{employee} read the finished review and would like something changed before signing.",
                          f"Note: {review.return_note}"],
                         review, "Open the review", link))

    elif event == 'review_ready_to_sign':
        to = _employee_address(review)
        if to:
            out.append(_spec([to], f"Your {cycle.name} is ready for you to read and sign", "Please read and sign your review",
                             [f"{review.supervisor_name} has completed Part II. The form is now locked.",
                              "Please read it. If you are happy, sign it. If you would like something changed, you can ask your supervisor."],
                             review, "Read and sign", _employee_url(review)))

    elif event == 'review_supervisor_turn':
        out.append(_spec([review.supervisor_email], f"{cycle.name}: {employee} has signed, your turn",
                         "It is your turn to sign",
                         [f"Dear {review.supervisor_name},", f"{employee} has read and signed the review. Please read it and sign.",
                          f"The link works for {_days()} days."],
                         review, "Read and sign", link))

    elif event == 'review_invite_pi':
        out.append(_spec([review.pi_email], f"{prefix}{cycle.name} for {employee}: please read and sign",
                         "A review is waiting for your signature",
                         [f"Dear {review.pi_name},",
                          f"{employee}'s {cycle.name} has been completed and signed by {employee} and {review.supervisor_name}. "
                          "As Principal Investigator you are asked to read it and sign. You do not need to sign in.",
                          f"The link works for {_days()} days."],
                         review, "Read and sign", link))

    elif event == 'review_complete':
        pdf = _pdf(review)
        done = f"The {cycle.name} for {employee} has been signed by everyone."
        employee_to = _employee_address(review)
        if employee_to:
            out.append(_spec([employee_to], f"Your signed {cycle.name}", "Your review is complete",
                             [done, "Your signed copy is attached."], review, attachments=pdf))
        out.append(_spec([review.supervisor_email], f"The signed {cycle.name} for {employee}", "The review is complete",
                         [done, "The signed copy is attached."], review, attachments=pdf))
        out.append(_spec([review.pi_email], f"The signed {cycle.name} for {employee}", "The review is complete",
                         [done, "The signed copy is attached."], review, attachments=pdf))
        out.append(_spec(_hr_addresses(), f"Signed {cycle.name}: {employee}", "A review has been completed",
                         [done, "The signed copy is attached."], review, "Open in the system", _hr_url(review), attachments=pdf))

    elif event == 'review_pi_declined':
        reason = f"Reason given: {ctx.get('reason', '')}"
        out.append(_spec(_hr_addresses(), f"{cycle.name}: the PI did not sign for {employee}", "The PI did not sign",
                         [f"{review.pi_name} chose not to sign {employee}'s review.", reason], review,
                         "Open in the system", _hr_url(review)))
        out.append(_spec([review.supervisor_email], f"{cycle.name}: the PI did not sign for {employee}", "The PI did not sign",
                         [f"{review.pi_name} chose not to sign {employee}'s review.", reason, "HR has been told and will be in touch."], review))

    elif event == 'review_reopened':
        out.append(_spec([review.supervisor_email], f"{cycle.name} for {employee} was reopened", "A review was reopened",
                         [f"Dear {review.supervisor_name},", "HR has reopened this review so it can be corrected. Earlier signatures were cleared.",
                          f"Note from HR: {ctx.get('note', review.return_note)}"],
                         review, "Open the review", link))
        to = _employee_address(review)
        if to:
            out.append(_spec([to], f"Your {cycle.name} was reopened", "Your review was reopened",
                             ["HR has reopened your review so it can be corrected, and earlier signatures were cleared.",
                              "You will be asked to read and sign it again once it is finished."], review))

    elif event == 'review_closed':
        to = _employee_address(review)
        if to:
            out.append(_spec([to], f"Your {cycle.name} was closed", "Your review was closed",
                             ["HR has closed this review, so it no longer needs anything from you.",
                              f"Note from HR: {ctx.get('note', '')}"], review))

    elif event == 'review_reminder':
        who = ctx.get('holder')
        if who == 'employee':
            to = _employee_address(review)
            if to:
                out.append(_spec([to], f"Reminder: your {cycle.name} is waiting for you", "Your review is waiting for you",
                                 ["This is a friendly reminder that your review is waiting for you."], review,
                                 "Open my review", _employee_url(review)))
        elif who == 'supervisor':
            out.append(_spec([review.supervisor_email], f"Reminder: {cycle.name} for {employee} is waiting for you",
                             "A review is waiting for you",
                             [f"Dear {review.supervisor_name},", f"This is a friendly reminder that {employee}'s review is waiting for you."],
                             review, "Open the review", link))
        elif who == 'pi':
            out.append(_spec([review.pi_email], f"Reminder: {cycle.name} for {employee} is waiting for your signature",
                             "A review is waiting for your signature",
                             [f"Dear {review.pi_name},", f"This is a friendly reminder that {employee}'s review is waiting for your signature."],
                             review, "Read and sign", link))

    return out
