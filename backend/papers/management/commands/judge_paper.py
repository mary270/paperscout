"""Live check of the agent: python manage.py judge_paper 2611.11793

Runs the agent loop on each paper with the real tools (arXiv, the library, the corrections
memory and the topic) and prints the path it took, every step and the verdict. It does
not save anything, so it can be run on any paper. Uses real Groq tokens: several model
calls per paper.
"""

import json
import os

from django.core.management.base import BaseCommand, CommandError

from agent.judge import JudgeError
from agent.loop import run_agent
from llm import ChatProvider, ModelClient, providers_from_env
from papers import services
from papers.agent_log import log_step
from papers.management.console import tolerate_unprintable_characters
from papers.models import Topic


class Command(BaseCommand):
    help = 'Run the agent on arXiv papers and print each path, step and verdict.'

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
        tools = services.make_tools()
        fallback = services.make_fallback()
        self.stdout.write(f'Topic: {Topic.current_text()}\n')

        failures = 0
        for text in options['papers']:
            try:
                result = run_agent(
                    text, model=model, tools=tools, fallback=fallback, on_step=log_step
                )
            except JudgeError as error:
                failures += 1
                self.stdout.write(self.style.ERROR(f'{text}: [{error.kind}] {error.message}\n'))
                continue
            self.show(text, result)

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

    def show(self, text, result):
        title = result.paper.title if result.paper else text
        self.stdout.write(self.style.MIGRATE_HEADING(f'{title}'))
        self.stdout.write(f'  path: {result.path}')
        for number, step in enumerate(result.tool_steps, 1):
            self.stdout.write(f'  {number}. {step.name}{describe(step)}')
        if result.outcome == 'duplicate':
            dup = result.duplicate
            self.stdout.write(
                self.style.WARNING(
                    f'  DUPLICATE of {dup["arxiv_id"]} (similarity {dup["similarity"]:.3f}); '
                    'not judged again'
                )
            )
        else:
            verdict = result.verdict
            style = self.style.SUCCESS if verdict.decision == 'keep' else self.style.WARNING
            self.stdout.write(style(f'  {verdict.decision.upper()}  {verdict.score:.2f}'))
            self.stdout.write(f'  Reason: {verdict.reason}')
        usage = result.usage
        self.stdout.write(
            f'  {len(result.model_steps)} model calls ({result.provider} {result.model}), '
            f'{result.latency_ms / 1000:.1f} s ({result.rate_limit_wait_ms / 1000:.1f} s of it '
            f'waiting for the rate limit), {usage.input_tokens} in + '
            f'{usage.output_tokens} out tokens'
            + (', fallback model used' if result.fallback_used else '')
            + '\n'
        )


def describe(step):
    """A one-line summary of what a tool call did."""
    if step.blocked:
        return f'  BLOCKED: {step.blocked}'
    result = step.result if isinstance(step.result, dict) else {}
    if step.name == 'give_verdict':
        if result.get('invalid'):
            return f'  INVALID: {result["error"].splitlines()[-1]}'
        verdict = result.get('verdict', {})
        return f'  {verdict.get("decision")} {verdict.get("score")}  (accepted)'
    if not result.get('ok'):
        return f'  error: {result.get("error", "")[:90]}'
    if step.name == 'fetch_arxiv':
        return f'  -> {result["paper"]["title"][:60]}'
    if step.name == 'search_library':
        best = result['matches'][0] if result['matches'] else None
        return f'  -> closest {best["similarity"]:.3f}' if best else '  -> library empty'
    if step.name == 'find_similar_corrections':
        found = result['corrections']
        return f'  -> {len(found)} correction(s)' + (
            f', closest {found[0]["similarity"]:.3f}' if found else ''
        )
    if step.name == 'compare_with_saved':
        kept = result['kept']
        return f'  -> {result["kept_total"]} kept' + (
            f', closest kept {kept[0]["similarity"]:.3f}' if kept else ''
        )
    return '  -> ' + json.dumps(result)[:80]
