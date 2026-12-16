"""Live check of the fetch_arxiv tool: python manage.py fetch_paper 1505.04597

Fetches one paper from arXiv (or the cache) and prints what the judge will see.
"""

import json
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.arxiv import ArxivClient, FileCache, run_tool
from papers.management.console import tolerate_unprintable_characters


class Command(BaseCommand):
    help = 'Fetch one paper from arXiv by id or link and print it.'

    def add_arguments(self, parser):
        parser.add_argument('paper', help='An arXiv id or link, for example 1505.04597')
        parser.add_argument('--json', action='store_true', help='Print the raw tool result.')
        parser.add_argument('--no-cache', action='store_true', help='Always ask arXiv.')

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        cache = None if options['no_cache'] else FileCache(settings.ARXIV_CACHE_DIR)
        client = ArxivClient(cache=cache)
        started = time.monotonic()
        result = run_tool(client, {'paper': options['paper']})
        seconds = time.monotonic() - started

        if options['json']:
            self.stdout.write(json.dumps(result, indent=2, ensure_ascii=False))
        if not result['ok']:
            raise CommandError(f'[{result["kind"]}] {result["error"]}')
        if options['json']:
            return

        paper = result['paper']
        source = 'cache' if result['cached'] else 'arXiv'
        authors = ', '.join(paper['authors'][:5]) + (' et al.' if len(paper['authors']) > 5 else '')
        self.stdout.write(self.style.SUCCESS(f'{paper["title"]}'))
        self.stdout.write(f'{paper["arxiv_id"]}v{paper["version"]}  ({paper["primary_category"]})')
        self.stdout.write(f'{authors}')
        self.stdout.write(f'Published {paper["published"][:10]}, {paper["abs_url"]}')
        self.stdout.write('')
        # Plain "..." because a Windows console may not show the ellipsis character.
        self.stdout.write(paper['abstract'][:600] + ('...' if len(paper['abstract']) > 600 else ''))
        self.stdout.write('')
        self.stdout.write(f'From {source} in {seconds:.1f} s.')
