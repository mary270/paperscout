"""Judging a pasted paper and saving the result. The views call this; tests replace
`make_model`, `make_arxiv_client` and `make_library`, so no request leaves the machine."""

import logging
from functools import cache

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils.dateparse import parse_datetime

from agent import arxiv
from agent.arxiv import ArxivClient, FileCache
from agent.arxiv_ids import InvalidArxivId, parse_arxiv_id
from agent.judge import FETCH_FAILED, JudgeError, judge_paper
from llm import ModelClient

from .models import Correction, Paper, Topic, Verdict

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


def check_library(found):
    """Raise AlreadyJudged when `found` is a near-copy of a saved paper.

    The library is a helper, not the record: if it cannot be searched, the paper is judged
    as usual and the problem is logged (python manage.py library sync rebuilds it).
    """
    try:
        match = make_library().find_duplicate(
            arxiv_id=found.arxiv_id, title=found.title, abstract=found.abstract
        )
    except Exception:  # noqa: BLE001 - judging must not depend on the library
        log.exception('Library search failed for %s; judging without it.', found.arxiv_id)
        return
    if match is None:
        return
    saved = Paper.objects.filter(arxiv_id=match.arxiv_id).first()
    if saved is None:
        log.warning('Library has %s but the database does not; run library sync.', match.arxiv_id)
        return
    raise AlreadyJudged(
        saved,
        duplicate={
            'pasted_arxiv_id': found.arxiv_id,
            'pasted_title': found.title,
            'similarity': round(match.similarity, 3),
        },
    )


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


def judge_and_save(text):
    """Judge the paper behind `text` and save it with its verdict.

    Raises AlreadyJudged when it is saved already or is a near-copy of a saved paper (no
    model call is made), InvalidArxivId for text that is not an arXiv id or link, and
    JudgeError when fetching or judging fails.
    """
    saved = find_saved(text)
    if saved is not None:
        raise AlreadyJudged(saved)

    arxiv_client = make_arxiv_client()
    fetched = arxiv.run_tool(arxiv_client, {'paper': text})
    if not fetched['ok']:
        raise JudgeError(FETCH_FAILED, fetched['error'])
    check_library(arxiv.Paper(**fetched['paper']))

    # The judge fetches again; the cache answers, so arXiv is asked only once.
    topic = Topic.current_text()
    result = judge_paper(text, topic=topic, model=make_model(), arxiv_client=arxiv_client)
    found = result.paper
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
                attempts=len(result.attempts),
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                latency_ms=sum(a.latency_ms for a in result.attempts),
            )
    except IntegrityError:
        # The same paper was pasted twice at once, and the other request saved it first.
        raise AlreadyJudged(Paper.objects.get(arxiv_id=found.arxiv_id)) from None
    add_to_library(paper, result.verdict.decision, result.verdict.reason)
    return paper


__all__ = [
    'AlreadyJudged',
    'CorrectionRefused',
    'InvalidArxivId',
    'correct_paper',
    'find_saved',
    'judge_and_save',
]
