"""The PaperScout MCP server: my research library, for any MCP client (Claude Desktop,
Claude Code, the MCP Inspector).

    resource  paperscout://topic     my research topic, the text every paper is judged on
    resource  paperscout://library   my reading list: the papers kept, newest first
    tool      search_library         saved papers by meaning, e.g. "Grad-CAM for tumour labels"
    tool      get_paper              one saved paper: verdict, history and paper at a glance
    tool      judge_paper            run the PaperScout agent on a new arXiv paper and save it

Start it with `uv run python manage.py mcp_server` (stdio). The README shows the Claude
Desktop config. It uses the same database, ChromaDB library and agent as the app, so a paper
judged here appears on the page, and the other way round.

Over stdio, stdout carries the protocol messages, so nothing here prints; logs go to stderr.
The tools are async (the SDK runs them on its event loop) and reach Django's database
through sync_to_async, since the ORM must not be called from an event loop.
"""

import json
import logging
from typing import Annotated, Literal

from asgiref.sync import sync_to_async
from django.db import OperationalError
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from agent.arxiv_ids import InvalidArxivId, parse_arxiv_id
from agent.judge import JudgeError

from . import services
from .models import Paper, Topic, Verdict

log = logging.getLogger('paperscout.mcp')

# A resource is put into the model's context whole, so the reading list stays short.
LIBRARY_LIMIT = 50
SEARCH_LIMIT_MAX = 20
# The paper-at-a-glance points, in reading order.
GLANCE_POINTS = ('problem', 'research_gap', 'approach', 'results', 'limitations', 'future_work')

# MCPServer() sets up the root logger (a coloured handler, level INFO). That would change
# logging for the whole process, including the tests, so it is put back as it was; the
# mcp_server command sets up its own logging to stderr.
_root = logging.getLogger()
_handlers, _level = list(_root.handlers), _root.level

mcp = MCPServer(
    'paperscout',
    instructions=(
        "PaperScout keeps one researcher's reading list of arXiv papers, judged against "
        'their research topic. Read paperscout://topic to see the topic and '
        'paperscout://library for the papers they kept. Use search_library to find saved '
        'papers about something, get_paper for one saved paper in detail, and judge_paper '
        'only when the user asks to judge or add a new arXiv paper.'
    ),
)

_root.handlers[:] = _handlers
_root.setLevel(_level)


DATABASE_PROBLEM = (
    'PaperScout cannot read its database ({error}). The server is probably using an empty '
    'database: set DJANGO_DB_PATH to the db.sqlite3 the app uses (an MCP client may not pass '
    'your shell variables on; give them in its config, or with -e in the Inspector), or run '
    'manage.py migrate.'
)


async def in_django(work, *args, error=ToolError):
    """Run Django code from the event loop (sync_to_async), turning a database that cannot
    be read into a message the user can act on instead of a bare failure."""
    try:
        return await sync_to_async(work)(*args)
    except OperationalError as problem:
        log.error('Database problem: %s', problem)
        raise error(DATABASE_PROBLEM.format(error=problem)) from problem


def paper_url(paper):
    return f'https://arxiv.org/abs/{paper.arxiv_id}'


def verdict_body(verdict):
    if verdict is None:
        return None
    return {
        'decision': verdict.decision,
        'score': round(verdict.score, 2),
        'reason': verdict.reason,
        # "you" when the researcher corrected the agent: their word counts over the model's.
        'by': 'you' if verdict.source == Verdict.USER else 'agent',
        'path': verdict.path or None,
    }


def glance_body(paper):
    """The paper at a glance as {point: text}, or None when it was not made."""
    if not paper.crux:
        return None
    glance = {}
    for point in GLANCE_POINTS:
        text = (paper.crux.get(point) or {}).get('text', '')
        if text:
            glance[point] = text
    glance['based_on'] = paper.crux_basis or 'abstract_only'
    return glance


def short_paper(paper):
    """One line of the reading list."""
    return {
        'arxiv_id': paper.arxiv_id,
        'title': paper.title,
        'verdict': verdict_body(paper.latest_verdict),
        'saved': paper.created_at.date().isoformat(),
        'url': paper_url(paper),
    }


def full_paper(paper):
    """Everything about one saved paper that is worth the model's attention."""
    verdicts = sorted(paper.verdicts.all(), key=lambda v: (v.created_at, v.id))
    return {
        **short_paper(paper),
        'authors': paper.authors,
        'abstract': paper.abstract,
        'corrected_by_you': any(v.source == Verdict.USER for v in verdicts),
        # Oldest first, so a correction shows as the agent's verdict followed by yours.
        'history': [verdict_body(v) for v in verdicts],
        'at_a_glance': glance_body(paper),
    }


def load_paper(arxiv_id):
    return Paper.objects.prefetch_related('verdicts').filter(arxiv_id=arxiv_id).first()


def read_arxiv_id(text):
    """The arXiv id (without version) in an id or link, or a ToolError the model can act on."""
    try:
        return parse_arxiv_id(text).base
    except InvalidArxivId as error:
        raise ToolError(
            f'"{text}" is not an arXiv id or link. Give one like 2611.08271 or '
            'https://arxiv.org/abs/2611.08271.'
        ) from error


# ---- Resources ------------------------------------------------------------------------


def topic_text():
    return Topic.current_text()


@mcp.resource(
    'paperscout://topic',
    name='topic',
    title='Research topic',
    description="The researcher's topic. Every paper is judged against this text.",
    mime_type='text/plain',
)
async def topic() -> str:
    return await in_django(topic_text, error=ResourceError)


def library_json():
    papers = Paper.objects.prefetch_related('verdicts')
    kept, skipped = [], 0
    for paper in papers:  # newest first (the model's ordering)
        verdict = paper.latest_verdict
        if verdict is None:
            continue
        if verdict.decision == Verdict.KEEP:
            kept.append(paper)
        else:
            skipped += 1
    shown = [short_paper(paper) for paper in kept[:LIBRARY_LIMIT]]
    return json.dumps(
        {'kept': shown, 'shown': len(shown), 'kept_total': len(kept), 'skipped_total': skipped},
        indent=2,
    )


@mcp.resource(
    'paperscout://library',
    name='library',
    title='Reading list',
    description=(
        f'The papers the researcher kept, newest first, at most {LIBRARY_LIMIT}, each with '
        'its verdict, score and reason. Skipped papers are only counted.'
    ),
    mime_type='application/json',
)
async def library() -> str:
    return await in_django(library_json, error=ResourceError)


# ---- Tools ----------------------------------------------------------------------------


def search(query, limit, decision):
    matches = services.make_library().search(
        query, n_results=limit, decision=None if decision == 'any' else decision
    )
    return [
        {
            'arxiv_id': match.arxiv_id,
            'title': match.title,
            'decision': match.decision,
            'similarity': round(match.similarity, 2),
            'reason': match.reason,
            'url': f'https://arxiv.org/abs/{match.arxiv_id}',
        }
        for match in matches
    ]


@mcp.tool(
    title='Search my library',
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def search_library(
    query: Annotated[
        str,
        Field(
            min_length=1,
            description='What to look for, in plain words, e.g. "glioma segmentation with '
            'transformers" or "Grad-CAM used to label tumour data".',
        ),
    ],
    limit: Annotated[int, Field(ge=1, le=SEARCH_LIMIT_MAX, description='Most papers.')] = 5,
    decision: Annotated[
        Literal['keep', 'skip', 'any'],
        Field(description='"keep" for the reading list (default), "skip", or "any".'),
    ] = 'keep',
) -> dict:
    """Search the researcher's saved papers by meaning, not keywords.

    Returns the most similar papers first, each with its similarity (0 to 1), the latest
    verdict and its reason. Only papers already saved are searched: to judge a new paper, use
    judge_paper.
    """
    if not query.strip():
        raise ToolError('The query is empty. Say what to look for.')
    matches = await in_django(search, query, limit, decision)
    log.info('search_library %r: %s matches', query, len(matches))
    return {'query': query, 'matches': matches}


@mcp.tool(
    title='Get a saved paper',
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def get_paper(
    arxiv_id: Annotated[str, Field(description='An arXiv id or link, e.g. 2611.08271.')],
) -> dict:
    """One saved paper in detail: abstract, the latest verdict, the verdict history (with any
    correction by the researcher) and the paper at a glance (problem, research gap, approach,
    results, limitations, future work) when it was made.
    """
    wanted = read_arxiv_id(arxiv_id)
    paper = await in_django(load_paper, wanted)
    if paper is None:
        raise ToolError(
            f'{wanted} is not in the library. Use judge_paper to judge it, if the user wants.'
        )
    return await in_django(full_paper, paper)


def judge(text):
    """Judge and save with the app's own code. Returns (status, paper, duplicate), where
    duplicate is what was pasted when the agent found a near-copy of a saved paper."""
    try:
        paper = services.judge_and_save(text)
    except services.AlreadyJudged as already:
        status = 'duplicate' if already.duplicate else 'already_saved'
        return status, load_paper(already.paper.arxiv_id), already.duplicate
    return 'judged', load_paper(paper.arxiv_id), None


@mcp.tool(
    title='Judge a new paper',
    annotations=ToolAnnotations(
        read_only_hint=False,  # it saves the paper and its verdict
        destructive_hint=False,  # it only adds; nothing is changed or deleted
        idempotent_hint=True,  # a saved paper comes back as it is, with no new verdict
        open_world_hint=True,  # it reads arXiv and calls the model
    ),
)
async def judge_paper(
    arxiv_id: Annotated[
        str, Field(description='The arXiv id or link of the paper, e.g. 2611.08271.')
    ],
) -> dict:
    """Run the PaperScout agent on an arXiv paper: it reads the paper, the topic and the
    library, decides keep or skip with a score and a reason, and saves the paper to the
    researcher's library, as if they had pasted it on the page.

    Use it only when the user asks to judge, check or add a paper. It takes from a few
    seconds to a minute or more (the model's rate limit). A paper already saved, or a
    near-copy of one, is returned as it is, without judging again.
    """
    text = arxiv_id.strip()
    read_arxiv_id(text)  # a clear error before any work
    try:
        status, paper, duplicate = await in_django(judge, text)
    except JudgeError as failure:
        raise ToolError(f'The paper could not be judged: {failure.message}') from failure
    except services.LibraryOutOfSync as stale:
        raise ToolError(
            f'The library is out of sync with the database ({stale}). Run '
            '`manage.py library sync`, then try again.'
        ) from stale
    log.info('judge_paper %s: %s', text, status)
    body = {'status': status, 'paper': await in_django(full_paper, paper)}
    if duplicate:
        body['pasted'] = {
            'arxiv_id': duplicate['pasted_arxiv_id'],
            'title': duplicate['pasted_title'],
            'similarity': round(duplicate['similarity'], 3),
        }
    return body
