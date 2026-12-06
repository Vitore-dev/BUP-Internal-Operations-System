from django.core.management.base import BaseCommand

from employee_services.reviews.evaluation_workflow import send_reminders as send_evaluation_reminders
from employee_services.reviews.reminders import send_reminders


class Command(BaseCommand):
    help = "Email a reminder to everyone holding a review or a performance evaluation that has sat untouched for a few days. Schedule it to run once a day."

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=5, help="Remind after this many days without activity (default 5)")

    def handle(self, *args, **options):
        sent = send_reminders(days=options['days'])
        self.stdout.write(self.style.SUCCESS(f"{sent} review reminder(s) sent."))
        sent = send_evaluation_reminders(days=options['days'])
        self.stdout.write(self.style.SUCCESS(f"{sent} performance evaluation reminder(s) sent."))
