"""Live check of the judge: python manage.py judge_paper 1505.04597

Fetches the paper, asks the model for a verdict against RESEARCH_TOPIC, and prints the
verdict with the provider, attempts and tokens. Uses real Groq tokens (about 1,000).
"""

import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.arxiv import ArxivClient, FileCache
from agent.judge import JudgeError, judge_paper
from llm import ChatProvider, ModelClient, providers_from_env
from papers.management.console import tolerate_unprintable_characters


class Command(BaseCommand):
    help = 'Judge one arXiv paper against the research topic and print the verdict.'

    def add_arguments(self, parser):
        parser.add_argument('papers', nargs='+', help='arXiv ids or links')
        parser.add_argument(
            '--provider',
            choices=['groq', 'ollama'],
            help='Use only this provider (default: LLM_PROVIDERS order, with failover).',
        )

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        model = self.model(options['provider'])
        arxiv_client = ArxivClient(cache=FileCache(settings.ARXIV_CACHE_DIR))
        self.stdout.write(f'Topic: {settings.RESEARCH_TOPIC}\n')

        failures = 0
        for text in options['papers']:
            try:
                result = judge_paper(
                    text, topic=settings.RESEARCH_TOPIC, model=model, arxiv_client=arxiv_client
                )
            except JudgeError as error:
                failures += 1
                self.stdout.write(self.style.ERROR(f'{text}: [{error.kind}] {error.message}\n'))
                continue
            self.show(result)

        if failures == len(options['papers']):
            raise CommandError('No paper was judged.')

    def model(self, only):
        """Every provider with failover, or just the one asked for (to compare models)."""
        try:
            if only is None:
                return ModelClient.from_env()
            (chosen,) = providers_from_env({**os.environ, 'LLM_PROVIDERS': only})
        except ValueError as error:
            raise CommandError(str(error)) from error
        if chosen.problem:
            raise CommandError(f'{only}: {chosen.problem}')
        return ChatProvider(chosen)

    def show(self, result):
        verdict = result.verdict
        style = self.style.SUCCESS if verdict.decision == 'keep' else self.style.WARNING
        self.stdout.write(
            style(f'{verdict.decision.upper()}  {verdict.score:.2f}  {result.paper.title}')
        )
        self.stdout.write(
            f'  {result.paper.arxiv_id}v{result.paper.version}  ({result.paper.primary_category})'
        )
        self.stdout.write(f'  Reason: {verdict.reason}')
        retries = [a.problem for a in result.attempts if a.problem]
        if retries:
            self.stdout.write(f'  Retried after: {retries[0].splitlines()[0]}')
        seconds = sum(a.latency_ms for a in result.attempts) / 1000
        self.stdout.write(
            f'  {result.provider} ({result.model}), {len(result.attempts)} attempt(s), '
            f'{seconds:.1f} s, {result.usage.input_tokens} in + {result.usage.output_tokens} '
            'out tokens\n'
        )
