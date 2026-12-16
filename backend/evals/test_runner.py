"""The eval runner with a fake judge: phases, learning, resume, stopping, metrics."""

import tempfile
from pathlib import Path
from unittest import TestCase

from evals.runner import (
    EvalPaper,
    Memory,
    Results,
    StopRun,
    changed,
    metrics,
    pilot,
    run_eval,
)
from papers.library import memory_corrections, memory_library

PAPERS = [
    EvalPaper('c1', 'correction', True, '', 'Glioma'),
    EvalPaper('c2', 'correction', False, 'Stroke, not tumours.', 'Stroke'),
    EvalPaper('h1', 'held_out', True, '', 'Meningioma'),
    EvalPaper('h2', 'held_out', False, '', 'Roads'),
]


def new_memory():
    return Memory(memory_library(), memory_corrections())


class FakeJudge:
    """Keeps everything, unless the memory holds a correction (then it follows my labels)."""

    def __init__(self, stop_after=None):
        self.calls = []
        self.stop_after = stop_after

    def __call__(self, arxiv_id, memory):
        if self.stop_after is not None and len(self.calls) >= self.stop_after:
            raise StopRun('Rate limit reached')
        self.calls.append((arxiv_id, memory.corrections.count()))
        learned = memory.corrections.count() > 0
        decision = 'skip' if learned and arxiv_id == 'h2' else 'keep'
        return {
            'decision': decision,
            'score': 0.8 if decision == 'keep' else 0.2,
            'reason': 'Because.',
            'path': 'clear',
            'title': f'Title {arxiv_id}',
            'abstract': f'Abstract {arxiv_id}.',
            'tokens': 100,
            'latency_ms': 10,
            'rate_limit_wait_ms': 0,
        }


class RunnerTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'results.jsonl'

    def run_all(self, judge, **options):
        results = Results(self.path)
        run_eval(
            PAPERS, results, judge=judge, new_memory=new_memory, report=lambda line: None, **options
        )
        return results

    def test_phases_in_order_with_the_right_memory(self):
        judge = FakeJudge()

        results = self.run_all(judge)

        self.assertEqual([c[0] for c in judge.calls], ['c1', 'c2', 'h1', 'h2', 'h1', 'h2'])
        # c2 was judged keep but labelled no: one correction, used in "after" only.
        self.assertEqual([c[1] for c in judge.calls], [0, 0, 0, 0, 1, 1])
        self.assertEqual(
            [r['phase'] for r in results.records],
            ['correction'] * 2 + ['before'] * 2 + ['after'] * 2,
        )

    def test_the_correction_is_stored_with_my_note(self):
        memory = new_memory()
        memory.learn(
            PAPERS[1],
            {
                'arxiv_id': 'c2',
                'decision': 'keep',
                'reason': 'x',
                'title': 'Stroke',
                'abstract': 'Stroke lesions.',
            },
        )

        match = memory.corrections.search('Stroke lesions')[0]
        self.assertEqual(
            (match.model_said, match.user_said, match.note),
            ('keep', 'skip', 'Stroke, not tumours.'),
        )
        self.assertEqual(memory.library.search('Stroke')[0].decision, 'skip')

    def test_an_agreement_saves_the_paper_but_no_correction(self):
        memory = new_memory()
        memory.learn(
            PAPERS[0],
            {
                'arxiv_id': 'c1',
                'decision': 'keep',
                'reason': 'On topic.',
                'title': 'Glioma',
                'abstract': 'Gliomas.',
            },
        )

        self.assertEqual((memory.library.count(), memory.corrections.count()), (1, 0))

    def test_stops_and_resumes_with_the_same_memory(self):
        with self.assertRaises(StopRun):
            self.run_all(FakeJudge(stop_after=3))

        judge = FakeJudge()
        results = self.run_all(judge)

        self.assertEqual([c[0] for c in judge.calls], ['h2', 'h1', 'h2'])
        self.assertEqual(judge.calls[-1][1], 1)  # the correction was rebuilt from the file
        self.assertEqual(len(results.records), 6)

    def test_a_limit_judges_only_that_many(self):
        results = self.run_all(FakeJudge(), limit=2)

        self.assertEqual(len(results.records), 2)

    def test_metrics_and_changes(self):
        results = self.run_all(FakeJudge())

        before, after = metrics(results.of('before')), metrics(results.of('after'))
        self.assertEqual(
            (before['precision'], before['recall'], before['accuracy']), (0.5, 1.0, 0.5)
        )
        self.assertEqual((after['precision'], after['recall'], after['accuracy']), (1.0, 1.0, 1.0))
        self.assertEqual(
            changed(results.of('before'), results.of('after')),
            [
                {
                    'arxiv_id': 'h2',
                    'title': 'Title h2',
                    'label': 'no',
                    'before': 'keep 0.80',
                    'after': 'skip 0.20',
                    'now_right': True,
                },
            ],
        )

    def test_errors_are_counted_not_scored(self):
        records = [
            {'error': 'x', 'relevant': True},
            {'decision': 'keep', 'relevant': True, 'score': 0.9},
        ]

        m = metrics(records)

        self.assertEqual((m['papers'], m['errors'], m['tp'], m['recall']), (2, 1, 1, 1.0))


class PilotTests(TestCase):
    PAPERS = [
        EvalPaper('cy1', 'correction', True, '', ''),
        EvalPaper('cn1', 'correction', False, '', ''),
        EvalPaper('cn2', 'correction', False, '', ''),
        EvalPaper('cn3', 'correction', False, '', ''),
        EvalPaper('cn4', 'correction', False, '', ''),
        EvalPaper('y1', 'held_out', True, '', ''),
        EvalPaper('n1', 'held_out', False, '', ''),
        EvalPaper('y2', 'held_out', True, '', ''),
        EvalPaper('y3', 'held_out', True, '', ''),
        EvalPaper('n2', 'held_out', False, '', ''),
        EvalPaper('n3', 'held_out', False, '', ''),
    ]

    def chosen(self, **sizes):
        return [p.arxiv_id for p in pilot(self.PAPERS, **sizes)]

    def test_balanced_correction_set_and_held_out_set(self):
        self.assertEqual(
            self.chosen(correction_size=4, held_out_per_label=2),
            ['cy1', 'cn1', 'cn2', 'cn3', 'y1', 'y2', 'n1', 'n2'],
        )

    def test_fills_with_the_other_label_when_one_runs_short(self):
        # Only one relevant correction paper: the rest of the 4 are not relevant.
        self.assertEqual(
            self.chosen(correction_size=4, held_out_per_label=1)[:4], ['cy1', 'cn1', 'cn2', 'cn3']
        )

    def test_takes_up_to_half_relevant(self):
        papers = [EvalPaper(f'y{n}', 'correction', True, '', '') for n in range(5)] + [
            EvalPaper(f'n{n}', 'correction', False, '', '') for n in range(5)
        ]
        chosen = [p.arxiv_id for p in pilot(papers, correction_size=4, held_out_per_label=0)]
        self.assertEqual(chosen, ['y0', 'y1', 'n0', 'n1'])
