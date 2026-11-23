"""Judging a pasted paper with the agent and saving the result. The views call this;
tests replace the make_* functions, so no request leaves the machine."""

import dataclasses
import logging
from functools import cache

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils.dateparse import parse_datetime

from agent.arxiv import ArxivClient, FileCache
from agent.arxiv_ids import InvalidArxivId, parse_arxiv_id
from agent.judge import JudgeError
from agent.loop import Tools, run_agent
from llm import ChatProvider, ModelClient, providers_from_env

from .agent_log import log_step
from .models import Correction, Paper, Topic, Verdict
from .trace import save_run

log = logging.getLogger(__name__)


class AlreadyJudged(Exception):
    """The pasted paper is saved already (same arXiv id), or is a near-copy of a saved one."""

    def __init__(self, paper, duplicate=None):
        super().__init__(paper.arxiv_id)
        self.paper = paper
        # For a near-copy: what was pasted and how similar it is to `paper`.
        self.duplicate = duplicate


def make_model():
    if settings.E2E_FAKES:
        from .e2e import E2EModel

        return E2EModel()
    return ModelClient.from_env()


def make_arxiv_client():
    if settings.E2E_FAKES:
        from .e2e import E2EArxivClient

        return E2EArxivClient()
    return ArxivClient(cache=FileCache(settings.ARXIV_CACHE_DIR))


@cache
def make_library():
    """One library per process. Opening ChromaDB and loading the embedding model is slow,
    so it happens once, on first use."""
    from .library import open_library

    return open_library()


@cache
def make_corrections():
    from .library import open_corrections

    return open_corrections()


class CorrectionRefused(ValueError):
    pass


def correct_paper(paper, decision, note=''):
    """Record the user's correction: a user verdict that replaces the latest one, kept in
    the corrections memory for similar papers later. Returns the Correction."""
    if decision not in (Verdict.KEEP, Verdict.SKIP):
        raise CorrectionRefused('The decision must be keep or skip.')
    latest = paper.latest_verdict
    if latest is None:
        raise CorrectionRefused('This paper has no verdict to correct.')
    if latest.decision == decision:
        raise CorrectionRefused(f'The paper is already marked {decision}.')

    note = (note or '').strip()
    model_verdict = paper.latest_model_verdict
    with transaction.atomic():
        verdict = Verdict.objects.create(
            paper=paper,
            source=Verdict.USER,
            decision=decision,
            score=1.0 if decision == Verdict.KEEP else 0.0,
            reason=note or f'Corrected by you: {decision}.',
            topic=Topic.current_text(),
            provider='you',
            model='correction',
        )
        correction = Correction.objects.create(
            paper=paper, corrected=latest, verdict=verdict, note=note
        )

    remember_correction(correction, model_said=model_verdict.decision if model_verdict else '')
    add_to_library(paper, decision, verdict.reason)
    return correction


def remember_correction(correction, model_said):
    try:
        make_corrections().add(
            correction_id=correction.id,
            arxiv_id=correction.paper.arxiv_id,
            title=correction.paper.title,
            abstract=correction.paper.abstract,
            model_said=model_said,
            user_said=correction.verdict.decision,
            note=correction.note,
        )
    except Exception:  # noqa: BLE001 - the correction is saved; the memory can be rebuilt
        log.exception('Could not store correction %s; run library sync.', correction.id)


def find_saved(text):
    """The saved Paper for a pasted id or link, or None. Raises InvalidArxivId."""
    arxiv_id = parse_arxiv_id(text)
    return Paper.objects.filter(arxiv_id=arxiv_id.base).first()


def add_to_library(paper, decision, reason=''):
    try:
        make_library().add(
            arxiv_id=paper.arxiv_id,
            title=paper.title,
            abstract=paper.abstract,
            decision=decision,
            reason=reason,
        )
    except Exception:  # noqa: BLE001 - the paper is saved; the library can be rebuilt
        log.exception('Could not add %s to the library; run library sync.', paper.arxiv_id)


class LibraryOutOfSync(Exception):
    """The library reports a duplicate the database does not have."""


def make_fallback():
    """The fallback model, or None (no Groq key, or the Playwright run)."""
    if settings.E2E_FAKES:
        return None
    groq = next((s for s in providers_from_env() if s.name == 'groq'), None)
    if groq is None or groq.problem or not settings.LLM_FALLBACK_MODEL:
        return None
    return ChatProvider(dataclasses.replace(groq, model=settings.LLM_FALLBACK_MODEL))


def make_fulltext():
    if settings.E2E_FAKES:
        from .e2e import E2EFullText

        return E2EFullText()
    from agent.fulltext import FullTextClient

    return FullTextClient(cache_dir=settings.FULLTEXT_CACHE_DIR)


def add_crux(paper):
    """Make the paper at a glance and save it on the paper. Never raises: the verdict is
    already saved, and a missing summary can be made again later."""
    from agent import arxiv as arxiv_module
    from agent.crux import CruxError, summarize

    found = arxiv_module.Paper(
        arxiv_id=paper.arxiv_id,
        version=paper.version,
        title=paper.title,
        authors=paper.authors,
        abstract=paper.abstract,
        primary_category=paper.primary_category,
        categories=paper.categories,
        published=paper.published.isoformat() if paper.published else '',
        updated='',
        abs_url=paper.abs_url,
        pdf_url=paper.pdf_url,
    )
    try:
        sections = make_fulltext().sections(paper.arxiv_id, paper.version)
        result = summarize(found, sections, make_model())
    except CruxError as error:
        paper.crux, paper.crux_basis, paper.crux_error = None, '', str(error)[:300]
        log.warning('No summary for %s: %s', paper.arxiv_id, error)
    except Exception as error:  # noqa: BLE001 - the verdict must not be lost for this
        paper.crux, paper.crux_basis, paper.crux_error = None, '', 'The summary step failed.'
        log.exception('Summary step failed for %s: %s', paper.arxiv_id, error)
    else:
        paper.crux = result.crux.model_dump()
        paper.crux_basis = result.basis
        paper.crux_error = ''
    paper.save(update_fields=['crux', 'crux_basis', 'crux_error'])
    return paper


def make_tools():
    return Tools(
        arxiv_client=make_arxiv_client(),
        library_store=make_library(),
        corrections_store=make_corrections(),
        read_topic=Topic.current_text,
    )


def judge_and_save(text):
    """Judge the paper behind `text` with the agent and save it with its verdict.

    Raises AlreadyJudged when it is saved already or the agent finds it is a duplicate,
    InvalidArxivId for text that is not an arXiv id or link, JudgeError when fetching or
    judging fails, and LibraryOutOfSync when the library and the database disagree.
    """
    saved = find_saved(text)
    if saved is not None:
        raise AlreadyJudged(saved)

    topic = Topic.current_text()
    # Every step goes to the JSONL log as it happens, and is collected so the run can be
    # saved for the trace view, even when it fails part-way.
    seen = {'run_id': '', 'steps': []}

    def on_step(run_id, step):
        log_step(run_id, step)
        seen['run_id'] = run_id
        seen['steps'].append(step)

    try:
        result = run_agent(
            text,
            model=make_model(),
            tools=make_tools(),
            fallback=make_fallback(),
            on_step=on_step,
        )
    except JudgeError as failure:
        save_run(seen['run_id'], text, seen['steps'], outcome='error', error=failure.message)
        raise
    found = result.paper

    if result.outcome == 'duplicate':
        duplicate = result.duplicate
        original = Paper.objects.filter(arxiv_id=duplicate['arxiv_id']).first()
        save_run(
            result.run_id,
            text,
            result.steps,
            outcome='duplicate',
            paper=original,
            path='duplicate',
        )
        if original is None:
            raise LibraryOutOfSync(duplicate['arxiv_id'])
        raise AlreadyJudged(
            original,
            duplicate={
                'pasted_arxiv_id': found.arxiv_id,
                'pasted_title': found.title,
                'similarity': duplicate['similarity'],
                'why': duplicate.get('why'),
            },
        )

    try:
        with transaction.atomic():
            paper = Paper.objects.create(
                arxiv_id=found.arxiv_id,
                version=found.version,
                title=found.title,
                authors=found.authors,
                abstract=found.abstract,
                primary_category=found.primary_category,
                categories=found.categories,
                published=parse_datetime(found.published) if found.published else None,
                abs_url=found.abs_url,
                pdf_url=found.pdf_url,
                comment=found.comment,
            )
            Verdict.objects.create(
                paper=paper,
                decision=result.verdict.decision,
                score=result.verdict.score,
                reason=result.verdict.reason,
                topic=topic,
                provider=result.provider,
                model=result.model,
                attempts=len(result.model_steps),
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                latency_ms=result.latency_ms,
                path=result.path,
                run_id=result.run_id,
                fallback_used=result.fallback_used,
            )
    except IntegrityError:
        # The same paper was pasted twice at once, and the other request saved it first.
        raise AlreadyJudged(Paper.objects.get(arxiv_id=found.arxiv_id)) from None
    save_run(result.run_id, text, result.steps, outcome='verdict', paper=paper, path=result.path)
    add_to_library(paper, result.verdict.decision, result.verdict.reason)
    add_crux(paper)
    return paper


__all__ = [
    'AlreadyJudged',
    'CorrectionRefused',
    'InvalidArxivId',
    'LibraryOutOfSync',
    'correct_paper',
    'find_saved',
    'judge_and_save',
]
