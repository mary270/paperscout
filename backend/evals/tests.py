import csv
import io
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from unittest import TestCase

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from agent.arxiv import Paper
from evals.candidates import COLUMNS, GROUPS, Group, collect, windowed, write_csv
from evals.split import (
    CORRECTION_SIZE,
    HELD_OUT_SIZE,
    SplitError,
    count,
    label_of,
    make_split,
    read_labelled,
    write_split,
)


def paper(arxiv_id, title='A paper'):
    return Paper(
        arxiv_id=arxiv_id,
        version=1,
        title=title,
        authors=['A'],
        abstract='An abstract.',
        primary_category='eess.IV',
        categories=['eess.IV'],
        published='2026-10-05T10:00:00Z',
        updated='2026-10-05T10:00:00Z',
        abs_url=f'https://arxiv.org/abs/{arxiv_id}v1',
        pdf_url=f'https://arxiv.org/pdf/{arxiv_id}v1',
    )


class FakeSearch:
    def __init__(self, results):
        self.results = results  # query fragment -> papers
        self.queries = []

    def search(self, query, max_results):
        self.queries.append((query, max_results))
        for fragment, papers in self.results.items():
            if fragment in query:
                return papers
        return []


class CandidateTests(TestCase):
    def test_every_query_is_limited_to_the_window_and_categories(self):
        query = windowed('abs:glioma', '202609010000', '202611302359')

        self.assertEqual(
            query,
            '(abs:glioma) AND (cat:cs.CV OR cat:eess.IV) '
            'AND submittedDate:[202609010000 TO 202611302359]',
        )

    def test_collects_each_paper_once_under_its_first_group(self):
        groups = [Group('tumour', 'abs:glioma', 5, ''), Group('near', 'abs:brain', 5, '')]
        client = FakeSearch(
            {
                'abs:glioma': [paper('2610.00001'), paper('2610.00002')],
                'abs:brain': [paper('2610.00002'), paper('2610.00003')],
            }
        )
        reports = []

        rows = collect(
            client, groups, on_group=lambda g, found, added: reports.append((g.name, found, added))
        )

        self.assertEqual(
            [(r['arxiv_id'], r['group']) for r in rows],
            [
                ('2610.00001', 'tumour'),
                ('2610.00002', 'tumour'),
                ('2610.00003', 'near'),
            ],
        )
        self.assertEqual(reports, [('tumour', 2, 2), ('near', 2, 1)])
        self.assertEqual([limit for _, limit in client.queries], [5, 5])

    def test_rows_are_ready_to_label(self):
        rows = collect(
            FakeSearch({'abs:glioma': [paper('2610.00001', 'Glioma MRI')]}),
            [Group('t', 'abs:glioma', 1, '')],
        )

        row = rows[0]
        self.assertEqual(list(row), COLUMNS)
        self.assertEqual((row['label'], row['note']), ('', ''))
        self.assertEqual(row['published'], '2026-10-05')
        self.assertEqual(row['url'], 'https://arxiv.org/abs/2610.00001')

    def test_groups_include_near_misses(self):
        self.assertEqual(
            [g.name for g in GROUPS],
            ['tumour', 'brain_mri', 'other_organ', 'explainability', 'far'],
        )

    def test_csv_round_trip_keeps_non_ascii_titles(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'eval' / 'candidates.csv'
            rows = collect(
                FakeSearch({'q': [paper('2610.00001', 'Méningiome — segmentation')]}),
                [Group('t', 'q', 1, '')],
            )

            write_csv(rows, path)

            self.assertTrue(path.read_bytes().startswith(b'\xef\xbb\xbf'))  # BOM for Excel
            self.assertEqual(read_labelled(path)[0]['title'], 'Méningiome — segmentation')


def labelled_rows(relevant=24, not_relevant=40, groups=('tumour', 'brain_mri', 'far')):
    rows = []
    for number in range(relevant):
        rows.append(
            {
                'arxiv_id': f'2610.{number:05d}',
                'label': 'yes',
                'group': groups[number % len(groups)],
            }
        )
    for number in range(not_relevant):
        rows.append(
            {'arxiv_id': f'2611.{number:05d}', 'label': 'no', 'group': groups[number % len(groups)]}
        )
    return rows


class SplitTests(TestCase):
    def test_sizes_and_relevant_share(self):
        split = make_split(labelled_rows())

        table = Counter((row['split'], label_of(row)) for row in split)
        self.assertEqual(table[('correction', True)], 8)
        self.assertEqual(table[('correction', False)], 12)
        self.assertEqual(table[('held_out', True)], 12)
        self.assertEqual(table[('held_out', False)], 18)
        self.assertEqual(len(split), CORRECTION_SIZE + HELD_OUT_SIZE)

    def test_no_paper_is_in_both_sets(self):
        split = make_split(labelled_rows())

        ids = [row['arxiv_id'] for row in split]
        self.assertEqual(len(ids), len(set(ids)))

    def test_same_labels_and_seed_give_the_same_split(self):
        first = make_split(labelled_rows(), seed=7)
        second = make_split(labelled_rows(), seed=7)
        other = make_split(labelled_rows(), seed=8)

        self.assertEqual(first, second)
        self.assertNotEqual(first, other)

    def test_every_group_is_used(self):
        split = make_split(labelled_rows())

        self.assertEqual({row['group'] for row in split}, {'tumour', 'brain_mri', 'far'})

    def test_too_few_relevant_papers(self):
        with self.assertRaisesRegex(SplitError, 'found 19 yes and 40 no'):
            make_split(labelled_rows(relevant=19))

    def test_too_few_other_papers(self):
        with self.assertRaisesRegex(SplitError, 'found 24 yes and 29 no'):
            make_split(labelled_rows(not_relevant=29))

    def test_labels_are_read_loosely_but_unclear_ones_are_refused(self):
        self.assertTrue(label_of({'label': ' Yes '}))
        self.assertTrue(label_of({'label': 'relevant'}))
        self.assertFalse(label_of({'label': 'N'}))
        self.assertIsNone(label_of({'label': ''}))
        rows = labelled_rows() + [{'arxiv_id': '2609.00001', 'label': 'maybe', 'group': 'far'}]

        with self.assertRaisesRegex(SplitError, '2609.00001'):
            make_split(rows)

    def test_unlabelled_rows_are_left_out(self):
        rows = labelled_rows() + [{'arxiv_id': '2609.00001', 'label': '', 'group': 'far'}]

        split = make_split(rows)

        self.assertEqual(count(rows).unlabelled, 1)
        self.assertNotIn('2609.00001', [row['arxiv_id'] for row in split])


class EvalSplitCommandTests(SimpleTestCase):
    def test_writes_the_split_and_reports_it(self):
        with tempfile.TemporaryDirectory() as directory:
            labels = Path(directory) / 'candidates.csv'
            out = Path(directory) / 'eval_set.csv'
            with labels.open('w', newline='', encoding='utf-8-sig') as file:
                writer = csv.DictWriter(file, fieldnames=['arxiv_id', 'label', 'group'])
                writer.writeheader()
                writer.writerows(labelled_rows())
            stdout = io.StringIO()

            call_command('eval_split', labels=labels, out=out, stdout=stdout)

            self.assertIn('24 yes, 40 no, 0 not labelled yet', stdout.getvalue())
            self.assertIn('correction  20 papers:  8 relevant, 12 not', stdout.getvalue())
            self.assertIn('held_out    30 papers: 12 relevant, 18 not', stdout.getvalue())
            written = read_labelled(out)
            self.assertEqual(len(written), 50)
            self.assertEqual(list(written[0])[:3], ['arxiv_id', 'split', 'label'])

    def test_says_what_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            labels = Path(directory) / 'candidates.csv'
            write_split(labelled_rows(relevant=3), labels)

            with self.assertRaisesRegex(CommandError, 'Label more papers'):
                call_command(
                    'eval_split', labels=labels, out=Path(directory) / 'o.csv', stdout=io.StringIO()
                )

    def test_missing_file(self):
        with self.assertRaisesRegex(CommandError, 'eval_candidates'):
            call_command('eval_split', labels=Path('no-such-file.csv'), stdout=io.StringIO())


class EvalCandidatesCommandTests(SimpleTestCase):
    def test_refuses_to_overwrite_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            existing = Path(directory) / 'candidates.csv'
            existing.write_text('arxiv_id,label\n2610.00001,yes\n', encoding='utf-8')

            with self.assertRaisesRegex(CommandError, 'may hold your labels'):
                call_command('eval_candidates', out=existing, stdout=io.StringIO())

            self.assertIn('yes', existing.read_text(encoding='utf-8'))


class E2ESettingsTests(SimpleTestCase):
    def test_e2e_fakes_are_refused_outside_debug(self):
        backend = Path(__file__).resolve().parent.parent
        result = subprocess.run(
            [sys.executable, '-c', 'import config.settings'],
            cwd=backend,
            env={
                **os.environ,
                'DJANGO_DEBUG': 'false',
                'DJANGO_SECRET_KEY': 'x' * 50,
                'PAPERSCOUT_E2E': 'true',
            },
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('PAPERSCOUT_E2E=true is only allowed with DJANGO_DEBUG=true', result.stderr)
