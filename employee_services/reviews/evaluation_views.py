"""
Pages for the Performance Evaluation: HR's pages (signed in) and the supervisor's pages (an emailed
link, no sign-in, because some supervisors are PIs without a BUP account).
"""

import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from accounts.decorators import role_required
from core.utils import get_client_ip, log_action
from . import evaluation_workflow as wf
from .evaluation_models import Evaluation, EvaluationRound
from .workflow import WorkflowError

S = Evaluation.Status
READERS = ('HR', 'ADMIN', 'DIRECTOR')   # may look at the board, an evaluation and its PDF
ACTORS = ('HR', 'ADMIN')                # may open rounds, release, send back and change people
STATUS_ORDER = [S.WITH_SUPERVISOR, S.WAITING_HR, S.RELEASED, S.CLOSED]


def _actor(user):
    return user.get_full_name() or user.username


def _days_since(moment):
    return (timezone.now() - moment).days if moment else 0


def _public(request, template, context, status=200):
    response = render(request, template, context, status=status)
    # 'same-origin', never 'no-referrer': that value makes browsers send "Origin: null" on form posts, which Django's CSRF check rejects.
    response['Referrer-Policy'] = 'same-origin'
    return response


def _pdf_response(evaluation):
    from .evaluation_pdf import generate_evaluation_pdf
    response = HttpResponse(generate_evaluation_pdf(evaluation).getvalue(), content_type='application/pdf')
    name = ''.join(c if c.isalnum() else '_' for c in evaluation.employee_name).strip('_') or 'employee'
    response['Content-Disposition'] = f'attachment; filename="Performance_Evaluation_{name}_{evaluation.pk}.pdf"'
    return response


# ── HR ──────────────────────────────────────────────────────────────

@login_required
@role_required(*READERS)
def hr_rounds(request):
    rows = []
    for round in EvaluationRound.objects.all():
        items = list(round.evaluations.all())
        rows.append({'round': round, 'total': len(items),
                     'waiting': sum(1 for e in items if e.status == S.WAITING_HR),
                     'released': sum(1 for e in items if e.status == S.RELEASED),
                     'with_supervisor': sum(1 for e in items if e.status == S.WITH_SUPERVISOR)})
    return render(request, 'employee_services/reviews/evaluation/hr_rounds.html',
                  {'rows': rows, 'can_act': request.user.role in ACTORS})


@login_required
@role_required(*ACTORS)
def hr_round_new(request):
    default_name = f'Performance Evaluation {timezone.now().year}'
    page = 'employee_services/reviews/evaluation/hr_round_new.html'
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        deadline, raw = None, (request.POST.get('deadline') or '').strip()
        if raw:
            try:
                deadline = dt.date.fromisoformat(raw)
            except ValueError:
                messages.error(request, 'The deadline is not a valid date.')
                return render(request, page, {'default_name': name})
        try:
            round = wf.create_round(name, deadline, request.user)
        except WorkflowError as error:
            messages.error(request, str(error))
            return render(request, page, {'default_name': name})
        log_action(request, 'EVALUATION_ROUND_STARTED', description=f'{request.user} opened the round "{round.name}".')
        messages.success(request, f'"{round.name}" is open. Copy the link below and email it to your supervisors.')
        return redirect('reviews:eval_hr_round', pk=round.pk)
    return render(request, page, {'default_name': default_name})


def invitation_text(round, link):
    """The note HR can paste into Outlook, with the round's link in it."""
    lines = ['Dear colleagues,', '',
             f'Please complete a performance evaluation for each person you supervise: {round.name}.', '',
             'Open the link below and enter your name and email address. We will email you your own private link, '
             'where you add the people you supervise and fill in a form for each of them. You do not need to sign in. '
             'Please review each form with the staff member before you submit it.', '',
             link]
    if round.deadline:
        lines += ['', f'Please finish by {round.deadline:%d %B %Y}.']
    lines += ['', 'Thank you.']
    return '\n'.join(lines)


@login_required
@role_required(*READERS)
def hr_round(request, pk):
    round = get_object_or_404(EvaluationRound, pk=pk)
    can_act = request.user.role in ACTORS
    pasted = ''

    if request.method == 'POST':
        if not can_act:
            messages.error(request, 'Only HR can change a round.')
            return redirect('reviews:eval_hr_round', pk=pk)
        action = request.POST.get('action')
        actor = _actor(request.user)
        try:
            if action == 'add':
                pasted = request.POST.get('people') or ''
                rows, errors = wf.parse_assignments(pasted)
                if errors:
                    for line in errors[:15]:
                        messages.error(request, line)
                    if len(errors) > 15:
                        messages.error(request, f'...and {len(errors) - 15} more lines with problems. Nobody was added; please fix the lines and paste again.')
                    else:
                        messages.error(request, 'Nobody was added. Please fix the lines above and paste again.')
                else:
                    added, skipped = wf.add_assignments(round, rows, actor)
                    log_action(request, 'EVALUATION_PEOPLE_ADDED', description=f'{actor} added {len(added)} people to "{round.name}".')
                    text = f'{len(added)} added.'
                    if skipped:
                        text += f' Already in this round, so skipped: {", ".join(skipped)}.'
                    messages.success(request, text)
                    return redirect('reviews:eval_hr_round', pk=pk)
            elif action == 'send_invites':
                count = wf.send_invites(round, actor)
                log_action(request, 'EVALUATION_INVITES_SENT', description=f'{actor} emailed {count} supervisors for "{round.name}".')
                messages.success(request, f'{count} supervisor{"s were" if count != 1 else " was"} emailed their private link.' if count
                                 else 'Everyone with something outstanding has already been emailed.')
                return redirect('reviews:eval_hr_round', pk=pk)
            elif action == 'resend':
                wf.resend_link(round, request.POST.get('supervisor_email'), actor)
                messages.success(request, 'A fresh link was emailed. The old one no longer works.')
                return redirect('reviews:eval_hr_round', pk=pk)
            elif action == 'copy_link':
                url, group = wf.new_link_to_copy(round, request.POST.get('supervisor_email'), actor)
                request.session['eval_copy'] = {'url': url, 'name': group[0].supervisor_name, 'people': [e.employee_name for e in group]}
                return redirect('reviews:eval_hr_round', pk=pk)
            elif action in ('close_round', 'open_round'):
                wf.set_round_open(round, action == 'open_round')
                messages.success(request, 'The round is open.' if action == 'open_round'
                                 else 'The round is closed. Reminders stop; evaluations already started can still be finished.')
                return redirect('reviews:eval_hr_round', pk=pk)
            else:
                messages.error(request, 'Unknown action.')
        except WorkflowError as error:
            messages.error(request, str(error))

    wanted = request.GET.get('status', '')
    evaluations = list(round.evaluations.all())
    counts = {}
    for e in evaluations:
        counts[e.status] = counts.get(e.status, 0) + 1
    rows = []
    for e in evaluations:
        if wanted and e.status != wanted:
            continue
        rows.append({'e': e, 'days': _days_since(e.status_changed_at),
                     'sent_back': e.status == S.WITH_SUPERVISOR and bool(e.return_note),
                     'not_invited': e.status == S.WITH_SUPERVISOR and e.invited_at is None,
                     'overdue': bool(round.deadline and e.status in (S.WITH_SUPERVISOR, S.WAITING_HR) and round.deadline < timezone.now().date())})
    rows.sort(key=lambda r: (-r['days'], r['e'].employee_name))

    # one line per supervisor with something outstanding, for resending a link or copying one
    supervisors = {}
    for e in evaluations:
        if e.status == S.WITH_SUPERVISOR:
            item = supervisors.setdefault(e.supervisor_email, {'name': e.supervisor_name, 'email': e.supervisor_email, 'people': []})
            item['people'].append(e.employee_name)
    not_invited = sum(1 for e in evaluations if e.status == S.WITH_SUPERVISOR and e.invited_at is None)
    return render(request, 'employee_services/reviews/evaluation/hr_round.html', {
        'round': round, 'rows': rows, 'total': len(evaluations), 'wanted': wanted, 'pasted': pasted,
        'status_counts': [(value, label, counts.get(value, 0)) for value, label in S.choices],
        'supervisors': sorted(supervisors.values(), key=lambda s: s['name']), 'not_invited': not_invited,
        'can_act': can_act, 'copy': request.session.pop('eval_copy', None),
        'link': wf.join_url(round), 'message_text': invitation_text(round, wf.join_url(round)),
        'not_yet_with_hr': sum(1 for e in evaluations if e.status == S.WITH_SUPERVISOR),
    })


@login_required
@role_required(*READERS)
def hr_detail(request, pk):
    evaluation = get_object_or_404(Evaluation.objects.select_related('round'), pk=pk)
    return render(request, 'employee_services/reviews/evaluation/hr_detail.html', {
        'e': evaluation, 'events': evaluation.events.all(), 'submissions': evaluation.submissions.all(),
        'days': _days_since(evaluation.status_changed_at), 'can_act': request.user.role in ACTORS,
        'goals_label': evaluation.get_previous_goals_display() if evaluation.previous_goals else '',
    })


@login_required
@role_required(*ACTORS)
def hr_action(request, pk):
    evaluation = get_object_or_404(Evaluation.objects.select_related('round'), pk=pk)
    if request.method != 'POST':
        return redirect('reviews:eval_hr_detail', pk=pk)
    action = request.POST.get('action')
    actor = _actor(request.user)
    post = request.POST
    try:
        if action == 'release':
            wf.hr_release(evaluation, actor)
            log_action(request, 'EVALUATION_RELEASED', description=f'{actor} released evaluation #{evaluation.pk} ({evaluation.employee_name}).')
            messages.success(request, f'Released. {evaluation.employee_name} was emailed the PDF, with a copy to the supervisor and HR.')
        elif action == 'send_back':
            wf.hr_send_back(evaluation, post.get('note'), actor)
            log_action(request, 'EVALUATION_SENT_BACK', description=f'{actor} sent back evaluation #{evaluation.pk} ({evaluation.employee_name}).')
            messages.success(request, 'Sent back. The supervisor was emailed their link. The employee has been told nothing.')
        elif action == 'change_supervisor':
            wf.hr_change_supervisor(evaluation, post.get('first_name'), post.get('last_name'), post.get('email'), actor)
            log_action(request, 'EVALUATION_SUPERVISOR_CHANGED', description=f'{actor} changed the supervisor on evaluation #{evaluation.pk}.')
            messages.success(request, 'Updated. The old person can no longer see this evaluation.')
        elif action == 'change_employee':
            wf.hr_change_employee(evaluation, post.get('first_name'), post.get('last_name'), post.get('email'), actor)
            messages.success(request, 'Updated.')
        elif action == 'close':
            wf.hr_close(evaluation, post.get('note'), actor)
            log_action(request, 'EVALUATION_CLOSED', description=f'{actor} closed evaluation #{evaluation.pk}.')
            messages.success(request, 'The evaluation was closed.')
        else:
            messages.error(request, 'Unknown action.')
    except WorkflowError as error:
        messages.error(request, str(error))
    return redirect('reviews:eval_hr_detail', pk=pk)


@login_required
@role_required(*READERS)
def hr_pdf(request, pk):
    return _pdf_response(get_object_or_404(Evaluation.objects.select_related('round'), pk=pk))


# ── the supervisor: an emailed link, no sign-in ─────────────────────

@never_cache
def join(request, code):
    """The one link HR sends to every supervisor: they say who they are and are emailed their own private link."""
    round = wf.find_round(code)
    if round is None:
        return _invalid(request)
    page = 'employee_services/reviews/evaluation/public_join.html'
    posted = {}
    if request.method == 'POST':
        posted = {k: (request.POST.get(k) or '').strip() for k in ('first_name', 'last_name', 'email')}
        try:
            wf.join_round(round, posted['first_name'], posted['last_name'], posted['email'])
            return _public(request, 'employee_services/reviews/evaluation/public_join_sent.html', {'round': round, 'email': posted['email'].lower()})
        except WorkflowError as error:
            messages.error(request, str(error))
    return _public(request, page, {'round': round, 'posted': posted})


def _invalid(request):
    return _public(request, 'employee_services/reviews/public/invalid.html', {}, status=404)


@never_cache
def supervisor_list(request, token):
    access = wf.find_link(token)
    if access is None:
        return _invalid(request)
    access.last_used_at = timezone.now()
    access.save()
    posted = {}
    if request.method == 'POST' and request.POST.get('action') == 'add_staff':
        posted = {k: (request.POST.get(k) or '').strip() for k in ('first_name', 'last_name', 'email', 'job_title')}
        try:
            added = wf.add_staff(access, posted['first_name'], posted['last_name'], posted['email'], posted['job_title'], access.email)
            messages.success(request, f'{added.employee_name} was added. Open their form below to fill it in.')
            return redirect('reviews:eval_link', token=token)
        except WorkflowError as error:
            messages.error(request, str(error))
    evaluations = wf.evaluations_for(access)
    return _public(request, 'employee_services/reviews/evaluation/public_list.html', {
        'token': token, 'round': access.round, 'evaluations': evaluations, 'posted': posted,
        'name': access.first_name or (evaluations[0].supervisor_first_name if evaluations else ''),
        'todo': sum(1 for e in evaluations if e.status == S.WITH_SUPERVISOR),
    })


@never_cache
def supervisor_form(request, token, pk):
    access = wf.find_link(token)
    if access is None:
        return _invalid(request)
    evaluation = next((e for e in wf.evaluations_for(access) if e.pk == pk), None)
    if evaluation is None:
        return _invalid(request)
    here = redirect('reviews:eval_form', token=token, pk=pk)
    back = redirect('reviews:eval_link', token=token)
    ip = get_client_ip(request)
    sender = evaluation.supervisor_email
    data = None

    if request.method == 'POST':
        data = wf.parse_form(request.POST)
        try:
            if request.POST.get('action') == 'save':
                wf.save_draft(evaluation, data, sender)
                messages.success(request, 'Your draft was saved.')
                return here
            if request.POST.get('action') == 'submit':
                wf.submit(evaluation, data, ip, sender)
                messages.success(request, f'Submitted. HR will read {evaluation.employee_name}\'s evaluation and release it to them.')
                return back
        except WorkflowError as error:
            messages.error(request, str(error))

    if data is None:
        data = {name: getattr(evaluation, name) for name in wf.FORM_FIELDS}
        data.update({'employee_email': evaluation.employee_email, 'previous_goals': evaluation.previous_goals,
                     'overall_rating': str(evaluation.overall_rating or ''),
                     'evaluation_date': evaluation.evaluation_date.isoformat() if evaluation.evaluation_date else '',
                     'signed_name': '', 'confirm_email': False, 'certify': False})
    return _public(request, 'employee_services/reviews/evaluation/public_form.html', {
        'token': token, 'e': evaluation, 'locked': evaluation.is_locked, 'data': data,
        'ratings': wf.RATINGS, 'goal_choices': wf.GOAL_CHOICES, 'certification': wf.CERTIFICATION,
        'signature_statement': wf.SIGNATURE_STATEMENT,
    })
