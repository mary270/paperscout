"""Reading the parts of a paper that the abstract leaves out: the introduction (where the
research gap usually is), the conclusion, and the limitations and future work.

arXiv publishes an HTML version of most papers (https://arxiv.org/html/<id>), converted from
their LaTeX. It is easier to read reliably than a PDF and it is still arXiv, fetched with
the same 3-second throttle and cached like the API. When a paper has no HTML version (arXiv
answers 404, or the page has no sections), the caller falls back to the abstract.

Only the needed sections are kept, each cut to a length, so the summary step sends the model
a few thousand characters, not the whole paper.
"""

import json
import re
from dataclasses import asdict, dataclass

import httpx
from bs4 import BeautifulSoup

from .arxiv import SHARED_THROTTLE, TIMEOUT_SECONDS

HTML_URL = 'https://arxiv.org/html/{arxiv_id}'
CACHE_VERSION = 1  # bump when the extraction changes, so old cached sections are redone

# Section titles that hold each part, matched against the title in lower case.
PARTS = {
    'introduction': ('introduction',),
    'research_gap': ('research gap', 'motivation', 'problem statement', 'contribution'),
    'conclusion': ('conclusion', 'concluding', 'summary and', 'final remarks'),
    'limitations': ('limitation', 'threats to validity', 'failure case'),
    'future_work': ('future work', 'future direction', 'future research', 'outlook', 'next step'),
    'discussion': ('discussion',),
}
# How much of each part is kept. The introduction is long; its last part usually holds the
# gap and the contributions, so the end is kept rather than the start.
LIMITS = {
    'introduction': 2500,
    'research_gap': 1500,
    'conclusion': 2500,
    'limitations': 1500,
    'future_work': 1500,
    'discussion': 1500,
}
KEEP_END = {'introduction'}


@dataclass(frozen=True)
class Sections:
    arxiv_id: str
    parts: dict  # part name -> text; only parts that were found
    titles: dict  # part name -> the section title it came from

    @property
    def found(self):
        return bool(self.parts)

    def to_dict(self):
        return asdict(self)


def clean(text):
    return re.sub(r'\s+', ' ', text or '').strip()


def cut(text, limit, keep_end=False):
    if len(text) <= limit:
        return text
    if keep_end:
        return '…' + text[-(limit - 1) :].lstrip()
    return text[: limit - 1].rstrip() + '…'


def title_of(section):
    heading = section.find(class_=re.compile(r'\bltx_title\b'), recursive=False)
    if heading is None:
        heading = section.find(re.compile(r'^h[1-6]$'))
    if heading is None:
        return ''
    # Drop the section number ("6", "5.5") so only the words are matched.
    return re.sub(r'^\s*[\dA-Z]+(\.\d+)*\s+', '', clean(heading.get_text(' ')))


def body_text(section):
    """The section's text without its own title and without citations' noise."""
    copy = BeautifulSoup(str(section), 'html.parser')
    for unwanted in copy.select(
        '.ltx_title, .ltx_bibliography, .ltx_note, .ltx_equation, .ltx_tabular, figure, table'
    ):
        unwanted.decompose()
    return clean(copy.get_text(' '))


def parse_sections(html, arxiv_id):
    """The wanted parts from an arXiv HTML page. Empty parts when it has no sections."""
    soup = BeautifulSoup(html, 'html.parser')
    candidates = soup.select('section.ltx_section, section.ltx_subsection')
    parts, titles = {}, {}
    for section in candidates:
        title = title_of(section)
        lowered = title.lower()
        for part, keywords in PARTS.items():
            if part in parts or not any(keyword in lowered for keyword in keywords):
                continue
            text = body_text(section)
            if len(text) < 40:  # a heading with nothing under it
                continue
            parts[part] = cut(text, LIMITS[part], keep_end=part in KEEP_END)
            titles[part] = title
    return Sections(arxiv_id=arxiv_id, parts=parts, titles=titles)


class FullTextClient:
    def __init__(self, cache_dir=None, http=None, throttle=SHARED_THROTTLE):
        self.cache_dir = cache_dir
        self.http = http or httpx.Client(
            timeout=TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={'User-Agent': 'PaperScout/0.1 (research tool)'},
        )
        self.throttle = throttle

    def cache_path(self, key):
        return self.cache_dir / f'{key.replace("/", "_")}.json'

    def sections(self, arxiv_id, version=None):
        """The paper's wanted sections, or Sections with no parts when there is no HTML
        version or it cannot be read. Never raises: the summary then uses the abstract."""
        key = f'{arxiv_id}v{version}' if version else arxiv_id
        if self.cache_dir is not None:
            try:
                cached = json.loads(self.cache_path(key).read_text(encoding='utf-8'))
                if cached.get('version') == CACHE_VERSION:
                    return Sections(**cached['sections'])
            except (OSError, ValueError, KeyError, TypeError):
                pass

        self.throttle.wait()
        try:
            response = self.http.get(HTML_URL.format(arxiv_id=key))
        except httpx.HTTPError:
            return Sections(arxiv_id, {}, {})  # a network failure is not cached
        if response.status_code != 200:
            found = Sections(arxiv_id, {}, {})
        else:
            found = parse_sections(response.text, arxiv_id)

        if self.cache_dir is not None and response.status_code in (200, 404):
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self.cache_path(key).write_text(
                json.dumps({'version': CACHE_VERSION, 'sections': found.to_dict()}),
                encoding='utf-8',
            )
        return found
