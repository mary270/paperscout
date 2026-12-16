"""Tests for /api/v1/papers/. The model and arXiv are the scripted fakes from the judge
tests, swapped in through papers.services, so no request leaves the machine."""

from datetime import timedelta
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from agent import arxiv
from agent.tests.test_judge import PAPER, FakeArxiv, FakeModel, answer
from llm import ModelError

from . import services
from .models import Paper, Verdict
from .test_support import FreshLibrary, agent_turns

TOPIC = 'Brain tumor segmentation in MRI.'
SKIP = {
    'decision': 'skip',
    'score': 0.05,
    'reason': 'Street scene segmentation, with no medical images or brain tumors.',
}


def make_paper(arxiv_id, decision='keep', score=0.9, title=None, age_minutes=0):
    paper = Paper.objects.create(
        arxiv_id=arxiv_id,
        version=1,
        title=title or f'Paper {arxiv_id}',
        authors=['Ada Example'],
        abstract='An abstract.',
        primary_category='cs.CV',
        categories=['cs.CV'],
        abs_url=f'https://arxiv.org/abs/{arxiv_id}v1',
        pdf_url=f'https://arxiv.org/pdf/{arxiv_id}v1',
    )
    Verdict.objects.create(
        paper=paper,
        decision=decision,
        score=score,
        reason='A reason that is long enough.',
        topic=TOPIC,
        provider='groq',
        model='m',
    )
    if age_minutes:
        Paper.objects.filter(pk=paper.pk).update(
            created_at=timezone.now() - timedelta(minutes=age_minutes)
        )
    return paper


@override_settings(RESEARCH_TOPIC=TOPIC)
class PasteTests(FreshLibrary, TestCase):
    url = reverse('papers:paper-list')

    def paste(self, text, *answers, arxiv_client=None):
        self.model = FakeModel(*answers)
        self.arxiv = arxiv_client or FakeArxiv()
        with (
            mock.patch.object(services, 'make_model', return_value=self.model),
            mock.patch.object(services, 'make_arxiv_client', return_value=self.arxiv),
        ):
            return self.client.post(self.url, {'paper': text}, content_type='application/json')

    def test_judges_and_saves_a_new_paper(self):
        response = self.paste('https://arxiv.org/abs/2410.01234', *agent_turns())

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertFalse(body['already_saved'])
        self.assertEqual(body['arxiv_id'], '2410.01234')
        self.assertEqual(body['title'], PAPER.title)
        self.assertEqual(body['authors'], PAPER.authors)
        self.assertEqual(body['verdict']['decision'], 'keep')
        self.assertEqual(body['verdict']['score'], 0.92)
        self.assertEqual(body['verdict']['provider'], 'fake')
        # Four model calls (fetch, topic, search, verdict), 400 input tokens each.
        self.assertEqual(body['verdict']['input_tokens'], 1600)
        self.assertEqual(body['verdict']['path'], 'clear')
        self.assertFalse(body['verdict']['fallback_used'])

        paper = Paper.objects.get()
        self.assertEqual(paper.published.year, 2024)
        verdict = paper.verdicts.get()
        self.assertEqual((verdict.topic, verdict.attempts), (TOPIC, 4))
        self.assertEqual(len(verdict.run_id), 12)

    def test_records_every_model_call_including_a_text_answer(self):
        self.paste('2410.01234', answer(text='keep it'), *agent_turns())

        verdict = Verdict.objects.get()
        # One text answer (500 tokens) and the four agent calls (400 each).
        self.assertEqual((verdict.attempts, verdict.input_tokens), (5, 2100))

    def test_a_saved_paper_comes_back_without_a_model_call(self):
        make_paper('2410.01234', title='Saved before')

        response = self.paste('https://arxiv.org/abs/2410.01234v3')

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['already_saved'])
        self.assertEqual(response.json()['title'], 'Saved before')
        self.assertEqual(self.model.requests, [])
        self.assertEqual(self.arxiv.requests, [])
        self.assertEqual(Paper.objects.count(), 1)

    def test_two_pastes_at_once_save_one_paper(self):
        make_paper('2410.01234', title='Saved by the other request')

        with (
            mock.patch.object(services, 'find_saved', return_value=None),
            mock.patch.object(services.Paper.objects, 'create', side_effect=IntegrityError),
        ):
            response = self.paste('2410.01234', *agent_turns())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['title'], 'Saved by the other request')

    def test_text_that_is_not_an_arxiv_id(self):
        response = self.paste('glioma segmentation')

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['kind'], 'invalid_id')
        self.assertIn('is not an arXiv id or link', response.json()['error'])
        self.assertEqual(self.arxiv.requests, [])

    def test_blank_or_missing_paste(self):
        for body in ({'paper': '   '}, {}):
            with self.subTest(body=body):
                response = self.client.post(self.url, body, content_type='application/json')

                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json()['error'], ('Paste an arXiv link or id, for example 2401.12345.')
                )

    def test_a_paper_arxiv_does_not_have(self):
        missing = FakeArxiv(
            arxiv.ArxivError(arxiv.NOT_FOUND, 'arXiv has no paper with id 2401.99999.')
        )

        response = self.paste('2401.99999', *agent_turns(), arxiv_client=missing)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['kind'], 'fetch_failed')
        self.assertFalse(Paper.objects.exists())

    def test_model_down_is_503_and_saves_nothing(self):
        response = self.paste(
            '2410.01234', ModelError('all', 'unavailable', 'Every provider failed.')
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['kind'], 'model_unavailable')
        self.assertFalse(Paper.objects.exists())

    def test_no_valid_verdict_is_502_and_saves_nothing(self):
        response = self.paste('2410.01234', answer(text='hmm'), answer(text='hmm'))

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()['kind'], 'invalid_verdict')
        self.assertFalse(Paper.objects.exists())


class ListTests(TestCase):
    url = reverse('papers:paper-list')

    def test_newest_first_with_the_latest_verdict(self):
        make_paper('2410.00001', age_minutes=10)
        newest = make_paper('2410.00002', decision='skip', score=0.1)
        later = Verdict.objects.create(
            paper=newest,
            decision='keep',
            score=0.8,
            reason='Corrected later, so this one is newest.',
            topic=TOPIC,
            provider='groq',
            model='m',
        )

        body = self.client.get(self.url).json()

        self.assertEqual(body['count'], 2)
        self.assertEqual([p['arxiv_id'] for p in body['results']], ['2410.00002', '2410.00001'])
        self.assertEqual(body['results'][0]['verdict']['id'], later.id)

    def test_filters_by_the_latest_decision(self):
        make_paper('2410.00001', decision='keep')
        make_paper('2410.00002', decision='skip', score=0.1)

        keep = self.client.get(self.url, {'decision': 'keep'}).json()
        skip = self.client.get(self.url, {'decision': 'skip'}).json()
        anything = self.client.get(self.url, {'decision': 'maybe'}).json()

        self.assertEqual([p['arxiv_id'] for p in keep['results']], ['2410.00001'])
        self.assertEqual([p['arxiv_id'] for p in skip['results']], ['2410.00002'])
        self.assertEqual(anything['count'], 2)

    def test_pages_of_twenty(self):
        for number in range(23):
            make_paper(f'2410.{number:05d}')

        first = self.client.get(self.url).json()
        second = self.client.get(first['next']).json()

        self.assertEqual((len(first['results']), len(second['results'])), (20, 3))
        self.assertIsNone(second['next'])

    def test_one_query_for_verdicts_however_many_papers(self):
        for number in range(5):
            make_paper(f'2410.{number:05d}')

        with self.assertNumQueries(3):  # count, papers, verdicts
            self.client.get(self.url)

    def test_empty_list(self):
        self.assertEqual(self.client.get(self.url).json()['results'], [])


class DetailTests(TestCase):
    def test_one_paper(self):
        paper = make_paper('2410.00001')

        body = self.client.get(reverse('papers:paper-detail', args=[paper.pk])).json()

        self.assertEqual(body['arxiv_id'], '2410.00001')
        self.assertEqual(body['verdict']['decision'], 'keep')

    def test_missing_paper(self):
        response = self.client.get(reverse('papers:paper-detail', args=[999]))

        self.assertEqual(response.status_code, 404)


class VerdictConstraintTests(TestCase):
    def test_database_refuses_a_score_outside_0_to_1(self):
        paper = make_paper('2410.00001')

        with self.assertRaises(IntegrityError):
            Verdict.objects.create(
                paper=paper,
                decision='keep',
                score=1.5,
                reason='x' * 20,
                topic=TOPIC,
                provider='groq',
                model='m',
            )


class E2EFakesTests(FreshLibrary, TestCase):
    """The stand-ins Playwright judges with (papers/e2e.py)."""

    url = reverse('papers:paper-list')

    @override_settings(E2E_FAKES=True)
    def test_keep_skip_and_not_found_without_any_network(self):
        keep = self.client.post(self.url, {'paper': '2611.00001'}, content_type='application/json')
        skip = self.client.post(self.url, {'paper': '2611.00002'}, content_type='application/json')
        missing = self.client.post(
            self.url, {'paper': '2611.09999'}, content_type='application/json'
        )

        self.assertEqual((keep.status_code, keep.json()['verdict']['decision']), (201, 'keep'))
        self.assertEqual(keep.json()['verdict']['provider'], 'e2e')
        self.assertEqual((skip.status_code, skip.json()['verdict']['decision']), (201, 'skip'))
        self.assertEqual((missing.status_code, missing.json()['kind']), (400, 'fetch_failed'))

    def test_off_by_default(self):
        from django.conf import settings

        self.assertFalse(settings.E2E_FAKES)
