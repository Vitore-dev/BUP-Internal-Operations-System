"""
One switch for every notification in the system.

Views call notify() at each workflow step. For Study Bond events the message
is built in employee_services/study_bond_emails.py and sent through
core/mailer.py (Microsoft Graph). No view needs to know how email works, and
a failure here can never break a workflow step.

Usage:
    from core.notifications import notify
    notify('study_bond_approved', recipient=application.employee, context={'application': application})
"""

import logging

logger = logging.getLogger('core.notifications')

# event name prefix -> the module that builds those emails
EMAIL_BUILDERS = {
    'study_bond_': 'employee_services.study_bond_emails',
    # tried in order, so it works whichever version of the review code is installed
    'review_': ('employee_services.reviews.emails', 'reviews.emails'),
    'evaluation_': 'employee_services.reviews.evaluation_emails',
    'onboarding_': 'onboarding.emails',
}


def _load_builder(modules):
    """Import the first of these modules that exists. A module that exists but is broken still raises."""
    import importlib
    if isinstance(modules, str):
        modules = (modules,)
    missing = None
    for name in modules:
        try:
            return importlib.import_module(name)
        except ModuleNotFoundError as error:
            # Only skip when it is THIS module (or its parent package) that is missing, not something it imports.
            if error.name and (name == error.name or name.startswith(error.name + '.')):
                missing = error
                continue
            raise
    raise missing


def notify(event, recipient, context=None):
    context = context or {}
    logger.info(
        "notify: event=%s recipient=%s context_keys=%s",
        event, getattr(recipient, 'username', recipient), list(context.keys()),
    )
    try:
        specs = []
        # Each feature's email builders, found by the start of the event name. Imported only when
        # that kind of event happens, so core never depends on an app that is not installed.
        for prefix, module in EMAIL_BUILDERS.items():
            if event.startswith(prefix):
                specs = _load_builder(module).emails_for(event, recipient, context)
                break

        results = []
        if specs:
            from .mailer import send_email
            for spec in specs:
                results.append(send_email(event=event, **spec))
        return results
    except Exception:
        logger.exception("notify failed for event %s (the workflow step itself is unaffected)", event)
        return []
