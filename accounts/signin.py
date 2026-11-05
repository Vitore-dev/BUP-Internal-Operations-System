"""
The sign-in page staff see first.

It shows the BUP logo and one button. The button goes to the existing Microsoft sign-in
(azure_auth's login view), which does the real authentication. This page only adds the welcome
and the loading dots while the browser travels to Microsoft. It never handles a password.
"""

from django.shortcuts import render
from django.urls import NoReverseMatch, reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.cache import never_cache


def _microsoft_login_url():
    try:
        return reverse('azure_auth:login')
    except NoReverseMatch:
        return '/accounts/login'


def _safe_next(request):
    """The page the person was trying to reach, only if it is on this site. Anything else is dropped."""
    target = request.GET.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return ''


@never_cache
def signin_page(request):
    login_url = _microsoft_login_url()
    target = _safe_next(request)
    if target:
        login_url += '?' + urlencode({'next': target})
    # Someone already signed in who lands here is offered "Continue" rather than being redirected, so a
    # signed-in account that cannot reach the home page can never be bounced back and forth.
    already = request.user if request.user.is_authenticated else None
    return render(request, 'accounts/signin.html', {'login_url': login_url, 'already': already, 'next_url': target or '/'})
