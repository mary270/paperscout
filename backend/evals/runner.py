"""The eval: does PaperScout keep the right papers, and do my corrections help?

Three phases, on the split in eval/eval_set.csv:

    correction  The agent judges the correction-set papers, one by one, with a memory that
                grows like real use: each paper is saved with MY label as its decision, and
                where the agent disagreed with my label, a correction is recorded (as if I
                had clicked "Wrong?").
    before      The agent judges the held-out papers with an EMPTY memory.
    after       The same held-out papers, with the memory built in the correction phase.

Held-out papers are never added to memory, so "before" and "after" differ only by that
memory. Everything runs in a temporary in-memory ChromaDB with the real embedding model:
my real reading list is never touched.

Results are saved after every paper (one JSON line each), so a run stopped by Groq's daily
limit resumes where it stopped. The memory for "after" is rebuilt from the saved
correction-phase results, so it is the same after a restart.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from .split import label_of, read_labelled

PHASES = ('correction', 'before', 'after')


@dataclass(frozen=True)
class EvalPaper:
    arxiv_id: str
    split: str  # correction or held_out
    relevant: bool  # my label
    note: str
    title: str


def load_eval_set(path):
    papers = []
    for row in read_labelled(path):
        label = label_of(row)
        if label is None:
            continue
        papers.append(
            EvalPaper(
                row['arxiv_id'], row['split'], label, row.get('note', ''), row.get('title', '')
            )
        )
    return papers


def pilot(papers, correction_size=10, held_out_per_label=5):
    """The small eval Groq's free tier can finish in a day or two.

    Correction set: up to half of `correction_size` relevant papers, the rest not relevant,
    so the agent can be corrected both ways. Held-out set: `held_out_per_label` of each
    label, so it is balanced. Papers are taken in the eval set's order, so the choice is
    fixed and not picked by results.
    """

    def first(split, relevant, count):
        return [p for p in papers if p.split == split and p.relevant == relevant][:count]

    relevant = first('correction', True, correction_size // 2)
    chosen = relevant + first('correction', False, correction_size - len(relevant))
    for label in (True, False):
        chosen += first('held_out', label, held_out_per_label)
    return chosen


def correction_note(paper):
    """The note stored with a correction: mine when I wrote one, otherwise plain words."""
    if paper.note.strip():
        return paper.note.strip()
    return (
        'The researcher marked this paper relevant to their topic.'
        if paper.relevant
        else 'The researcher marked this paper not relevant to their topic.'
    )


class Memory:
    """A temporary library and corrections memory for one phase."""

    def __init__(self, library, corrections):
        self.library = library
        self.corrections = corrections
        self.next_correction = 1

    def learn(self, paper, record):
        """After a correction-set paper: save it with my label, and correct the agent when
        it disagreed. `record` is that paper's result (it has the fetched title/abstract)."""
        if record.get('error') or not record.get('abstract'):
            return
        decision = 'keep' if paper.relevant else 'skip'
        agreed = record['decision'] == decision
        self.library.add(
            arxiv_id=record['arxiv_id'],
            title=record['title'],
            abstract=record['abstract'],
            decision=decision,
            reason=record['reason'] if agreed else correction_note(paper),
        )
        if not agreed:
            self.corrections.add(
                correction_id=self.next_correction,
                arxiv_id=record['arxiv_id'],
                title=record['title'],
                abstract=record['abstract'],
                model_said=record['decision'],
                user_said=decision,
                note=correction_note(paper),
            )
            self.next_correction += 1


class Results:
    """The JSON-lines results file: one record per (phase, paper)."""

    def __init__(self, path):
        self.path = Path(path)
        self.records = []
        if self.path.exists():
            with self.path.open(encoding='utf-8') as file:
                self.records = [json.loads(line) for line in file if line.strip()]

    def done(self, phase, arxiv_id):
        return any(r['phase'] == phase and r['arxiv_id'] == arxiv_id for r in self.records)

    def of(self, phase):
        return [r for r in self.records if r['phase'] == phase]

    def add(self, record):
        self.records.append(record)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open('a', encoding='utf-8') as file:
            file.write(json.dumps(record, ensure_ascii=False) + '\n')


class StopRun(Exception):
    """Groq's daily limit: stop now, resume later. Nothing is recorded for the paper."""


def run_eval(papers, results, *, judge, new_memory, phases=PHASES, report=print, limit=None):
    """Run the phases, skipping papers already in `results`.

    judge(arxiv_id, memory) -> record dict (decision, score, path, ...) or raises StopRun
    new_memory() -> an empty Memory
    """
    correction_set = [p for p in papers if p.split == 'correction']
    held_out = [p for p in papers if p.split == 'held_out']

    # The correction-phase memory, rebuilt from saved results before continuing.
    learned = new_memory()
    for paper in correction_set:
        for record in results.of('correction'):
            if record['arxiv_id'] == paper.arxiv_id:
                learned.learn(paper, record)

    plan = {
        'correction': (correction_set, learned),
        'before': (held_out, None),
        'after': (held_out, learned),
    }
    ran = 0
    for phase in phases:
        group, memory = plan[phase]
        empty = new_memory() if phase == 'before' else None
        for number, paper in enumerate(group, 1):
            if results.done(phase, paper.arxiv_id):
                continue
            if limit is not None and ran >= limit:
                return
            record = judge(paper.arxiv_id, memory or empty)
            record.update(phase=phase, arxiv_id=paper.arxiv_id, relevant=paper.relevant)
            results.add(record)
            ran += 1
            if phase == 'correction':
                learned.learn(paper, record)
            correct = record.get('decision') == ('keep' if paper.relevant else 'skip')
            report(
                f'{phase:<10} {number:>2}/{len(group)} {paper.arxiv_id}  label '
                f'{"yes" if paper.relevant else "no ":<3}  ->  '
                + (
                    f'ERROR {record["error"][:60]}'
                    if record.get('error')
                    else f'{record["decision"]} {record["score"]:.2f} ({record["path"]})'
                    f'{"" if correct else "  WRONG"}'
                )
            )


def metrics(records):
    """Precision, recall, F1 and accuracy for "keep" as the positive answer."""
    judged = [r for r in records if not r.get('error')]
    tp = sum(1 for r in judged if r['decision'] == 'keep' and r['relevant'])
    fp = sum(1 for r in judged if r['decision'] == 'keep' and not r['relevant'])
    fn = sum(1 for r in judged if r['decision'] == 'skip' and r['relevant'])
    tn = sum(1 for r in judged if r['decision'] == 'skip' and not r['relevant'])
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        'papers': len(records),
        'errors': len(records) - len(judged),
        'tp': tp,
        'fp': fp,
        'fn': fn,
        'tn': tn,
        'precision': round(precision, 3),
        'recall': round(recall, 3),
        'f1': round(f1, 3),
        'accuracy': round((tp + tn) / len(judged), 3) if judged else 0.0,
        'unclear_paths': sum(1 for r in judged if r.get('path') == 'unclear'),
        'fallback_used': sum(1 for r in judged if r.get('fallback_used')),
        'tokens': sum(r.get('tokens', 0) for r in records),
        'seconds': round(sum(r.get('latency_ms', 0) for r in records) / 1000, 1),
        'rate_limit_wait_seconds': round(
            sum(r.get('rate_limit_wait_ms', 0) for r in records) / 1000, 1
        ),
    }


def changed(before, after):
    """Held-out papers whose decision changed from before to after, with my label."""
    by_id = {r['arxiv_id']: r for r in before if not r.get('error')}
    changes = []
    for record in after:
        old = by_id.get(record['arxiv_id'])
        if old is None or record.get('error') or old['decision'] == record['decision']:
            continue
        changes.append(
            {
                'arxiv_id': record['arxiv_id'],
                'title': record.get('title', ''),
                'label': 'yes' if record['relevant'] else 'no',
                'before': f'{old["decision"]} {old["score"]:.2f}',
                'after': f'{record["decision"]} {record["score"]:.2f}',
                'now_right': record['decision'] == ('keep' if record['relevant'] else 'skip'),
            }
        )
    return changes
