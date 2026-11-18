"""Live check of each model provider: python manage.py check_models

Sends one tiny prompt to every provider in LLM_PROVIDERS and prints what came back, so a
missing key, a stopped Ollama or a model that is not pulled shows up before the judge
needs it. Use --failover to send one request through ModelClient and see which provider
answered it.
"""

import time

from django.core.management.base import BaseCommand, CommandError

from llm import ChatProvider, ModelClient, ModelError, providers_from_env

PROMPT = [{'role': 'user', 'content': 'Reply with exactly one word: ready'}]
# gpt-oss reasons before it answers, and the reasoning counts toward max_tokens.
MAX_TOKENS = 300


class Command(BaseCommand):
    help = 'Send one short prompt to each model provider and report the result.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--failover',
            action='store_true',
            help='Also send one request through ModelClient and show which provider answered.',
        )

    def handle(self, *args, **options):
        try:
            all_settings = providers_from_env()
        except ValueError as error:
            raise CommandError(str(error)) from error

        working = 0
        for settings in all_settings:
            label = f'{settings.name} ({settings.model})'
            if settings.problem:
                self.stdout.write(self.style.WARNING(f'SKIP  {label}: {settings.problem}'))
                continue
            try:
                result = ChatProvider(settings).chat(PROMPT, max_tokens=MAX_TOKENS)
            except ModelError as error:
                self.stdout.write(
                    self.style.ERROR(f'FAIL  {label}: [{error.kind}] {error.message}')
                )
                continue
            working += 1
            self.stdout.write(
                self.style.SUCCESS(
                    f'OK    {label}: "{result.text.strip()[:60]}" in {result.latency_ms} ms, '
                    f'{result.usage.input_tokens} in + {result.usage.output_tokens} out tokens'
                )
            )

        if options['failover']:
            self.check_failover()

        if not working:
            raise CommandError('No provider answered. Fix the problems above.')
        self.stdout.write(f'{working} of {len(all_settings)} provider(s) working.')

    def check_failover(self):
        try:
            client = ModelClient.from_env()
            started = time.monotonic()
            result = client.chat(PROMPT, max_tokens=MAX_TOKENS)
        except (ValueError, ModelError) as error:
            self.stdout.write(self.style.ERROR(f'FAILOVER: no provider answered. {error}'))
            return
        seconds = time.monotonic() - started
        skipped = ', '.join(f'{e.provider} [{e.kind}]' for e in result.failed_over_from)
        note = f' after skipping {skipped}' if skipped else ' (first choice)'
        self.stdout.write(f'FAILOVER: answered by {result.provider}{note} in {seconds:.1f} s.')
