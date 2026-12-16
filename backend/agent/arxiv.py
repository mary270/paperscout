"""The fetch_arxiv tool: title, authors and abstract for one paper, from the public arXiv API.

arXiv asks API users to make no more than one request every 3 seconds, on a single
connection (https://info.arxiv.org/help/api/tou.html). `Throttle` enforces that across
the whole process, and results are cached on disk so a paper is fetched only once.
"""

import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

from .arxiv_ids import InvalidArxivId, parse_arxiv_id

API_URL = 'https://export.arxiv.org/api/query'
MIN_INTERVAL_SECONDS = 3.0
TIMEOUT_SECONDS = 30
MAX_RETRIES = 2  # arXiv sometimes answers 503 under load
MAX_WAIT_SECONDS = 30
# A paper's latest version can change, so an unversioned lookup is refreshed after a week.
# A specific version (2401.12345v2) never changes, so it is cached for good.
LATEST_VERSION_TTL_SECONDS = 7 * 24 * 3600

ATOM = '{http://www.w3.org/2005/Atom}'
ARXIV = '{http://arxiv.org/schemas/atom}'

INVALID_ID = 'invalid_id'
NOT_FOUND = 'not_found'
UNAVAILABLE = 'unavailable'
TIMEOUT = 'timeout'
BAD_RESPONSE = 'bad_response'


class ArxivError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(frozen=True)
class Paper:
    arxiv_id: str  # without version, for example 1505.04597
    version: int
    title: str
    authors: list[str]
    abstract: str
    primary_category: str
    categories: list[str]
    published: str  # ISO 8601, first version
    updated: str  # ISO 8601, this version
    abs_url: str
    pdf_url: str
    comment: str = ''

    def to_dict(self):
        return asdict(self)


class Throttle:
    """At most one request every `interval` seconds, shared by every caller using it."""

    def __init__(self, interval=MIN_INTERVAL_SECONDS, clock=time.monotonic, sleep=time.sleep):
        self.interval = interval
        self.clock = clock
        self.sleep = sleep
        self.lock = threading.Lock()
        self.last = None

    def wait(self):
        with self.lock:
            if self.last is not None:
                remaining = self.interval - (self.clock() - self.last)
                if remaining > 0:
                    self.sleep(remaining)
            self.last = self.clock()


SHARED_THROTTLE = Throttle()


class FileCache:
    """One JSON file per paper. Good enough for one user; the database replaces it later."""

    def __init__(self, directory, clock=time.time):
        self.directory = Path(directory)
        self.clock = clock

    def path(self, key):
        return self.directory / f'{key.replace("/", "_")}.json'

    def get(self, key, max_age=None):
        path = self.path(key)
        try:
            entry = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if max_age is not None and self.clock() - entry.get('saved_at', 0) > max_age:
            return None
        return entry.get('paper')

    def set(self, key, paper):
        self.directory.mkdir(parents=True, exist_ok=True)
        entry = {'saved_at': self.clock(), 'paper': paper}
        self.path(key).write_text(json.dumps(entry, ensure_ascii=False), encoding='utf-8')


def clean(text):
    """arXiv wraps titles and abstracts over several lines; join them into one."""
    return re.sub(r'\s+', ' ', text or '').strip()


def read_root(xml_text):
    try:
        return ET.fromstring(xml_text)
    except ET.ParseError as error:
        raise ArxivError(BAD_RESPONSE, 'arXiv sent a reply that is not valid XML.') from error


def entry_to_paper(entry):
    entry_id = entry.findtext(f'{ATOM}id', '')
    match = re.search(r'/abs/(.+?)v(\d+)$', entry_id)
    title = clean(entry.findtext(f'{ATOM}title', ''))
    if not match or not title:
        raise ArxivError(BAD_RESPONSE, f'arXiv sent an entry without an id or title: {entry_id}')

    links = {
        link.get('title') or link.get('rel'): link.get('href') for link in entry.iter(f'{ATOM}link')
    }
    primary = entry.find(f'{ARXIV}primary_category')
    return Paper(
        arxiv_id=match.group(1),
        version=int(match.group(2)),
        title=title,
        authors=[clean(a.findtext(f'{ATOM}name', '')) for a in entry.findall(f'{ATOM}author')],
        abstract=clean(entry.findtext(f'{ATOM}summary', '')),
        primary_category=primary.get('term', '') if primary is not None else '',
        categories=[c.get('term', '') for c in entry.findall(f'{ATOM}category')],
        published=entry.findtext(f'{ATOM}published', ''),
        updated=entry.findtext(f'{ATOM}updated', ''),
        abs_url=links.get('alternate') or f'https://arxiv.org/abs/{match.group(1)}',
        pdf_url=links.get('pdf') or f'https://arxiv.org/pdf/{match.group(1)}',
        comment=clean(entry.findtext(f'{ARXIV}comment', '')),
    )


def refused(entry):
    """arXiv's error message when this entry is an error report, otherwise None."""
    if '/api/errors' in entry.findtext(f'{ATOM}id', ''):
        return clean(entry.findtext(f'{ATOM}summary', ''))
    return None


def parse_feed(xml_text, requested):
    """The one paper in a reply to an id lookup."""
    entries = read_root(xml_text).findall(f'{ATOM}entry')
    if not entries:
        raise ArxivError(NOT_FOUND, f'arXiv has no paper with id {requested}.')
    if (detail := refused(entries[0])) is not None:
        raise ArxivError(INVALID_ID, f'arXiv refused the id {requested}: {detail}.')
    return entry_to_paper(entries[0])


def parse_search(xml_text):
    """Every paper in a reply to a search. An empty list when nothing matched."""
    entries = read_root(xml_text).findall(f'{ATOM}entry')
    if entries and (detail := refused(entries[0])) is not None:
        raise ArxivError(BAD_RESPONSE, f'arXiv refused the search: {detail}.')
    return [entry_to_paper(entry) for entry in entries]


class ArxivClient:
    def __init__(self, cache=None, http=None, throttle=SHARED_THROTTLE, sleep=time.sleep):
        self.cache = cache
        self.http = http or httpx.Client(
            timeout=TIMEOUT_SECONDS, headers={'User-Agent': 'PaperScout/0.1 (research tool)'}
        )
        self.throttle = throttle
        self.sleep = sleep
        self.last_from_cache = False

    def fetch(self, text):
        """The Paper for a pasted id or link. Raises ArxivError with a message to show."""
        try:
            arxiv_id = parse_arxiv_id(text)
        except InvalidArxivId as error:
            raise ArxivError(INVALID_ID, str(error)) from error

        key = str(arxiv_id)
        max_age = None if arxiv_id.version else LATEST_VERSION_TTL_SECONDS
        if self.cache and (cached := self.cache.get(key, max_age=max_age)):
            self.last_from_cache = True
            return Paper(**cached)

        self.last_from_cache = False
        paper = parse_feed(self.request(key), key)
        if self.cache:
            self.cache.set(key, paper.to_dict())
        return paper

    def search(self, query, max_results=50, sort_by='submittedDate'):
        """Papers matching an arXiv search query, newest first. Not cached: a search is
        asked for its new results. https://info.arxiv.org/help/api/user-manual.html"""
        params = {
            'search_query': query,
            'max_results': max_results,
            'sortBy': sort_by,
            'sortOrder': 'descending',
        }
        return parse_search(self.request_params(params))

    def request(self, key):
        return self.request_params({'id_list': key, 'max_results': 1})

    def request_params(self, params):
        for attempt in range(MAX_RETRIES + 1):
            self.throttle.wait()
            try:
                response = self.http.get(API_URL, params=params)
            except httpx.TimeoutException as error:
                raise ArxivError(
                    TIMEOUT, f'arXiv did not answer within {TIMEOUT_SECONDS} seconds.'
                ) from error
            except httpx.TransportError as error:
                raise ArxivError(
                    UNAVAILABLE, 'Cannot reach arXiv. Check the internet connection.'
                ) from error
            if response.status_code == 200:
                return response.text
            wait = self.retry_after(response, attempt)
            retryable = response.status_code in (429, 500, 502, 503, 504)
            if not retryable or attempt == MAX_RETRIES or wait > MAX_WAIT_SECONDS:
                raise ArxivError(
                    UNAVAILABLE,
                    f'arXiv answered {response.status_code}. Try again in a few minutes.',
                )
            self.sleep(wait)
        raise AssertionError('unreachable')  # pragma: no cover

    @staticmethod
    def retry_after(response, attempt):
        try:
            return float(response.headers.get('retry-after', ''))
        except ValueError:
            return MIN_INTERVAL_SECONDS * (attempt + 1)


# The tool as the judge will see it (step 4). The description says when to use it, what
# comes back, and what an error means, so the model can decide without guessing.
TOOL = {
    'name': 'fetch_arxiv',
    'description': (
        'Get the title, authors, categories and abstract of one arXiv paper. Use it first '
        'for any paper you have not seen yet. Accepts an arXiv id (2401.12345) or link. '
        'Returns {"ok": true, "paper": {...}} or {"ok": false, "error": "...", "kind": "..."}; '
        'kind "invalid_id" or "not_found" means the paper cannot be judged, so say so.'
    ),
    'parameters': {
        'type': 'object',
        'properties': {
            'paper': {
                'type': 'string',
                'description': 'The arXiv id or link exactly as the user gave it.',
            }
        },
        'required': ['paper'],
        'additionalProperties': False,
    },
}


def run_tool(client, arguments):
    """Run fetch_arxiv for the agent. Never raises: errors go back to the model as data."""
    paper_text = (arguments or {}).get('paper')
    if not isinstance(paper_text, str):
        return {'ok': False, 'kind': INVALID_ID, 'error': 'The "paper" argument must be a string.'}
    try:
        paper = client.fetch(paper_text)
    except ArxivError as error:
        return {'ok': False, 'kind': error.kind, 'error': error.message}
    return {'ok': True, 'cached': client.last_from_cache, 'paper': paper.to_dict()}
