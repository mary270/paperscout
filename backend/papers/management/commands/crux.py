"""The paper at a glance.

    python manage.py crux 2611.17712       print it for any arXiv paper (nothing is saved)
    python manage.py crux --missing        make it for every saved paper that has none

Reads the paper's HTML version on arXiv when there is one (introduction, conclusion,
limitations, future work), otherwise the abstract. One model call per paper.
"""

from django.core.management.base import BaseCommand, CommandError

from agent import arxiv
from agent.crux import POINTS, CruxError, summarize
from papers import services
from papers.management.console import tolerate_unprintable_characters
from papers.models import Paper

LABELS = {
    'problem': 'Research problem',
    'research_gap': 'Research gap',
    'approach': 'What it does',
    'results': 'Results',
    'limitations': 'Limitations',
    'future_work': 'Future work',
}


class Command(BaseCommand):
    help = 'Show or make the paper at a glance: problem, gap, approach, results, future work.'

    def add_arguments(self, parser):
        parser.add_argument('papers', nargs='*', help='arXiv ids or links')
        parser.add_argument('--missing', action='store_true', help='Fill saved papers.')

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        if options['missing']:
            return self.fill_missing()
        if not options['papers']:
            raise CommandError('Give arXiv ids, or --missing.')
        for text in options['papers']:
            fetched = arxiv.run_tool(services.make_arxiv_client(), {'paper': text})
            if not fetched['ok']:
                self.stdout.write(self.style.ERROR(f'{text}: {fetched["error"]}'))
                continue
            paper = arxiv.Paper(**fetched['paper'])
            sections = services.make_fulltext().sections(paper.arxiv_id, paper.version)
            try:
                result = summarize(paper, sections, services.make_model())
            except CruxError as error:
                self.stdout.write(self.style.ERROR(f'{text}: {error}'))
                continue
            self.show(paper.title, result.crux.model_dump(), result.basis, sections)
            self.stdout.write(
                f'  {result.model}, {result.latency_ms / 1000:.1f} s, '
                f'{result.usage.input_tokens} in + {result.usage.output_tokens} out tokens\n'
            )

    def fill_missing(self):
        missing = Paper.objects.filter(crux__isnull=True)
        for paper in missing:
            services.add_crux(paper)
            state = paper.crux_basis or f'failed: {paper.crux_error}'
            self.stdout.write(f'  {paper.arxiv_id}  {state}')
        # Ask the database again: `missing` was loaded before the summaries were saved.
        left = Paper.objects.filter(crux__isnull=True).count()
        self.stdout.write(self.style.SUCCESS(f'{left} paper(s) still without one.'))

    def show(self, title, crux, basis, sections):
        self.stdout.write(self.style.MIGRATE_HEADING(title))
        if basis == 'full_text':
            titles = list(dict.fromkeys(sections.titles.values()))  # one section can fill two
            self.stdout.write(f'  Read: abstract + {", ".join(titles)}')
        else:
            self.stdout.write('  Read: abstract only (no HTML version on arXiv)')
        for name in POINTS:
            point = crux[name]
            text = point['text'] or 'Not stated in the paper.'
            self.stdout.write(f'  {LABELS[name]:<17} {text}  [{point["source"]}]')
