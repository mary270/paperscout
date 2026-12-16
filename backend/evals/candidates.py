"""Candidate papers for the eval, from arXiv, written to a CSV for labelling by hand.

The groups mix papers that are clearly on topic with near misses (brain MRI without
tumours, segmentation of other organs, Grad-CAM in other medical images) and far misses
(segmentation of street scenes). The near misses are what make the eval hard and useful:
a keyword filter gets them wrong, and the agent should not.

The group is only where a paper came from. It is not a label: you decide what is relevant.
"""

import csv
from dataclasses import dataclass

# The eval window: the month counted in the proposal (2 October to 1 November 2026), with
# September and November added, because one month had only 14 "brain tumor" papers and the
# eval needs about 20 relevant ones.
DEFAULT_START = '202609010000'
DEFAULT_END = '202611302359'

CATEGORIES = '(cat:cs.CV OR cat:eess.IV)'
TUMOUR = (
    '(abs:"brain tumor" OR abs:"brain tumour" OR abs:glioma OR abs:glioblastoma '
    'OR abs:meningioma OR abs:BraTS)'
)


@dataclass(frozen=True)
class Group:
    name: str
    query: str
    limit: int
    why: str


GROUPS = [
    Group('tumour', TUMOUR, 60, 'Brain tumour papers: most should be relevant.'),
    Group(
        'brain_mri',
        f'abs:"brain MRI" ANDNOT {TUMOUR}',
        25,
        'Brain MRI without tumours (Alzheimer, stroke, ageing): near misses.',
    ),
    Group(
        'other_organ',
        'abs:segmentation AND abs:MRI ANDNOT abs:brain',
        25,
        'MRI segmentation of other organs (prostate, heart, knee): near misses.',
    ),
    Group(
        'explainability',
        '(abs:"Grad-CAM" OR abs:saliency) AND abs:medical',
        20,
        'Explainability in medical images: relevant when it helps label brain tumours.',
    ),
    Group(
        'far',
        'abs:"semantic segmentation" AND (abs:driving OR abs:urban OR abs:remote)',
        15,
        'Segmentation of street scenes or satellite images: far misses.',
    ),
]

COLUMNS = [
    'arxiv_id',
    'label',
    'note',
    'group',
    'published',
    'primary_category',
    'title',
    'abstract',
    'url',
]


def windowed(query, start, end):
    return f'({query}) AND {CATEGORIES} AND submittedDate:[{start} TO {end}]'


def collect(client, groups=GROUPS, start=DEFAULT_START, end=DEFAULT_END, on_group=None):
    """Rows for the CSV: each paper once, under the first group that found it."""
    rows = {}
    for group in groups:
        papers = client.search(windowed(group.query, start, end), max_results=group.limit)
        added = 0
        for paper in papers:
            if paper.arxiv_id in rows:
                continue
            rows[paper.arxiv_id] = {
                'arxiv_id': paper.arxiv_id,
                'label': '',
                'note': '',
                'group': group.name,
                'published': paper.published[:10],
                'primary_category': paper.primary_category,
                'title': paper.title,
                'abstract': paper.abstract,
                'url': f'https://arxiv.org/abs/{paper.arxiv_id}',
            }
            added += 1
        if on_group:
            on_group(group, len(papers), added)
    return list(rows.values())


def write_csv(rows, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig so Excel opens accents and symbols in titles correctly.
    with path.open('w', newline='', encoding='utf-8-sig') as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
