"""Judging a pasted paper and saving the result. The views call this; tests replace
`make_model` and `make_arxiv_client` so no request leaves the machine."""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils.dateparse import parse_datetime

from agent.arxiv import ArxivClient, FileCache
from agent.arxiv_ids import InvalidArxivId, parse_arxiv_id
from agent.judge import judge_paper
from llm import ModelClient

from .models import Paper, Topic, Verdict


class AlreadyJudged(Exception):
    def __init__(self, paper):
        super().__init__(paper.arxiv_id)
        self.paper = paper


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


def find_saved(text):
    """The saved Paper for a pasted id or link, or None. Raises InvalidArxivId."""
    arxiv_id = parse_arxiv_id(text)
    return Paper.objects.filter(arxiv_id=arxiv_id.base).first()


def judge_and_save(text):
    """Judge the paper behind `text` and save it with its verdict.

    Raises AlreadyJudged when it is saved already (no model call is made),
    InvalidArxivId for text that is not an arXiv id or link, and JudgeError when
    fetching or judging fails.
    """
    saved = find_saved(text)
    if saved is not None:
        raise AlreadyJudged(saved)

    topic = Topic.current_text()
    result = judge_paper(text, topic=topic, model=make_model(), arxiv_client=make_arxiv_client())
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
    return paper


__all__ = ['AlreadyJudged', 'InvalidArxivId', 'find_saved', 'judge_and_save']
