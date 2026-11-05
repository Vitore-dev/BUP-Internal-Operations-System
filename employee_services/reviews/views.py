"""Pages for the employee (signed in) and for the supervisor and PI (an emailed link, no sign-in)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.utils import get_client_ip, log_action
from . import workflow
from .access import find_access
from .constants import COMPETENCIES, RATINGS, SIGNATURE_STATEMENT
from .models import Review, ReviewCycle
from .parsing import parse_details, parse_objectives, parse_part2
from .workflow import WorkflowError

S = Review.Status
COMPETENCY_HELP = {key: lines for key, _, lines in COMPETENCIES}


def _form_context(review):
    competencies = list(review.competencies.all())
    for row in competencies:
        row.help_lines = COMPETENCY_HELP.get(row.key, [])
    return {
        'review': review, 'objectives': review.objectives.all(), 'competencies': competencies,
        'signatures': review.signatures.all(), 'ratings': RATINGS, 'signature_statement': SIGNATURE_STATEMENT,
    }


def _thanks(done):
    return redirect(f"{reverse('reviews:thanks')}?done={done}")


def _audit(request, action, review, text):
    log_action(request, action, description=f'{text} (review #{review.pk}, {review.employee_name}).')


# ── the employee (signed in) ────────────────────────────────────────

@never_cache
@login_required
def join(request, code):
    """
    The one link HR emails to everyone. Whoever opens it signs in first, so the system knows who they are.
    They see their own review if they already started one; otherwise a button starts it.
    """
    cycle = ReviewCycle.objects.filter(code=code).first() if 0 < len(code) <= 64 else None
    if cycle is None:
        return render(request, 'employee_services/reviews/join_invalid.html', {}, status=404)
    existing = Review.objects.filter(cycle=cycle, employee=request.user).first()
    if existing is not None:
        return redirect('reviews:employee_review', pk=existing.pk)
    if request.method == 'POST' and cycle.is_open:
        try:
            review, _ = workflow.join_cycle(cycle, request.user)
        except WorkflowError as error:
            messages.error(request, str(error))
            return redirect('reviews:join', code=code)
        _audit(request, 'REVIEW_STARTED', review, f'{review.employee_name} started their review in "{cycle.name}"')
        return redirect('reviews:employee_review', pk=review.pk)
    return render(request, 'employee_services/reviews/join.html', {'cycle': cycle})


@login_required
def my_reviews(request):
    reviews = Review.objects.filter(employee=request.user).select_related('cycle')
    return render(request, 'employee_services/reviews/my_reviews.html', {'reviews': reviews})


@login_required
def employee_review(request, pk):
    review = get_object_or_404(Review, pk=pk, employee=request.user)     # you can only open your own
    actor = request.user.get_full_name() or request.user.username

    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action in ('save', 'submit'):
                details, date_error = parse_details(request.POST)
                if date_error:
                    raise WorkflowError(date_error)
                workflow.save_part1(review, details, parse_objectives(request.POST))
                if action == 'submit':
                    # Not sent yet: show the address and ask the employee to confirm it first.
                    email = workflow.check_ready_for_supervisor(review)
                    ctx = _form_context(review)
                    ctx.update({'email': email, 'notice': workflow.address_notice(review, email)})
                    return render(request, 'employee_services/reviews/employee_send_confirm.html', ctx)
                messages.success(request, 'Your draft was saved.')
                return redirect('reviews:employee_review', pk=pk)

            if action == 'submit_confirm':
                workflow.submit_to_supervisor(review, actor, confirmed_email=request.POST.get('confirmed_email'))
                _audit(request, 'REVIEW_SENT_TO_SUPERVISOR', review, f'{actor} sent Part I to {review.supervisor_email}')
                messages.success(request, f'Sent to {review.supervisor_name}. They have been emailed a link.')
                return redirect('reviews:employee_review', pk=pk)

            if action == 'request_changes':
                workflow.employee_request_changes(review, request.POST.get('note'), actor)
                messages.success(request, 'Your request was sent to your supervisor.')
                return redirect('reviews:employee_review', pk=pk)

            if action == 'sign_preview':
                name = (request.POST.get('typed_name') or '').strip()
                if len(name) < 2:
                    raise WorkflowError('Please type your full name to sign.')
                if review.status != S.AWAITING_EMPLOYEE_SIGN:
                    raise WorkflowError('This review is not waiting for your signature.')
                ctx = _form_context(review)
                ctx.update({'typed_name': name, 'comment': (request.POST.get('comment') or '').strip()})
                return render(request, 'employee_services/reviews/employee_sign_confirm.html', ctx)

            if action == 'sign_confirm':
                workflow.employee_sign(review, request.POST.get('typed_name'), request.POST.get('comment'), get_client_ip(request), actor)
                _audit(request, 'REVIEW_SIGNED', review, f'{actor} signed as the employee')
                messages.success(request, 'You have signed. Your supervisor has been emailed.')
                return redirect('reviews:employee_review', pk=pk)
        except WorkflowError as error:
            messages.error(request, str(error))
            return redirect('reviews:employee_review', pk=pk)

    mode = {S.WITH_EMPLOYEE: 'edit', S.AWAITING_EMPLOYEE_SIGN: 'sign'}.get(review.status, 'view')
    ctx = _form_context(review)
    ctx['mode'] = mode
    return render(request, 'employee_services/reviews/employee_review.html', ctx)


@login_required
def employee_pdf(request, pk):
    review = get_object_or_404(Review, pk=pk, employee=request.user)
    if review.status != S.COMPLETE:
        messages.info(request, 'The signed copy is available once everyone has signed.')
        return redirect('reviews:employee_review', pk=pk)
    return _pdf_response(review)


def _pdf_response(review):
    from .pdf import generate_review_pdf
    response = HttpResponse(generate_review_pdf(review).getvalue(), content_type='application/pdf')
    name = ''.join(c if c.isalnum() else '_' for c in review.employee_name).strip('_') or 'employee'
    response['Content-Disposition'] = f'attachment; filename="Review_{name}_{review.pk}.pdf"'
    return response


# ── public: the supervisor's and the PI's emailed link ──────────────

def _public(request, template, context, status=200):
    response = render(request, template, context, status=status)
    # 'same-origin', never 'no-referrer': that value makes browsers send "Origin: null" on form posts, which Django's CSRF check rejects.
    response['Referrer-Policy'] = 'same-origin'
    return response


def guidelines(request):
    return _public(request, 'employee_services/reviews/public/guidelines.html', {'competencies': COMPETENCIES})


THANKS = {
    'signed': ('Thank you, you have signed', 'Everyone will receive a signed copy by email once the review is complete.'),
    'signed_final': ('Thank you, the review is complete', 'A signed copy has been emailed to everyone, and HR has been told.'),
    'sent_back': ('Sent back to the employee', 'They have been emailed. You will get a new link when they send it back.'),
    'declined': ('Your decision was recorded', 'HR and the supervisor have been told that you did not sign.'),
}


@never_cache
def thanks(request):
    heading, text = THANKS.get(request.GET.get('done'), ('Thank you', 'You can close this page.'))
    return _public(request, 'employee_services/reviews/public/thanks.html', {'heading': heading, 'text': text})


def _mode(access, review):
    if access.role == 'SUPERVISOR':
        return {S.WITH_SUPERVISOR: 'edit', S.AWAITING_SUPERVISOR_SIGN: 'sign', S.AWAITING_PI_INVITE: 'invite_pi'}.get(review.status, 'wait')
    return 'sign' if review.status == S.AWAITING_PI_SIGN else 'wait'


@never_cache
def link(request, token):
    access = find_access(token)
    if access is None:
        return _public(request, 'employee_services/reviews/public/invalid.html', {}, status=404)
    review = access.review
    ip = get_client_ip(request)
    here = redirect('reviews:link', token=token)

    if request.method == 'POST':
        action = request.POST.get('action')
        role = access.role
        try:
            if role == 'SUPERVISOR' and action in ('save', 'send_back', 'complete'):
                workflow.save_part2(review, *parse_part2(request.POST))
                if action == 'send_back':
                    workflow.send_back_to_employee(review, request.POST.get('note'), review.supervisor_email)
                    _audit(request, 'REVIEW_SENT_BACK', review, f'{review.supervisor_email} sent the review back to the employee')
                    return _thanks('sent_back')
                if action == 'complete':
                    workflow.complete_content(review, review.supervisor_email)
                    messages.success(request, 'Part II is finished. The employee has been emailed to read and sign.')
                else:
                    messages.success(request, 'Your draft was saved.')
                return here

            if action == 'sign_preview':
                name = (request.POST.get('typed_name') or '').strip()
                if len(name) < 2:
                    raise WorkflowError('Please type your full name to sign.')
                if _mode(access, review) != 'sign':
                    raise WorkflowError('This review is not waiting for your signature.')
                ctx = _form_context(review)
                ctx.update({'token': token, 'role': role, 'typed_name': name})
                return _public(request, 'employee_services/reviews/public/sign_confirm.html', ctx)

            if action == 'sign_confirm':
                if role == 'SUPERVISOR':
                    workflow.supervisor_sign(review, request.POST.get('typed_name'), ip)
                    _audit(request, 'REVIEW_SIGNED', review, f'{review.supervisor_email} signed as the supervisor')
                    messages.success(request, 'You have signed. Now please invite the PI, who will sign last.')
                    return here
                workflow.pi_sign(review, request.POST.get('typed_name'), ip)
                _audit(request, 'REVIEW_SIGNED', review, f'{review.pi_email} signed as the PI; the review is complete')
                return _thanks('signed_final')

            if role == 'SUPERVISOR' and action == 'invite_pi':
                # Not sent yet: show the address and ask the supervisor to confirm it first.
                pi_name, pi_email = workflow.check_pi_invite(review, request.POST.get('pi_name'), request.POST.get('pi_email'))
                ctx = _form_context(review)
                ctx.update({'token': token, 'pi_name': pi_name, 'pi_email': pi_email,
                            'notice': workflow.address_notice(review, pi_email)})
                return _public(request, 'employee_services/reviews/public/pi_invite_confirm.html', ctx)

            if role == 'SUPERVISOR' and action == 'invite_pi_confirm':
                workflow.invite_pi(review, request.POST.get('pi_name'), request.POST.get('pi_email'))
                _audit(request, 'REVIEW_PI_INVITED', review, f'{review.supervisor_email} invited the PI {review.pi_email}')
                messages.success(request, f'Sent to {review.pi_name}. They have been emailed a link to sign.')
                return here

            if role == 'PI' and action == 'decline':
                workflow.pi_decline(review, request.POST.get('reason'), ip)
                _audit(request, 'REVIEW_PI_DECLINED', review, f'{review.pi_email} declined to sign')
                return _thanks('declined')
        except WorkflowError as error:
            messages.error(request, str(error))
            return here

    access.last_used_at = timezone.now()
    access.save()
    ctx = _form_context(review)
    ctx.update({'token': token, 'role': access.role, 'mode': _mode(access, review)})
    template = 'employee_services/reviews/public/supervisor.html' if access.role == 'SUPERVISOR' else 'employee_services/reviews/public/pi.html'
    return _public(request, template, ctx)
