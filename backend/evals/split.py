"""Pick the 50 eval papers from the labelled candidates and split them.

From Laraib's review: about 20 of the 50 are relevant, spread evenly between the sets. Both
sets get the same share of relevant papers (40%):

    correction set: 20 papers, 8 relevant   (corrections are made on these)
    held-out set:   30 papers, 12 relevant  (accuracy is measured on these, never corrected)

The choice is random but seeded, so the same labels always give the same split. Within
relevant and not relevant, papers are spread across the candidate groups, so the held-out
set is not, by chance, all far misses.
"""

import csv
import random
from collections import defaultdict
from dataclasses import dataclass

RELEVANT = {'yes', 'y', 'relevant', '1', 'true'}
NOT_RELEVANT = {'no', 'n', 'not', 'not relevant', '0', 'false'}

CORRECTION_SIZE = 20
HELD_OUT_SIZE = 30
RELEVANT_IN_CORRECTION = 8
RELEVANT_IN_HELD_OUT = 12
DEFAULT_SEED = 2026


class SplitError(ValueError):
    pass


@dataclass(frozen=True)
class Counts:
    relevant: int
    not_relevant: int
    unlabelled: int
    unclear: list[str]  # arxiv ids whose label is neither yes nor no


def read_labelled(path):
    with path.open(newline='', encoding='utf-8-sig') as file:
        return list(csv.DictReader(file))


def label_of(row):
    value = (row.get('label') or '').strip().lower()
    if value in RELEVANT:
        return True
    if value in NOT_RELEVANT:
        return False
    return None


def count(rows):
    relevant = sum(1 for row in rows if label_of(row) is True)
    not_relevant = sum(1 for row in rows if label_of(row) is False)
    blank = sum(1 for row in rows if not (row.get('label') or '').strip())
    unclear = [
        row['arxiv_id']
        for row in rows
        if (row.get('label') or '').strip() and label_of(row) is None
    ]
    return Counts(relevant, not_relevant, blank, unclear)


def spread_pick(rows, how_many, rng):
    """`how_many` rows, taking from each group in turn so every group is represented."""
    by_group = defaultdict(list)
    for row in rows:
        by_group[row.get('group') or ''].append(row)
    for members in by_group.values():
        rng.shuffle(members)
    order = sorted(by_group)
    rng.shuffle(order)
    picked = []
    while len(picked) < how_many:
        for name in order:
            if by_group[name] and len(picked) < how_many:
                picked.append(by_group[name].pop())
    return picked


def make_split(rows, seed=DEFAULT_SEED):
    """The 50 eval rows, each with a `split` of "correction" or "held_out"."""
    counts = count(rows)
    if counts.unclear:
        raise SplitError(
            'These labels are not yes or no: '
            + ', '.join(counts.unclear[:10])
            + '. Use yes or no (or leave the label empty to leave the paper out).'
        )
    relevant_needed = RELEVANT_IN_CORRECTION + RELEVANT_IN_HELD_OUT
    others_needed = CORRECTION_SIZE + HELD_OUT_SIZE - relevant_needed
    if counts.relevant < relevant_needed or counts.not_relevant < others_needed:
        raise SplitError(
            f'Need at least {relevant_needed} papers labelled yes and {others_needed} labelled '
            f'no; found {counts.relevant} yes and {counts.not_relevant} no. Label more papers.'
        )

    rng = random.Random(seed)
    relevant = spread_pick([r for r in rows if label_of(r) is True], relevant_needed, rng)
    others = spread_pick([r for r in rows if label_of(r) is False], others_needed, rng)
    rng.shuffle(relevant)
    rng.shuffle(others)

    corrections = (
        relevant[:RELEVANT_IN_CORRECTION] + others[: CORRECTION_SIZE - RELEVANT_IN_CORRECTION]
    )
    held_out = (
        relevant[RELEVANT_IN_CORRECTION:] + others[CORRECTION_SIZE - RELEVANT_IN_CORRECTION :]
    )
    result = [{**row, 'split': 'correction'} for row in corrections]
    result += [{**row, 'split': 'held_out'} for row in held_out]
    return sorted(result, key=lambda row: (row['split'], row['arxiv_id']))


def write_split(rows, path):
    columns = ['arxiv_id', 'split', 'label', 'group', 'title', 'url', 'note']
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8-sig') as file:
        writer = csv.DictWriter(file, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def proportional_split(rows, correction_share=0.4, seed=DEFAULT_SEED):
    """Every labelled paper, split so both sets have the same share of relevant papers
    (Laraib's note), with `correction_share` of each answer in the correction set.

    For when there are fewer labels than the 50-paper plan needs: 22 yes and 27 no give a
    correction set of 9 + 11 and a held-out set of 13 + 16, both about 45% relevant.
    """
    counts = count(rows)
    if counts.unclear:
        raise SplitError('These labels are not yes or no: ' + ', '.join(counts.unclear[:10]))
    if counts.relevant < 4 or counts.not_relevant < 4:
        raise SplitError(
            f'Need at least 4 yes and 4 no; found {counts.relevant} yes and '
            f'{counts.not_relevant} no.'
        )
    rng = random.Random(seed)
    relevant = spread_pick([r for r in rows if label_of(r) is True], counts.relevant, rng)
    others = spread_pick([r for r in rows if label_of(r) is False], counts.not_relevant, rng)
    rng.shuffle(relevant)
    rng.shuffle(others)
    yes_in_correction = round(len(relevant) * correction_share)
    no_in_correction = round(len(others) * correction_share)
    corrections = relevant[:yes_in_correction] + others[:no_in_correction]
    held_out = relevant[yes_in_correction:] + others[no_in_correction:]
    result = [{**row, 'split': 'correction'} for row in corrections]
    result += [{**row, 'split': 'held_out'} for row in held_out]
    return sorted(result, key=lambda row: (row['split'], row['arxiv_id']))
