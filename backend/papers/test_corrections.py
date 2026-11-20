"""Corrections through the API: the user verdict, the memory, the library, the list."""

import io
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from . import services
from .models import Correction, Paper, Verdict
from .test_api import make_paper
from .test_support import FreshLibrary

TOPIC = 'Brain tumor segmentation in MRI.'


@override_settings(RESEARCH_TOPIC=TOPIC)
class CorrectTests(FreshLibrary, TestCase):
    def correct(self, paper, decision, note=None):
        body = {'decision': decision}
        if note is not None:
            body['note'] = note
        return self.client.post(
            reverse('papers:paper-correct', args=[paper.pk]), body, content_type='application/json'
        )

    def test_a_correction_becomes_the_verdict_and_keeps_the_models(self):
        paper = make_paper('2611.00003', decision='keep', score=0.81, title='Stroke lesions')

        response = self.correct(paper, 'skip', '  Brain MRI, but stroke, not tumours.  ')

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body['verdict']['source'], 'user')
        self.assertEqual((body['verdict']['decision'], body['verdict']['score']), ('skip', 0.0))
        self.assertEqual(body['verdict']['reason'], 'Brain MRI, but stroke, not tumours.')
        self.assertEqual(body['verdict']['provider'], 'you')
        self.assertEqual(body['model_verdict']['decision'], 'keep')
        self.assertEqual(body['model_verdict']['score'], 0.81)

        correction = Correction.objects.get()
        self.assertEqual(correction.note, 'Brain MRI, but stroke, not tumours.')
        self.assertEqual(correction.corrected.decision, 'keep')
        self.assertEqual(correction.verdict.topic, TOPIC)

    def test_without_a_note_the_reason_says_who_decided(self):
        paper = make_paper('2611.00003', decision='skip', score=0.2)

        body = self.correct(paper, 'keep').json()

        self.assertEqual(body['verdict']['reason'], 'Corrected by you: keep.')
        self.assertEqual(body['verdict']['score'], 1.0)

    def test_the_correction_is_remembered_for_similar_papers(self):
        paper = make_paper('2611.00003', decision='keep', title='Stroke lesion segmentation')

        self.correct(paper, 'skip', 'Stroke, not tumours.')

        match = self.corrections.search('Stroke lesion segmentation')[0]
        self.assertEqual(match.arxiv_id, '2611.00003')
        self.assertEqual(
            (match.model_said, match.user_said, match.note),
            ('keep', 'skip', 'Stroke, not tumours.'),
        )

    def test_the_library_records_the_corrected_decision(self):
        paper = make_paper('2611.00003', decision='keep', title='Stroke lesion segmentation')

        self.correct(paper, 'skip')

        self.assertEqual(self.library.search('Stroke lesion segmentation')[0].decision, 'skip')

    def test_correcting_back_keeps_the_models_original_answer(self):
        paper = make_paper('2611.00003', decision='keep', title='Stroke lesion segmentation')
        self.correct(paper, 'skip')

        body = self.correct(paper, 'keep', 'Changed my mind.').json()

        self.assertEqual(body['verdict']['decision'], 'keep')
        self.assertEqual(body['model_verdict']['decision'], 'keep')
        self.assertEqual(Correction.objects.count(), 2)
        latest = self.corrections.search('Changed my mind Stroke lesion segmentation')
        self.assertEqual({m.model_said for m in latest}, {'keep'})

    def test_the_list_and_its_filter_use_the_corrected_decision(self):
        paper = make_paper('2611.00003', decision='keep')
        self.correct(paper, 'skip')

        listed = self.client.get(reverse('papers:paper-list'), {'decision': 'skip'}).json()
        kept = self.client.get(reverse('papers:paper-list'), {'decision': 'keep'}).json()

        self.assertEqual([p['arxiv_id'] for p in listed['results']], ['2611.00003'])
        self.assertEqual(kept['count'], 0)

    def test_an_uncorrected_paper_has_no_model_verdict_field_set(self):
        paper = make_paper('2611.00003')

        body = self.client.get(reverse('papers:paper-detail', args=[paper.pk])).json()

        self.assertIsNone(body['model_verdict'])
        self.assertEqual(body['verdict']['source'], 'model')

    def test_refuses_the_same_decision(self):
        paper = make_paper('2611.00003', decision='keep')

        response = self.correct(paper, 'keep')

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'The paper is already marked keep.')
        self.assertFalse(Correction.objects.exists())

    def test_refuses_bad_input(self):
        paper = make_paper('2611.00003', decision='keep')
        cases = {
            'decision': ({'decision': 'maybe'}, 'must be keep or skip'),
            'missing decision': ({}, 'This field is required'),
            'long note': ({'decision': 'skip', 'note': 'x' * 501}, 'under 500 characters'),
        }
        for name, (body, message) in cases.items():
            with self.subTest(name):
                response = self.client.post(
                    reverse('papers:paper-correct', args=[paper.pk]),
                    body,
                    content_type='application/json',
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['kind'], 'invalid_correction')
                self.assertIn(message, response.json()['error'])

    def test_a_paper_without_a_verdict(self):
        paper = make_paper('2611.00003')
        paper.verdicts.all().delete()

        response = self.correct(paper, 'skip')

        self.assertEqual(response.status_code, 400)
        self.assertIn('no verdict', response.json()['error'])

    def test_missing_paper(self):
        response = self.client.post(
            reverse('papers:paper-correct', args=[999]),
            {'decision': 'skip'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 404)

    def test_a_broken_memory_does_not_lose_the_correction(self):
        broken = mock.Mock()
        broken.add.side_effect = RuntimeError('chroma is down')
        paper = make_paper('2611.00003', decision='keep')

        with (
            mock.patch.object(services, 'make_corrections', return_value=broken),
            self.assertLogs('papers.services', 'ERROR'),
        ):
            response = self.correct(paper, 'skip')

        self.assertEqual(response.status_code, 201)
        self.assertTrue(Correction.objects.exists())


class CorrectionsSyncTests(FreshLibrary, TestCase):
    def test_sync_rebuilds_the_corrections_memory(self):
        paper = make_paper('2611.00003', decision='keep', title='Stroke lesion segmentation')
        services.correct_paper(Paper.objects.get(pk=paper.pk), 'skip', 'Stroke, not tumours.')
        self.corrections.remove(Correction.objects.get().id)
        self.corrections.add(
            correction_id=999,
            arxiv_id='x',
            title='Deleted',
            abstract='Gone.',
            model_said='keep',
            user_said='skip',
        )
        out = io.StringIO()

        call_command('library', 'sync', stdout=out)

        self.assertIn(
            'Corrections memory has 1 correction(s): 1 added or updated, 1 removed.', out.getvalue()
        )
        self.assertEqual(self.corrections.ids(), {str(Correction.objects.get().id)})

    def test_corrections_subcommand_shows_what_changed(self):
        paper = make_paper('2611.00003', decision='keep', title='Stroke lesion segmentation')
        services.correct_paper(Paper.objects.get(pk=paper.pk), 'skip', 'Stroke, not tumours.')
        out = io.StringIO()

        call_command('library', 'corrections', 'stroke lesion segmentation', stdout=out)

        self.assertIn('model keep -> you skip', out.getvalue())
        self.assertIn('"Stroke, not tumours."', out.getvalue())

    def test_corrections_subcommand_with_none_yet(self):
        out = io.StringIO()

        call_command('library', 'corrections', 'glioma', stdout=out)

        self.assertIn('No corrections yet', out.getvalue())


class VerdictSourceTests(TestCase):
    def test_model_verdicts_are_the_default(self):
        self.assertEqual(Verdict._meta.get_field('source').default, Verdict.MODEL)
