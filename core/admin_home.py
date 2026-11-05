from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from accounts.decorators import role_required
from employee_services.models import StudyBondApplication
from hr.models import UserRequest


@login_required
@role_required('ADMIN')
def admin_home(request):
    """
    The Admin's landing page. Deliberately small: the Admin's own employee services
    (apply for a Study Bond, request a letter) plus the one thing the Admin has to act on
    from this app, user requests from HR. Everything else about users, roles and records
    stays in the Django admin panel, which this page links to rather than copies.
    """
    user = request.user

    waiting = UserRequest.objects.filter(status='PENDING').select_related('submitted_by').order_by('created_at')
    waiting_count = waiting.count()

    # Same approver check the Staff home uses, so the sidebar matches.
    S = StudyBondApplication.Status
    pending_approvals = StudyBondApplication.objects.filter(approver=user, status=S.PENDING_APPROVAL).count()
    is_approver = pending_approvals > 0 or StudyBondApplication.objects.filter(approver=user).exists()

    returned_count = StudyBondApplication.objects.filter(employee=user, status=S.RETURNED).count()

    profile = getattr(user, 'employee_profile', None)

    return render(request, 'core/admin_home.html', {
        'waiting_count': waiting_count,
        'next_request': waiting.first(),
        'is_approver': is_approver,
        'pending_count': pending_approvals,
        'returned_count': returned_count,
        'profile_incomplete': not (profile and profile.profile_completed),
    })
