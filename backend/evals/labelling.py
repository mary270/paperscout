"""Labelling the eval candidates, one paper at a time: the logic behind the /label/ page.

The labels are mine, written into eval/candidates.csv (the file eval_split reads). Papers
are offered round-robin across the candidate groups, so a short session already gives a
mix of likely-relevant papers and near misses. The group is only where a paper came from,
never a hint about the answer, so the page shows it small.
"""

import os
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from .candidates import COLUMNS, write_csv
from .split import label_of, read_labelled

ANSWERS = {'yes', 'no', ''}  # '' clears a label (undo)


class LabelError(ValueError):
    pass


def queue(rows):
    """Unlabelled rows, one from each group in turn, starting with the group that has the
    fewest labels so far. The queue is rebuilt after every answer, so always starting
    from the first group would show tumour papers again and again."""
    by_group = defaultdict(list)
    labelled = Counter()
    order = []
    for row in rows:
        group = row.get('group') or ''
        if group not in by_group:
            order.append(group)
            by_group[group]  # noqa: B018 - register the group in order of appearance
        if (row.get('label') or '').strip():
            labelled[group] += 1
        else:
            by_group[group].append(row)
    position = {group: index for index, group in enumerate(order)}
    order.sort(key=lambda group: (labelled[group], position[group]))
    mixed = []
    while any(by_group[g] for g in order):
        for group in order:
            if by_group[group]:
                mixed.append(by_group[group].pop(0))
    return mixed


def progress(rows):
    counts = Counter(label_of(row) for row in rows)
    return {
        'yes': counts[True],
        'no': counts[False],
        'left': sum(1 for row in rows if not (row.get('label') or '').strip()),
        'total': len(rows),
    }


def save_label(path, arxiv_id, label, note=''):
    """Set one paper's label (and note), rewriting the CSV safely. Returns the new rows."""
    label = (label or '').strip().lower()
    if label not in ANSWERS:
        raise LabelError('The label must be yes or no.')
    rows = read_labelled(path)
    matches = [row for row in rows if row['arxiv_id'] == arxiv_id]
    if not matches:
        raise LabelError(f'{arxiv_id} is not in the candidates.')
    matches[0]['label'] = label
    if note is not None:
        matches[0]['note'] = (note or '').strip()[:300]
    write_atomically(rows, Path(path))
    return rows


def write_atomically(rows, path):
    """Write to a temporary file, then replace: a crash never leaves a half-written CSV."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix='.csv')
    os.close(handle)
    try:
        write_csv(
            [{column: row.get(column, '') for column in COLUMNS} for row in rows], Path(temporary)
        )
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
