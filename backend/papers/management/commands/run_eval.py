"""python manage.py run_eval [--phase correction|before|after] [--limit N] [--report]

Runs the eval (evals/runner.py) with the real agent on Groq only: no Ollama failover, so a
Groq rate limit cannot quietly swap in the small local model. The fallback model still
handles invalid verdicts. Results go to eval/results/groq.jsonl after every paper; run the
command again to resume. --report only prints and writes the results table.
"""

import json
import os
import re
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.judge import MODEL_UNAVAILABLE, JudgeError
from agent.loop import Tools, run_agent
from evals.runner import PHASES, Memory, Results, StopRun, changed, load_eval_set, metrics, run_eval
from llm import ChatProvider, providers_from_env
from papers import services
from papers.agent_log import log_step
from papers.management.console import tolerate_unprintable_characters
from papers.models import Topic

EVAL_DIR = Path(settings.BASE_DIR).parent / 'eval'
MAX_COOLDOWN_SECONDS = 30 * 60
MAX_COOLDOWNS = 6


class CoolDown(Exception):
    def __init__(self, seconds):
        super().__init__(seconds)
        self.seconds = seconds


def asked_wait(message):
    """The seconds in "Rate limit reached (asked to wait 338 s)", or None."""
    match = re.search(r'asked to wait (\d+) s', message)
    return float(match.group(1)) if match else None


def groq_only():
    (groq,) = providers_from_env({**os.environ, 'LLM_PROVIDERS': 'groq'})
    if groq.problem:
        raise CommandError(groq.problem)
    return ChatProvider(groq)


def real_memory():
    """An empty in-memory library and corrections memory with the REAL embedding model."""
    import chromadb
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    from agent.corrections import CorrectionMemory
    from agent.library import Library
    from papers.library import client_settings

    client = chromadb.EphemeralClient(settings=client_settings())
    embed = DefaultEmbeddingFunction()
    name = uuid.uuid4().hex[:10]
    return Memory(
        Library(client, embed, name=f'eval_papers_{name}'),
        CorrectionMemory(client, embed, name=f'eval_corrections_{name}'),
    )


class Command(BaseCommand):
    help = 'Run the eval: correction set, then held-out before and after corrections.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--phase',
            choices=PHASES,
            action='append',
            help='Run only these phases (default: all, in order).',
        )
        parser.add_argument('--limit', type=int, help='Judge at most N papers this time.')
        parser.add_argument('--report', action='store_true', help='Only print the results.')
        parser.add_argument('--results', type=Path, default=EVAL_DIR / 'results' / 'groq.jsonl')

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        eval_set = EVAL_DIR / 'eval_set.csv'
        if not eval_set.exists():
            raise CommandError('eval/eval_set.csv not found. Run: manage.py eval_split --all')
        papers = load_eval_set(eval_set)
        results = Results(options['results'])

        if not options['report']:
            model, fallback = groq_only(), services.make_fallback()
            arxiv_client = services.make_arxiv_client()
            topic = Topic.current_text

            def judge(arxiv_id, memory):
                # Groq's cool-downs (asked to wait a few minutes) are waited out, so the
                # eval can run unattended; a longer wait means the daily limit: stop.
                for _ in range(MAX_COOLDOWNS):
                    try:
                        return judge_once(arxiv_id, memory)
                    except CoolDown as wait:
                        self.stdout.write(f'  Groq asked to wait {wait.seconds:.0f} s; waiting.')
                        time.sleep(wait.seconds + 5)
                raise StopRun(f'still rate limited after {MAX_COOLDOWNS} waits')

            def judge_once(arxiv_id, memory):
                tools = Tools(
                    arxiv_client=arxiv_client,
                    library_store=memory.library,
                    corrections_store=memory.corrections,
                    read_topic=topic,
                )
                started = time.monotonic()
                try:
                    result = run_agent(
                        arxiv_id, model=model, tools=tools, fallback=fallback, on_step=log_step
                    )
                except JudgeError as error:
                    if error.kind == MODEL_UNAVAILABLE and 'Rate limit' in error.message:
                        seconds = asked_wait(error.message)
                        if seconds is not None and seconds <= MAX_COOLDOWN_SECONDS:
                            raise CoolDown(seconds) from error
                        raise StopRun(error.message) from error
                    return {
                        'error': error.message,
                        'latency_ms': round((time.monotonic() - started) * 1000),
                    }
                verdict = result.verdict
                usage = result.usage
                record = {
                    'title': result.paper.title if result.paper else '',
                    'abstract': result.paper.abstract if result.paper else '',
                    'path': result.path,
                    'tokens': usage.input_tokens + usage.output_tokens,
                    'latency_ms': result.latency_ms,
                    'rate_limit_wait_ms': result.rate_limit_wait_ms,
                    'fallback_used': result.fallback_used,
                    'model': result.model,
                }
                if result.outcome == 'duplicate':
                    record.update(error=f'judged a duplicate of {result.duplicate["arxiv_id"]}')
                else:
                    record.update(
                        decision=verdict.decision, score=verdict.score, reason=verdict.reason
                    )
                return record

            try:
                run_eval(
                    papers,
                    results,
                    judge=judge,
                    new_memory=real_memory,
                    phases=options['phase'] or PHASES,
                    report=self.stdout.write,
                    limit=options['limit'],
                )
            except StopRun as stop:
                self.stdout.write(
                    self.style.WARNING(
                        f"Stopped by Groq's limit: {stop}. Run the same command later to resume."
                    )
                )

        self.write_report(results)

    def write_report(self, results):
        summary = {phase: metrics(results.of(phase)) for phase in PHASES}
        summary['changed'] = changed(results.of('before'), results.of('after'))
        out = Path(results.path).with_name('summary.json')
        out.write_text(json.dumps(summary, indent=2), encoding='utf-8')

        self.stdout.write(self.style.MIGRATE_HEADING('\nResults ("keep" is the positive answer)'))
        self.stdout.write(
            f'{"phase":<11}{"papers":>7}{"prec":>7}{"recall":>8}{"F1":>7}{"acc":>7}'
            f'{"unclear":>9}{"tokens":>9}{"wait s":>8}'
        )
        for phase in PHASES:
            m = summary[phase]
            if not m['papers']:
                continue
            self.stdout.write(
                f'{phase:<11}{m["papers"]:>7}{m["precision"]:>7.2f}{m["recall"]:>8.2f}'
                f'{m["f1"]:>7.2f}{m["accuracy"]:>7.2f}{m["unclear_paths"]:>9}{m["tokens"]:>9}'
                f'{m["rate_limit_wait_seconds"]:>8.0f}'
                + (f'  ({m["errors"]} errors)' if m['errors'] else '')
            )
        for change in summary['changed']:
            self.stdout.write(
                f'  changed: {change["arxiv_id"]} label {change["label"]}: {change["before"]} -> '
                f'{change["after"]} ({"now right" if change["now_right"] else "now wrong"})'
            )
        self.stdout.write(f'Written to {out}')
