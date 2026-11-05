from django import template
from django.db import DatabaseError

register = template.Library()


@register.simple_tag
def open_reviews(user):
    """The signed-in person's reviews that are waiting for THEM (to fill in, or to read and sign)."""
    if not getattr(user, 'is_authenticated', False):
        return []
    from employee_services.reviews.models import Review
    try:
        return list(Review.objects.filter(employee=user, status__in=['WITH_EMPLOYEE', 'AWAITING_EMPLOYEE_SIGN']).select_related('cycle'))
    except DatabaseError:
        # The tables are not there yet (migrations not run). A sidebar note is not worth breaking every page for.
        return []
