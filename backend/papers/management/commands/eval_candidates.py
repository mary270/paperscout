"""python manage.py eval_candidates

Collects recent arXiv papers (September to November 2026 by default) into
eval/candidates.csv for labelling by hand. Makes 5 arXiv searches, 3 seconds apart.
"""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.arxiv import ArxivClient, ArxivError
from evals.candidates import DEFAULT_END, DEFAULT_START, collect, write_csv
from papers.management.console import tolerate_unprintable_characters

DEFAULT_OUT = Path(settings.BASE_DIR).parent / 'eval' / 'candidates.csv'


class Command(BaseCommand):
    help = 'Collect candidate eval papers from arXiv into a CSV for labelling.'

    def add_arguments(self, parser):
        parser.add_argument('--out', type=Path, default=DEFAULT_OUT)
        parser.add_argument('--start', default=DEFAULT_START, help='YYYYMMDDHHMM')
        parser.add_argument('--end', default=DEFAULT_END, help='YYYYMMDDHHMM')
        parser.add_argument(
            '--force', action='store_true', help='Overwrite an existing file (and its labels).'
        )

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        out = options['out']
        if out.exists() and not options['force']:
            raise CommandError(
                f'{out} exists and may hold your labels. Use --force to overwrite it.'
            )

        def report(group, found, added):
            self.stdout.write(f'  {group.name:<15} {found:>3} found, {added:>3} new   {group.why}')

        self.stdout.write(f'Searching arXiv, {options["start"]} to {options["end"]}:')
        try:
            rows = collect(
                ArxivClient(), start=options['start'], end=options['end'], on_group=report
            )
        except ArxivError as error:
            raise CommandError(error.message) from error
        write_csv(rows, out)
        self.stdout.write(self.style.SUCCESS(f'{len(rows)} candidates written to {out}'))
