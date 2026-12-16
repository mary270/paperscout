"""The supervisor inside the app: the judge worker, recent papers for the digest, and the
response the page reads. The supervisor itself (agent/supervisor.py) knows nothing about
Django; this module gives it the two things it needs."""

import logging
from datetime import timedelta

from django.utils import timezone

from agent.arxiv_ids import InvalidArxivId
from agent.digest import Brief
from agent.judge import JudgeError
from agent.supervisor import JudgeOutcome, run_supervisor

from . import services
from .models import Paper, Topic, Verdict
from .serializers import PaperSerializer

log = logging.getLogger(__name__)


def outcome_for(pasted, status, paper, error=''):
    verdict = paper.latest_verdict if paper is not None else None
    crux = (paper.crux or {}) if paper is not None else {}
    return JudgeOutcome(
        pasted=pasted,
        status=status,
        paper_id=paper.id if paper is not None else None,
        arxiv_id=paper.arxiv_id if paper is not None else '',
        title=paper.title if paper is not None else '',
        decision=verdict.decision if verdict else '',
        score=verdict.score if verdict else None,
        reason=verdict.reason if verdict else '',
        problem=(crux.get('problem') or {}).get('text', ''),
        approach=(crux.get('approach') or {}).get('text', ''),
        error=error,
    )


def judge_worker(link):
    """The judge worker: judge and save one paper, and hand back a JudgeOutcome. Never
    raises: one paper that fails must not stop the others."""
    try:
        paper = services.judge_and_save(link)
    except services.AlreadyJudged as already:
        status = 'duplicate' if already.duplicate else 'already_saved'
        return outcome_for(link, status, already.paper)
    except InvalidArxivId as invalid:
        return outcome_for(link, 'failed', None, str(invalid))
    except JudgeError as failure:
        return outcome_for(link, 'failed', None, failure.message)
    except services.LibraryOutOfSync as stale:
        return outcome_for(
            link, 'failed', None, f'Library out of sync ({stale}); run library sync.'
        )
    except Exception:  # noqa: BLE001
        log.exception('Judging %s failed.', link)
        return outcome_for(link, 'failed', None, 'Judging this paper failed unexpectedly.')
    paper = Paper.objects.prefetch_related('verdicts').get(pk=paper.pk)
    return outcome_for(link, 'judged', paper)


def recent_kept(days):
    """Briefs for the papers saved in the last `days` days whose latest verdict is keep."""
    since = timezone.now() - timedelta(days=days)
    briefs = []
    for paper in Paper.objects.filter(created_at__gte=since).prefetch_related('verdicts'):
        verdict = paper.latest_verdict
        if verdict is None or verdict.decision != Verdict.KEEP:
            continue
        crux = paper.crux or {}
        briefs.append(
            Brief(
                arxiv_id=paper.arxiv_id,
                title=paper.title,
                decision=verdict.decision,
                score=verdict.score,
                reason=verdict.reason,
                problem=(crux.get('problem') or {}).get('text', ''),
                approach=(crux.get('approach') or {}).get('text', ''),
            )
        )
    return briefs


def ask(text):
    """Run the supervisor on a request and return what the page shows."""
    result = run_supervisor(
        text,
        model=services.make_model(),
        judge=judge_worker,
        recent=recent_kept,
        topic=Topic.current_text(),
    )
    return response_body(result)


def response_body(result):
    plan = result.plan
    ids = {o.paper_id for o in result.outcomes if o.paper_id}
    digest = result.digest
    if digest is not None:
        ranked_ids = [r.arxiv_id for r in digest.order]
        ids |= set(Paper.objects.filter(arxiv_id__in=ranked_ids).values_list('id', flat=True))
    papers = {
        p.id: PaperSerializer(p).data
        for p in Paper.objects.filter(id__in=ids).prefetch_related('verdicts')
    }
    by_arxiv = {data['arxiv_id']: data for data in papers.values()}

    body = {
        'plan': {
            'intent': plan.intent,
            'papers': plan.papers,
            'understood': plan.understood,
            'decided_by': plan.decided_by,
            'workers': plan.workers,
            'note': plan.note,
            'days': plan.days,
            'top': plan.top,
        },
        'results': [
            {
                'pasted': o.pasted,
                'status': o.status,
                'error': o.error,
                'paper': papers.get(o.paper_id),
            }
            for o in result.outcomes
        ],
        'ranking': None,
        'events': result.events,
        'input_tokens': result.usage.input_tokens,
        'output_tokens': result.usage.output_tokens,
    }
    if digest is not None:
        body['ranking'] = {
            'summary': digest.summary,
            'by_model': digest.by_model,
            'problem': digest.problem,
            'order': [
                {
                    'rank': number,
                    # Within the number asked for, and never a paper judged "skip".
                    'read_first': number <= plan.top
                    and (by_arxiv.get(item.arxiv_id) or {}).get('verdict', {}).get('decision')
                    == 'keep',
                    'why': item.why,
                    'paper': by_arxiv.get(item.arxiv_id),
                }
                for number, item in enumerate(digest.order, 1)
            ],
        }
    return body
