import subprocess

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Generate the git contributors file'

    def handle(self, *args, **options):
        output = subprocess.run(
            ["git", "-C", str(settings.BASE_DIR), "shortlog", "-sn", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout
        lines = []
        for line in output.splitlines():
            count, name = line.strip().split("\t", 1)
            lines.append("{} ({})".format(name, count))
        (settings.BASE_DIR / "contributors.txt").write_text("\n".join(lines) + "\n")
        self.stdout.write("\n".join(lines))
