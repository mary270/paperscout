"""The labelling page: the queue order, saving labels safely, and the debug-only API."""

import json
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from evals.candidates import write_csv
from evals.labelling import LabelError, progress, queue, save_label
from evals.split import read_labelled


def row(arxiv_id, group, label=''):
    return {
        'arxiv_id': arxiv_id,
        'label': label,
        'note': '',
        'group': group,
        'published': '2026-10-01',
        'primary_category': 'eess.IV',
        'title': f'Title {arxiv_id}',
        'abstract': 'An abstract.',
        'url': f'https://arxiv.org/abs/{arxiv_id}',
    }


ROWS = [
    row('1', 'tumour'),
    row('2', 'tumour'),
    row('3', 'tumour', 'yes'),
    row('4', 'brain_mri'),
    row('5', 'far'),
    row('6', 'far', 'no'),
]


class QueueTests(SimpleTestCase):
    def test_starts_with_the_group_with_fewest_labels_then_takes_turns(self):
        # brain_mri has no labels yet, tumour and far have one each.
        self.assertEqual([r['arxiv_id'] for r in queue(ROWS)], ['4', '1', '5', '2'])

    def test_after_an_answer_the_next_paper_comes_from_another_group(self):
        answered = [dict(r, label='yes') if r['arxiv_id'] == '4' else r for r in ROWS]

        self.assertEqual(queue(answered)[0]['arxiv_id'], '1')

    def test_progress(self):
        self.assertEqual(progress(ROWS), {'yes': 1, 'no': 1, 'left': 4, 'total': 6})


class SaveTests(SimpleTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'candidates.csv'
        write_csv(ROWS, self.path)

    def test_saves_a_label_and_a_note(self):
        save_label(self.path, '4', 'YES', '  Brain MRI with tumours.  ')

        saved = {r['arxiv_id']: r for r in read_labelled(self.path)}
        self.assertEqual(
            (saved['4']['label'], saved['4']['note']), ('yes', 'Brain MRI with tumours.')
        )
        self.assertEqual(saved['1']['label'], '')  # nothing else changed
        self.assertEqual(len(saved), 6)

    def test_an_empty_label_undoes_and_keeps_the_note_when_none_is_given(self):
        save_label(self.path, '4', 'no', 'A note.')
        save_label(self.path, '4', '', None)

        saved = {r['arxiv_id']: r for r in read_labelled(self.path)}
        self.assertEqual((saved['4']['label'], saved['4']['note']), ('', 'A note.'))

    def test_refuses_other_labels_and_unknown_papers(self):
        with self.assertRaisesRegex(LabelError, 'yes or no'):
            save_label(self.path, '4', 'maybe')
        with self.assertRaisesRegex(LabelError, 'not in the candidates'):
            save_label(self.path, '99', 'yes')

    def test_no_temporary_file_is_left_behind(self):
        save_label(self.path, '4', 'yes')

        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ['candidates.csv'])


class LabelApiTests(SimpleTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'candidates.csv'
        write_csv(ROWS, self.path)
        settings = override_settings(DEBUG=True, EVAL_CANDIDATES=self.path)
        settings.enable()
        self.addCleanup(settings.disable)

    def post(self, body, query=''):
        return self.client.post(
            f'/label/api/{query}', json.dumps(body), content_type='application/json'
        )

    def test_the_page_and_the_next_paper(self):
        self.assertContains(self.client.get('/label/'), 'Label the eval papers')

        data = self.client.get('/label/api/').json()

        self.assertEqual(data['paper']['arxiv_id'], '4')
        self.assertEqual(data['progress']['left'], 4)

    def test_answering_moves_to_the_next_paper(self):
        data = self.post({'arxiv_id': '4', 'label': 'yes', 'note': ''}).json()

        self.assertEqual(data['paper']['arxiv_id'], '1')
        self.assertEqual(data['progress']['yes'], 2)
        self.assertEqual(data['last'], {'arxiv_id': '4', 'label': 'yes'})

    def test_skipped_papers_are_not_offered_again(self):
        data = self.client.get('/label/api/', {'skip': '4,1'}).json()

        self.assertEqual(data['paper']['arxiv_id'], '5')

    def test_bad_answers(self):
        self.assertEqual(self.post({'arxiv_id': '1', 'label': 'maybe'}).status_code, 400)
        self.assertEqual(
            self.client.post(
                '/label/api/', 'not json', content_type='application/json'
            ).status_code,
            400,
        )

    def test_all_labelled(self):
        for arxiv_id in ('1', '2', '4', '5'):
            data = self.post({'arxiv_id': arxiv_id, 'label': 'no'}).json()

        self.assertIsNone(data['paper'])

    def test_only_in_debug(self):
        with override_settings(DEBUG=False):
            self.assertEqual(self.client.get('/label/').status_code, 404)
            self.assertEqual(self.client.get('/label/api/').status_code, 404)
