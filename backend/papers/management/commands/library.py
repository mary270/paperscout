"""The ChromaDB library of saved papers.

    python manage.py library sync              add every saved paper, remove deleted ones
    python manage.py library search "text"     the most similar saved papers, with scores
    python manage.py library check 2611.13912  would this arXiv paper count as a duplicate?
    python manage.py library corrections "text"  past corrections on similar papers
    python manage.py library compare 2611.11793    a paper against the kept and skipped ones

The first use downloads the embedding model (about 80 MB).
"""

from django.core.management.base import BaseCommand, CommandError

from agent import arxiv
from agent import compare as compare_tool
from agent.library import DUPLICATE_THRESHOLD, document_text
from papers import services
from papers.management.console import tolerate_unprintable_characters
from papers.models import Correction, Paper


class Command(BaseCommand):
    help = 'Sync or search the ChromaDB library of saved papers.'

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest='action', required=True)
        actions.add_parser('sync', help='Make the library match the saved papers.')
        search = actions.add_parser('search', help='Search the library by meaning.')
        search.add_argument('text')
        search.add_argument('-n', type=int, default=5)
        check = actions.add_parser('check', help='Check one arXiv paper against the library.')
        check.add_argument('paper', help='An arXiv id or link')
        corrections = actions.add_parser('corrections', help='Search past corrections.')
        corrections.add_argument('text')
        compare = actions.add_parser('compare', help='Compare a paper with saved ones.')
        compare.add_argument('paper', help='An arXiv id or link')

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        library = services.make_library()
        # Prefixed: BaseCommand already has a check() method (Django's system checks).
        getattr(self, f'run_{options["action"]}')(library, options)

    def run_sync(self, library, options):
        saved = {paper.arxiv_id: paper for paper in Paper.objects.prefetch_related('verdicts')}
        stale = library.ids() - set(saved)
        for arxiv_id in stale:
            library.remove(arxiv_id)
        for paper in saved.values():
            verdict = paper.latest_verdict
            library.add(
                arxiv_id=paper.arxiv_id,
                title=paper.title,
                abstract=paper.abstract,
                decision=verdict.decision if verdict else '',
                reason=verdict.reason if verdict else '',
            )
        self.stdout.write(
            self.style.SUCCESS(
                f'Library has {library.count()} paper(s): {len(saved)} added or updated, '
                f'{len(stale)} removed.'
            )
        )
        self.sync_corrections()

    def sync_corrections(self):
        memory = services.make_corrections()
        saved = {
            str(c.id): c for c in Correction.objects.select_related('paper', 'verdict', 'corrected')
        }
        stale = memory.ids() - set(saved)
        for correction_id in stale:
            memory.remove(correction_id)
        for correction in saved.values():
            model_verdict = correction.paper.latest_model_verdict
            services.remember_correction(
                correction, model_said=model_verdict.decision if model_verdict else ''
            )
        self.stdout.write(
            self.style.SUCCESS(
                f'Corrections memory has {memory.count()} correction(s): '
                f'{len(saved)} added or updated, {len(stale)} removed.'
            )
        )

    def run_compare(self, library, options):
        fetched = arxiv.run_tool(services.make_arxiv_client(), {'paper': options['paper']})
        if not fetched['ok']:
            raise CommandError(fetched['error'])
        paper = fetched['paper']
        result = compare_tool.run_tool(
            library,
            {
                'text': document_text(paper['title'], paper['abstract']),
                'arxiv_id': paper['arxiv_id'],
            },
        )
        if not result['ok']:
            raise CommandError(result['error'])
        self.stdout.write(f'{paper["arxiv_id"]}: {paper["title"]}')
        self.stdout.write(f'Closest kept papers ({result["kept_total"]} kept in total):')
        for found in result['kept']:
            self.stdout.write(f'  {found["similarity"]:.3f}  {found["title"][:70]}')
            self.stdout.write(f'         why kept: {found["reason"][:110]}')
        self.stdout.write('Closest skipped papers:')
        for found in result['skipped']:
            self.stdout.write(f'  {found["similarity"]:.3f}  {found["title"][:70]}')

    def run_corrections(self, library, options):
        matches = services.make_corrections().search(options['text'])
        if not matches:
            self.stdout.write('No corrections yet. Mark a verdict as wrong on the page first.')
        for match in matches:
            note = f'  "{match.note}"' if match.note else ''
            self.stdout.write(
                f'  {match.similarity:.3f}  {match.arxiv_id:<12} model {match.model_said:<4} '
                f'-> you {match.user_said:<4}  {match.title[:55]}{note}'
            )

    def run_search(self, library, options):
        matches = library.search(options['text'], n_results=options['n'])
        if not matches:
            self.stdout.write('The library is empty. Run: python manage.py library sync')
        for match in matches:
            self.show(match)

    def run_check(self, library, options):
        fetched = arxiv.run_tool(services.make_arxiv_client(), {'paper': options['paper']})
        if not fetched['ok']:
            raise CommandError(fetched['error'])
        paper = fetched['paper']
        self.stdout.write(f'{paper["arxiv_id"]}: {paper["title"]}')
        duplicate = library.find_duplicate(
            arxiv_id=paper['arxiv_id'], title=paper['title'], abstract=paper['abstract']
        )
        matches = library.search(
            document_text(paper['title'], paper['abstract']), exclude=paper['arxiv_id']
        )
        for match in matches:
            self.show(match)
        if duplicate:
            self.stdout.write(self.style.WARNING(f'Duplicate of {duplicate.arxiv_id}.'))
        else:
            self.stdout.write(f'Not a duplicate (threshold {DUPLICATE_THRESHOLD}).')

    def show(self, match):
        flag = '  DUPLICATE' if match.is_duplicate else ''
        self.stdout.write(
            f'  {match.similarity:.3f}  {match.arxiv_id:<12} {match.decision:<4}  '
            f'{match.title[:70]}{flag}'
        )
