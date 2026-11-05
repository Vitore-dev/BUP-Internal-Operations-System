"""HR's pages: start a round, watch every review, step in when someone is stuck."""

import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.decorators import role_required
from core.utils import log_action
from . import workflow
from .access import join_url
from .models import Review, ReviewCycle
from .views import _form_context, _pdf_response
from .workflow import WorkflowError

S = Review.Status


def _days_since(moment):
    return (timezone.now() - moment).days if moment else 0


def _holder_label(review):
    who = review.holder()
    if who == 'employee':
        return review.employee_name, getattr(review.employee, 'email', '')
    if who == 'supervisor':
        return review.supervisor_name or 'Supervisor', review.supervisor_email
    if who == 'pi':
        return review.pi_name or 'PI', review.pi_email
    return '', ''


@login_required
@role_required('HR', 'ADMIN')
def hr_cycles(request):
    cycles = []
    for cycle in ReviewCycle.objects.all():
        reviews = list(cycle.reviews.all())
        cycles.append({'cycle': cycle, 'total': len(reviews),
                       'complete': sum(1 for r in reviews if r.status == S.COMPLETE),
                       'open': sum(1 for r in reviews if not r.is_finished and r.status != S.PI_DECLINED)})
    return render(request, 'employee_services/reviews/hr_cycles.html', {'cycles': cycles})


@login_required
@role_required('HR', 'ADMIN')
def hr_cycle_new(request):
    default_name = f'Mid-Year Review {timezone.now().year}'
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        kind = request.POST.get('kind') if request.POST.get('kind') in ('MID_YEAR', 'END_YEAR') else 'MID_YEAR'
        deadline, raw = None, (request.POST.get('deadline') or '').strip()
        if raw:
            try:
                deadline = dt.date.fromisoformat(raw)
            except ValueError:
                messages.error(request, 'The deadline is not a valid date.')
                return render(request, 'employee_services/reviews/hr_cycle_new.html', {'default_name': name})
        try:
            cycle = workflow.create_cycle(name, kind, deadline, request.user)
        except WorkflowError as error:
            messages.error(request, str(error))
            return render(request, 'employee_services/reviews/hr_cycle_new.html', {'default_name': name})
        log_action(request, 'REVIEW_ROUND_STARTED', description=f'{request.user} opened the round "{cycle.name}".')
        messages.success(request, f'"{cycle.name}" is open. Copy the link below and email it to your employees.')
        return redirect('reviews:hr_cycle_board', pk=cycle.pk)
    return render(request, 'employee_services/reviews/hr_cycle_new.html', {'default_name': default_name})


def _everyone():
    User = get_user_model()
    return list(User.objects.filter(is_active=True, is_archived=False).exclude(role=None)
                .order_by('first_name', 'last_name', 'username'))


@login_required
@role_required('HR', 'ADMIN')
def hr_cycle_board(request, pk):
    cycle = get_object_or_404(ReviewCycle, pk=pk)

    if request.method == 'POST' and request.POST.get('action') in ('close_round', 'open_round'):
        opening = request.POST.get('action') == 'open_round'
        workflow.set_cycle_open(cycle, opening)
        log_action(request, 'REVIEW_ROUND_OPENED' if opening else 'REVIEW_ROUND_CLOSED',
                   description=f'{request.user} {"reopened" if opening else "closed"} the round "{cycle.name}".')
        messages.success(request, 'The link works again.' if opening else 'The link is closed. Nobody new can start, and reviews already started carry on.')
        return redirect('reviews:hr_cycle_board', pk=pk)

    wanted = request.GET.get('status', '')
    rows, counts = [], {}
    all_reviews = list(cycle.reviews.select_related('employee'))
    for review in all_reviews:
        counts[review.status] = counts.get(review.status, 0) + 1
    for review in all_reviews:
        if wanted and review.status != wanted:
            continue
        who, address = _holder_label(review)
        rows.append({'review': review, 'who': who, 'address': address, 'days': _days_since(review.status_changed_at),
                     'overdue': bool(cycle.deadline and not review.is_finished and review.status != S.PI_DECLINED and cycle.deadline < timezone.now().date())})
    rows.sort(key=lambda r: -r['days'])

    waiting = workflow.not_started(cycle, _everyone())
    link = join_url(cycle)
    return render(request, 'employee_services/reviews/hr_cycle_board.html', {
        'cycle': cycle, 'rows': rows, 'total': len(all_reviews), 'wanted': wanted, 'link': link,
        'status_counts': [(value, label, counts.get(value, 0)) for value, label in Review.Status.choices],
        'not_started': waiting,
        'not_started_emails': '; '.join(p.email.strip() for p in waiting if (getattr(p, 'email', '') or '').strip()),
        'message_text': invitation_text(cycle, link),
    })


def invitation_text(cycle, link):
    """The note HR can paste into Outlook, with the round's link in it."""
    lines = [f'Dear colleagues,', '',
             f'Please complete your {cycle.name}.', '',
             'Open the link below and sign in with your BUP Microsoft account. '
             'Fill in Part I (your objectives and progress), then give your supervisor\'s name and email. '
             'Your supervisor will be emailed and will complete Part II with you, and then invite the PI to sign.', '',
             link]
    if cycle.deadline:
        lines += ['', f'Please finish by {cycle.deadline:%d %B %Y}.']
    lines += ['', 'Thank you.']
    return '\n'.join(lines)


@login_required
@role_required('HR', 'ADMIN')
def hr_review(request, pk):
    review = get_object_or_404(Review, pk=pk)
    ctx = _form_context(review)
    who, address = _holder_label(review)
    ctx.update({'events': review.events.all(), 'who': who, 'address': address, 'days': _days_since(review.status_changed_at),
                'can_reopen': review.status in (S.AWAITING_EMPLOYEE_SIGN, S.AWAITING_SUPERVISOR_SIGN, S.AWAITING_PI_INVITE,
                                                S.AWAITING_PI_SIGN, S.PI_DECLINED, S.COMPLETE),
                'can_close': not review.is_finished})
    return render(request, 'employee_services/reviews/hr_review.html', ctx)


@login_required
@role_required('HR', 'ADMIN')
def hr_review_action(request, pk):
    review = get_object_or_404(Review, pk=pk)
    if request.method != 'POST':
        return redirect('reviews:hr_review', pk=pk)
    action = request.POST.get('action')
    actor = request.user.get_full_name() or request.user.username
    try:
        if action in ('resend_employee', 'resend_supervisor', 'resend_pi'):
            workflow.hr_resend(review, action.split('_')[1].upper(), actor)
            messages.success(request, 'A fresh link was sent. The old one no longer works.')
        elif action in ('change_supervisor', 'change_pi'):
            role = 'SUPERVISOR' if action == 'change_supervisor' else 'PI'
            workflow.hr_change_person(review, role, request.POST.get('name'), request.POST.get('email'), actor)
            log_action(request, 'REVIEW_PERSON_CHANGED', description=f'{actor} changed the {role.lower()} on review #{review.pk} to {review.supervisor_email if role == "SUPERVISOR" else review.pi_email}.')
            messages.success(request, 'Updated. The old link no longer works.')
        elif action == 'reopen':
            workflow.hr_reopen(review, request.POST.get('note'), actor)
            log_action(request, 'REVIEW_REOPENED', description=f'{actor} reopened review #{review.pk} ({review.employee_name}).')
            messages.success(request, 'The review was reopened and sent back to the supervisor. Earlier signatures were cleared.')
        elif action == 'close':
            workflow.hr_close(review, request.POST.get('note'), actor)
            log_action(request, 'REVIEW_CLOSED', description=f'{actor} closed review #{review.pk} ({review.employee_name}).')
            messages.success(request, 'The review was closed.')
        else:
            messages.error(request, 'Unknown action.')
    except WorkflowError as error:
        messages.error(request, str(error))
    return redirect('reviews:hr_review', pk=pk)


@login_required
@role_required('HR', 'ADMIN')
def hr_review_pdf(request, pk):
    return _pdf_response(get_object_or_404(Review, pk=pk))
