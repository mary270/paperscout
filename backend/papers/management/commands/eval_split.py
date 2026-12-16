"""python manage.py eval_split

Reads the labelled eval/candidates.csv and writes eval/eval_set.csv: 50 papers, 20 in the
correction set (8 relevant) and 30 in the held-out set (12 relevant).
"""

from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from evals.split import (
    DEFAULT_SEED,
    SplitError,
    count,
    label_of,
    make_split,
    proportional_split,
    read_labelled,
    write_split,
)

EVAL_DIR = Path(settings.BASE_DIR).parent / 'eval'


class Command(BaseCommand):
    help = 'Pick the 50 eval papers from the labelled candidates and split them.'

    def add_arguments(self, parser):
        parser.add_argument('--labels', type=Path, default=EVAL_DIR / 'candidates.csv')
        parser.add_argument('--out', type=Path, default=EVAL_DIR / 'eval_set.csv')
        parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
        parser.add_argument(
            '--all',
            action='store_true',
            help='Use every labelled paper, 40%% of each answer in the correction set.',
        )

    def handle(self, *args, **options):
        path = options['labels']
        if not path.exists():
            raise CommandError(f'{path} not found. Run: python manage.py eval_candidates')
        rows = read_labelled(path)
        counts = count(rows)
        self.stdout.write(
            f'{path.name}: {counts.relevant} yes, {counts.not_relevant} no, '
            f'{counts.unlabelled} not labelled yet.'
        )
        try:
            if options['all']:
                split = proportional_split(rows, seed=options['seed'])
            else:
                split = make_split(rows, seed=options['seed'])
        except SplitError as error:
            raise CommandError(str(error)) from error

        write_split(split, options['out'])
        table = Counter((row['split'], label_of(row)) for row in split)
        for name in ('correction', 'held_out'):
            yes, no = table[(name, True)], table[(name, False)]
            self.stdout.write(f'  {name:<11} {yes + no:>2} papers: {yes:>2} relevant, {no:>2} not')
        self.stdout.write(self.style.SUCCESS(f'Written to {options["out"]}'))
