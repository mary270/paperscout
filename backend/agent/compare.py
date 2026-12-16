"""The compare_with_saved tool: how does an unclear paper compare with the papers the user
already kept, and with the ones they skipped?

It is the library search, split by the latest verdict (corrections included), with the
reason for each verdict. The judge uses it on the unclear path (scores 0.40 to 0.70):
concrete examples of what the user kept are a better guide than the topic text alone.
"""

KEPT_RESULTS = 3
SKIPPED_RESULTS = 2

TOOL = {
    'name': 'compare_with_saved',
    'description': (
        'Compare an unclear paper with the papers the researcher already kept and skipped. '
        "Pass the paper's title and abstract. Returns "
        '{"ok": true, "kept": [...], "skipped": [...], "kept_total": n}, each item with '
        '"arxiv_id", "title", "similarity" (0 to 1) and "reason" (why it was kept or '
        "skipped, sometimes in the researcher's own words). Use it for an unclear paper, "
        'before the final verdict. Read the reasons, not only the numbers: closer to kept '
        'papers whose reasons fit this paper supports keep; closer to skipped papers '
        'supports skip. With no kept papers yet, judge from the topic alone.'
    ),
    'parameters': {
        'type': 'object',
        'properties': {
            'text': {'type': 'string', 'description': "The paper's title and abstract."},
            'arxiv_id': {
                'type': 'string',
                'description': "The paper's arXiv id, so it is not compared with itself.",
            },
        },
        'required': ['text'],
        'additionalProperties': False,
    },
}


def item(match):
    return {
        'arxiv_id': match.arxiv_id,
        'title': match.title,
        'similarity': round(match.similarity, 3),
        'reason': match.reason,
    }


def run_tool(library, arguments):
    """Never raises: errors go back to the model as data."""
    arguments = arguments or {}
    text = arguments.get('text')
    if not isinstance(text, str) or not text.strip():
        return {'ok': False, 'error': 'The "text" argument must be the title and abstract.'}
    exclude = arguments.get('arxiv_id') or None
    try:
        kept = library.search(text, n_results=KEPT_RESULTS, exclude=exclude, decision='keep')
        skipped = library.search(text, n_results=SKIPPED_RESULTS, exclude=exclude, decision='skip')
        kept_total = library.count_with(decision='keep')
    except Exception as error:  # noqa: BLE001 - a storage failure goes back as data
        return {'ok': False, 'error': f'The saved papers could not be searched: {error}'}
    return {
        'ok': True,
        'kept': [item(m) for m in kept],
        'skipped': [item(m) for m in skipped],
        'kept_total': kept_total,
    }
