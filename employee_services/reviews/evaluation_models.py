"""
The Performance Evaluation form: a second kind of form that reuses the review module's approach.

HR opens a round and lists who is supervised by whom. Each supervisor gets one private link (no sign-in,
because some supervisors are PIs without a BUP account) and fills in one evaluation per person. The
finished form waits for HR, and only when HR releases it does the employee receive the PDF.
"""

import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

__all__ = ['EvaluationRound', 'Evaluation', 'EvaluationSubmission', 'EvaluationEvent', 'EvaluationAccess']


def new_round_code():
    """The secret part of a round's shared link. Random, so a link cannot be guessed from the round's number."""
    return secrets.token_urlsafe(9)


class EvaluationRound(models.Model):
    """One round of evaluations that HR opens, for example "Performance Evaluation, H2 2026"."""
    name = models.CharField(max_length=200)
    deadline = models.DateField(null=True, blank=True)
    is_open = models.BooleanField(default=True)
    code = models.CharField(max_length=32, default=new_round_code, db_index=True,
                            help_text="The secret part of the one link HR sends to every supervisor")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='evaluation_rounds_created')
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class Evaluation(models.Model):
    """One employee's evaluation, filled in by their supervisor."""

    class Status(models.TextChoices):
        WITH_SUPERVISOR = 'WITH_SUPERVISOR', 'With the supervisor'
        WAITING_HR = 'WAITING_HR', 'Waiting for HR'
        RELEASED = 'RELEASED', 'Released to the employee'
        CLOSED = 'CLOSED', 'Closed by HR'

    class PreviousGoals(models.TextChoices):
        MET = 'MET', 'Met or exceeded'
        PARTIAL = 'PARTIAL', 'Partially met'
        NOT_MET = 'NOT_MET', 'Did not meet'

    round = models.ForeignKey(EvaluationRound, on_delete=models.CASCADE, related_name='evaluations')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.WITH_SUPERVISOR)

    # who
    employee_first_name = models.CharField(max_length=100)
    employee_last_name = models.CharField(max_length=100)
    employee_email = models.EmailField(max_length=254)
    employee_job_title = models.CharField(max_length=200, blank=True)
    supervisor_first_name = models.CharField(max_length=100)
    supervisor_last_name = models.CharField(max_length=100)
    supervisor_email = models.EmailField(max_length=254)
    supervisor_job_title = models.CharField(max_length=200, blank=True)
    supervisor_department = models.CharField(max_length=100, blank=True)

    # the form
    evaluation_date = models.DateField(null=True, blank=True)
    overall_rating = models.PositiveSmallIntegerField(null=True, blank=True)
    previous_goals = models.CharField(max_length=10, choices=PreviousGoals.choices, blank=True)
    comments = models.TextField(blank=True)
    upcoming_goals = models.TextField(blank=True)
    excelled = models.TextField(blank=True)
    can_improve = models.TextField(blank=True)

    # the supervisor's signature on the latest submission
    signed_name = models.CharField(max_length=200, blank=True)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_ip = models.GenericIPAddressField(null=True, blank=True)

    # where it is
    invited_at = models.DateTimeField(null=True, blank=True, help_text="When the supervisor was first emailed their link")
    status_changed_at = models.DateTimeField(default=timezone.now)
    last_reminded_at = models.DateTimeField(null=True, blank=True)
    return_note = models.TextField(blank=True)
    return_from = models.CharField(max_length=10, blank=True)
    release_count = models.PositiveSmallIntegerField(default=0, help_text="How many times HR has released it to the employee")
    released_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['employee_last_name', 'employee_first_name']

    def __str__(self):
        return f"{self.round} - {self.employee_name}"

    @property
    def employee_name(self):
        return f"{self.employee_first_name} {self.employee_last_name}".strip()

    @property
    def supervisor_name(self):
        return f"{self.supervisor_first_name} {self.supervisor_last_name}".strip()

    @property
    def is_locked(self):
        return self.status != self.Status.WITH_SUPERVISOR


class EvaluationSubmission(models.Model):
    """
    A frozen copy of the form each time the supervisor submits it, so a corrected copy never
    overwrites the history: HR can always see exactly what each version said and who signed it.
    """
    evaluation = models.ForeignKey(Evaluation, on_delete=models.CASCADE, related_name='submissions')
    number = models.PositiveSmallIntegerField()
    content = models.JSONField(default=dict)
    signed_name = models.CharField(max_length=200)
    signed_ip = models.GenericIPAddressField(null=True, blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['number']
        unique_together = ('evaluation', 'number')


class EvaluationEvent(models.Model):
    """The history of an evaluation: every step, who took it, and when."""
    evaluation = models.ForeignKey(Evaluation, on_delete=models.CASCADE, related_name='events')
    at = models.DateTimeField(default=timezone.now)
    actor = models.CharField(max_length=254, blank=True)
    action = models.CharField(max_length=40)
    note = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ['at', 'id']


class EvaluationAccess(models.Model):
    """
    A supervisor's private link for one round. It opens the list of that supervisor's own staff and
    nobody else's. Only a hash of the secret is stored. It stops working when it expires, is replaced
    or revoked.
    """
    round = models.ForeignKey(EvaluationRound, on_delete=models.CASCADE, related_name='access_links')
    email = models.CharField(max_length=254)
    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
