"""Turning whatever the user pastes into an arXiv identifier.

Accepted: 2401.12345, 2401.12345v2, arXiv:2401.12345, old-style ids such as
hep-th/9901001 or cs/0112017v1, and arxiv.org links to /abs/, /pdf/ (with or without .pdf)
or /html/ pages.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

# New style (April 2007 on): YYMM.NNNN (to 2014) or YYMM.NNNNN, then an optional version.
NEW_ID = r'(?P<new>\d{4}\.\d{4,5})'
# Old style: archive(.SUBJECT-CLASS)/YYMMNNN, for example hep-th/9901001 or math.GT/0309136.
OLD_ID = r'(?P<old>[a-z]+(?:-[a-z]+)?(?:\.[A-Z]{2})?/\d{7})'
VERSION = r'(?:v(?P<version>\d+))?'
ID_PATTERN = re.compile(rf'^(?:arxiv:)?(?:{NEW_ID}|{OLD_ID}){VERSION}$', re.IGNORECASE)

ARXIV_HOSTS = {'arxiv.org', 'www.arxiv.org', 'export.arxiv.org'}
PAGE_PREFIXES = ('/abs/', '/pdf/', '/html/')


class InvalidArxivId(ValueError):
    pass


@dataclass(frozen=True)
class ArxivId:
    base: str  # without the version, for example 2401.12345
    version: int | None  # None means "the latest version"

    def __str__(self):
        return f'{self.base}v{self.version}' if self.version else self.base


def parse_arxiv_id(text):
    """An ArxivId from a pasted id or link, or InvalidArxivId with a message to show."""
    value = (text or '').strip()
    if not value:
        raise InvalidArxivId('Paste an arXiv link or id, for example 2401.12345.')

    if '://' in value or value.lower().startswith(('arxiv.org/', 'www.arxiv.org/')):
        value = _id_from_url(value)

    match = ID_PATTERN.match(value)
    if not match:
        raise InvalidArxivId(
            f'"{text.strip()}" is not an arXiv id or link. '
            'Use an id such as 2401.12345 or a link such as https://arxiv.org/abs/2401.12345.'
        )
    base = match.group('new') or match.group('old')
    if match.group('old'):
        # The archive is lower case (hep-th); a subject class after a dot is upper (math.GT).
        archive, _, number = base.partition('/')
        name, dot, subject = archive.partition('.')
        base = f'{name.lower()}{dot}{subject.upper()}/{number}'
    version = int(match.group('version')) if match.group('version') else None
    return ArxivId(base, version)


def _id_from_url(value):
    if '://' not in value:
        value = f'https://{value}'
    url = urlparse(value)
    if (url.hostname or '').lower() not in ARXIV_HOSTS:
        raise InvalidArxivId(f'Only arxiv.org links are supported, not {url.hostname}.')
    path = url.path
    prefix = next((p for p in PAGE_PREFIXES if path.startswith(p)), None)
    if prefix is None:
        raise InvalidArxivId(
            'Use a link to a paper page, such as https://arxiv.org/abs/2401.12345.'
        )
    found = path[len(prefix) :].strip('/')
    return found.removesuffix('.pdf')
