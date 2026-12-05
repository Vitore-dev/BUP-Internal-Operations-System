"""
One-time move of Study Bond files from the public media folder to private storage.

Before the fix, Study Bond attachments and payment receipts were saved under MEDIA_ROOT, the public
/media/ folder. They now live under PRIVATE_MEDIA_ROOT and are only handed out by a view that checks
who is asking. Files already saved are still in the old place, so the application cannot find them
until they are moved. Each file keeps the same relative name, so the database needs no change.

    python manage.py move_files_to_private --dry-run     # list what would move
    python manage.py move_files_to_private               # move it

Safe to run twice: a file already in private storage is left alone.
"""
import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from employee_services.models import StudyBondApplication, StudyBondAttachment


class Command(BaseCommand):
    help = "Move existing Study Bond attachments and receipts out of the public media folder."

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Only list what would move.")

    def handle(self, *args, **options):
        dry = options['dry_run']
        public_root = Path(settings.MEDIA_ROOT)
        private_root = Path(settings.PRIVATE_MEDIA_ROOT)

        names = [a.file.name for a in StudyBondAttachment.objects.exclude(file='')]
        names += [s.payment_receipt.name for s in StudyBondApplication.objects.exclude(payment_receipt='')
                  if s.payment_receipt]

        moved = already = missing = 0
        for name in names:
            source, target = public_root / name, private_root / name
            if target.exists():
                already += 1
            elif source.exists():
                self.stdout.write(f"{'would move' if dry else 'moving'}: {name}")
                if not dry:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(source), str(target))
                moved += 1
            else:
                missing += 1
                self.stdout.write(self.style.WARNING(f"not found anywhere: {name}"))

        verb = 'would be moved' if dry else 'moved'
        self.stdout.write(self.style.SUCCESS(
            f"{moved} {verb}, {already} already private, {missing} not found."))
