"""The ChromaDB library of saved papers.

    python manage.py library sync              add every saved paper, remove deleted ones
    python manage.py library search "text"     the most similar saved papers, with scores
    python manage.py library check 2611.13912  would this arXiv paper count as a duplicate?

The first use downloads the embedding model (about 80 MB).
"""

from django.core.management.base import BaseCommand, CommandError

from agent import arxiv
from agent.library import DUPLICATE_THRESHOLD, document_text
from papers import services
from papers.management.console import tolerate_unprintable_characters
from papers.models import Paper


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
            )
        self.stdout.write(
            self.style.SUCCESS(
                f'Library has {library.count()} paper(s): {len(saved)} added or updated, '
                f'{len(stale)} removed.'
            )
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
