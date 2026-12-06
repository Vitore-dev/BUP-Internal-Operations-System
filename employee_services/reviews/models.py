import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from .constants import RATINGS

__all__ = ['ReviewCycle', 'Review', 'ReviewObjective', 'ReviewCompetency', 'ReviewSignature', 'ReviewEvent', 'ReviewAccess',
           'EvaluationRound', 'Evaluation', 'EvaluationSubmission', 'EvaluationEvent', 'EvaluationAccess']


def new_cycle_code():
    """The secret part of a round's shared link. Random, so a link cannot be guessed from the round's number."""
    return secrets.token_urlsafe(9)


class ReviewCycle(models.Model):
    """One round of reviews that HR starts, for example "Mid-Year Review 2026"."""

    class Kind(models.TextChoices):
        MID_YEAR = 'MID_YEAR', 'Mid-Year Review'
        END_YEAR = 'END_YEAR', 'End-of-Year Review'

    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.MID_YEAR)
    deadline = models.DateField(null=True, blank=True)
    code = models.CharField(max_length=32, unique=True, default=new_cycle_code,
                            help_text="The secret part of the link HR sends to everyone")
    is_open = models.BooleanField(default=True, help_text="While open, anyone who signs in with the link can start their review")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='review_cycles_created',
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class Review(models.Model):
    """One employee's review in one cycle, from the moment HR sends it to the moment it is signed."""

    class Status(models.TextChoices):
        WITH_EMPLOYEE = 'WITH_EMPLOYEE', 'With the employee'
        WITH_SUPERVISOR = 'WITH_SUPERVISOR', 'With the supervisor'
        AWAITING_EMPLOYEE_SIGN = 'AWAITING_EMPLOYEE_SIGN', 'Waiting for the employee to sign'
        AWAITING_SUPERVISOR_SIGN = 'AWAITING_SUPERVISOR_SIGN', 'Waiting for the supervisor to sign'
        AWAITING_PI_INVITE = 'AWAITING_PI_INVITE', 'Waiting for the supervisor to invite the PI'
        AWAITING_PI_SIGN = 'AWAITING_PI_SIGN', 'Waiting for the PI to sign'
        COMPLETE = 'COMPLETE', 'Complete'
        PI_DECLINED = 'PI_DECLINED', 'The PI did not sign'
        CLOSED = 'CLOSED', 'Closed by HR'

    cycle = models.ForeignKey(ReviewCycle, on_delete=models.CASCADE, related_name='reviews')
    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='reviews')
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.WITH_EMPLOYEE)

    # Employee Details
    department = models.CharField(max_length=100, blank=True)
    job_title = models.CharField(max_length=200, blank=True)
    review_date = models.DateField(null=True, blank=True, help_text="Date of the Mid-Year Review meeting")
    supervisor_name = models.CharField(max_length=200, blank=True)
    supervisor_job_title = models.CharField(max_length=200, blank=True)
    supervisor_email = models.EmailField(blank=True)
    pi_name = models.CharField(max_length=200, blank=True)
    pi_email = models.EmailField(blank=True)

    # Part II (the supervisor's)
    overall_rating = models.CharField(max_length=30, blank=True, choices=[(k, label) for k, label, _ in RATINGS])
    development_needs = models.TextField(blank=True)
    general_comments = models.TextField(blank=True)

    # Written by the employee when signing
    employee_comment = models.TextField(blank=True)

    # Latest "please change this" note, and who wrote it (SUPERVISOR or EMPLOYEE)
    return_note = models.TextField(blank=True)
    return_from = models.CharField(max_length=12, blank=True)

    created_at = models.DateTimeField(default=timezone.now)
    status_changed_at = models.DateTimeField(default=timezone.now)
    last_reminded_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('cycle', 'employee')
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.cycle} - {self.employee_name}"

    @property
    def employee_name(self):
        return self.employee.get_full_name() or self.employee.username

    @property
    def is_finished(self):
        return self.status in (self.Status.COMPLETE, self.Status.CLOSED)

    def holder(self):
        """Who has to act next: 'employee', 'supervisor', 'pi', or None when nobody does."""
        S = self.Status
        if self.status in (S.WITH_EMPLOYEE, S.AWAITING_EMPLOYEE_SIGN):
            return 'employee'
        if self.status in (S.WITH_SUPERVISOR, S.AWAITING_SUPERVISOR_SIGN, S.AWAITING_PI_INVITE):
            return 'supervisor'
        if self.status == S.AWAITING_PI_SIGN:
            return 'pi'
        return None


class ReviewObjective(models.Model):
    """One row of Part I: an objective (column A) and progress against it (column B)."""
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name='objectives')
    position = models.PositiveSmallIntegerField()
    objective = models.TextField(blank=True)
    progress = models.TextField(blank=True)

    class Meta:
        ordering = ['position']
        unique_together = ('review', 'position')


class ReviewCompetency(models.Model):
    """One row of Part II's competency table."""
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name='competencies')
    position = models.PositiveSmallIntegerField()
    key = models.CharField(max_length=40)
    label = models.CharField(max_length=100)
    comment = models.TextField(blank=True)

    class Meta:
        ordering = ['position']
        unique_together = ('review', 'key')


class ReviewSignature(models.Model):
    """An electronic signature: the name the person typed, when, and from which address."""

    class Role(models.TextChoices):
        EMPLOYEE = 'EMPLOYEE', 'Employee'
        SUPERVISOR = 'SUPERVISOR', 'Supervisor'
        PI = 'PI', 'PI'

    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name='signatures')
    role = models.CharField(max_length=12, choices=Role.choices)
    typed_name = models.CharField(max_length=200)
    email = models.CharField(max_length=254, blank=True)
    signed_at = models.DateTimeField(default=timezone.now)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ['signed_at']
        unique_together = ('review', 'role')


class ReviewEvent(models.Model):
    """The history of a review: every step, who took it, and when."""
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name='events')
    at = models.DateTimeField(default=timezone.now)
    actor = models.CharField(max_length=254, blank=True)
    action = models.CharField(max_length=40)
    note = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ['at', 'id']


class ReviewAccess(models.Model):
    """
    A link for someone who does not sign in (the supervisor, the PI). Only a hash of the secret is
    stored. Unlike a Study Bond link it works for several visits, because a review is edited over
    time, and it stops working when it expires, is replaced, or the review moves on.
    """

    class Role(models.TextChoices):
        SUPERVISOR = 'SUPERVISOR', 'Supervisor'
        PI = 'PI', 'PI'

    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name='access_links')
    role = models.CharField(max_length=12, choices=Role.choices)
    email = models.CharField(max_length=254)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

# The Performance Evaluation tables live in their own file; importing them here keeps Django's model loading and migrations working.
from .evaluation_models import *  # noqa: E402,F401,F403
