"""python manage.py run_eval [--pilot] [--phase correction|before|after] [--limit N] [--report]

Runs the eval (evals/runner.py) with the real agent on Groq only: no Ollama failover, so a
Groq rate limit cannot quietly swap in the small local model. The fallback model still
handles invalid verdicts. Results go to eval/results/groq.jsonl after every paper; run the
command again to resume. --report only prints and writes the results table.
"""

import json
import os
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.judge import FETCH_FAILED, MODEL_UNAVAILABLE, JudgeError
from agent.loop import Tools, run_agent
from evals.runner import (
    PHASES,
    Memory,
    Results,
    StopRun,
    changed,
    load_eval_set,
    metrics,
    pilot,
    run_eval,
)
from llm import ChatProvider, providers_from_env
from papers import services
from papers.agent_log import log_step
from papers.management.console import tolerate_unprintable_characters
from papers.models import Topic

EVAL_DIR = Path(settings.BASE_DIR).parent / 'eval'
# Groq's free tier asks for waits of a few minutes once its per-minute token budget is
# used up. The eval waits inside the request (no restart of the paper, no wasted tokens);
# a longer wait means the daily limit, so the run stops and resumes later.
EVAL_MAX_WAIT_SECONDS = 15 * 60
EVAL_MAX_RETRIES = 8


def groq_only():
    (groq,) = providers_from_env({**os.environ, 'LLM_PROVIDERS': 'groq'})
    if groq.problem:
        raise CommandError(groq.problem)
    return ChatProvider(groq, max_wait_seconds=EVAL_MAX_WAIT_SECONDS, max_retries=EVAL_MAX_RETRIES)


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
        parser.add_argument(
            '--pilot',
            action='store_true',
            help='The small eval: the first 10 correction papers and 10 held-out (5 yes, 5 no).',
        )
        parser.add_argument('--results', type=Path, default=EVAL_DIR / 'results' / 'groq.jsonl')

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        eval_set = EVAL_DIR / 'eval_set.csv'
        if not eval_set.exists():
            raise CommandError('eval/eval_set.csv not found. Run: manage.py eval_split --all')
        papers = load_eval_set(eval_set)
        if options['pilot']:
            papers = pilot(papers)
        results = Results(options['results'])

        if not options['report']:
            model, fallback = groq_only(), services.make_fallback()
            arxiv_client = services.make_arxiv_client()
            topic = Topic.current_text

            def judge(arxiv_id, memory):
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
                    # Groq's daily limit, no internet, or arXiv down: nothing to learn
                    # about the agent, so stop without recording the paper; run again later
                    # and it resumes from here.
                    if error.kind in (MODEL_UNAVAILABLE, FETCH_FAILED):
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
                    self.style.WARNING(f'Stopped: {stop}. Run the same command later to resume.')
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
