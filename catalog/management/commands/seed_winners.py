from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand
from django.db import transaction

from catalog.models import Winner
from catalog.winners import winner_photo


class Command(BaseCommand):
    help = "Import the three existing website winners once, without replacing admin edits."

    @transaction.atomic
    def handle(self, *args, **options):
        if Winner.objects.exists():
            self.stdout.write("Winners already configured; kept existing records.")
            return
        root = Path(__file__).resolve().parents[2] / "seed_images"
        records = [
            ("achuth-sanker", "Achuth Sanker", "A proud moment. A new chapter."),
            ("kiran", "Kiran", "Practice, patience, and progress."),
            ("revathy", "Revathy", "The next journey starts here."),
        ]
        for filename, name, caption in reversed(records):
            photo = SimpleUploadedFile(filename + ".jpeg", (root / (filename + ".jpeg")).read_bytes())
            Winner.objects.create(name=name, caption=caption, photo_data=winner_photo(photo))
        self.stdout.write(self.style.SUCCESS("Imported the three existing website winners."))
