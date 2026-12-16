"""POST /api/v1/ask/: the supervisor in the app, with the judge worker and recent papers."""

import io
from datetime import timedelta
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from agent import arxiv
from agent.tests.test_judge import FakeArxiv, FakeModel
from agent.tests.test_supervisor import plan_answer, ranking_answer
from llm import ModelError

from . import services
from .ask import judge_worker, recent_kept
from .models import Paper
from .test_api import make_paper
from .test_support import FreshLibrary, agent_turns


@override_settings(RESEARCH_TOPIC='Brain tumor segmentation in MRI.')
class AskApiTests(FreshLibrary, TestCase):
    url = reverse('papers:ask')

    def ask(self, text, *answers):
        self.model = FakeModel(*answers)
        with (
            mock.patch.object(services, 'make_model', return_value=self.model),
            mock.patch.object(services, 'make_fallback', return_value=None),
            mock.patch.object(services, 'make_arxiv_client', return_value=FakeArxiv()),
        ):
            return self.client.post(self.url, {'request': text}, content_type='application/json')

    def test_ranks_saved_papers_and_marks_only_kept_ones_to_read_first(self):
        make_paper('2611.00001', decision='keep', score=0.9, title='Glioma segmentation')
        make_paper('2611.00002', decision='skip', score=0.05, title='Lane detection')
        make_paper('2611.00003', decision='keep', score=0.7, title='Grad-CAM labels')

        response = self.ask(
            'Which should I read first? 2611.00001 2611.00002 2611.00003',
            plan_answer('rank', 'Wants an order.'),
            ranking_answer(['2611.00001', '2611.00003', '2611.00002']),
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['plan']['intent'], 'rank')
        self.assertEqual(body['plan']['workers'], ['judge', 'digest'])
        self.assertEqual([r['status'] for r in body['results']], ['already_saved'] * 3)
        order = body['ranking']['order']
        self.assertEqual(
            [o['paper']['arxiv_id'] for o in order], ['2611.00001', '2611.00003', '2611.00002']
        )
        # Top 5 by default, but a skipped paper is never "read first".
        self.assertEqual([o['read_first'] for o in order], [True, True, False])
        self.assertTrue(body['ranking']['by_model'])

    def test_the_number_asked_for_limits_read_first(self):
        for number in range(1, 4):
            make_paper(f'2611.0000{number}', decision='keep', score=0.9 - number / 10)

        body = self.ask(
            'Top 2 please: 2611.00001 2611.00002 2611.00003',
            plan_answer('rank'),
            ranking_answer(['2611.00001', '2611.00002', '2611.00003']),
        ).json()

        self.assertEqual([o['read_first'] for o in body['ranking']['order']], [True, True, False])

    def test_a_new_paper_is_judged_by_the_agent_and_returned_with_its_card(self):
        body = self.ask('2410.01234', *agent_turns()).json()

        self.assertEqual(body['plan']['decided_by'], 'code')
        result = body['results'][0]
        self.assertEqual(result['status'], 'judged')
        self.assertEqual(result['paper']['verdict']['decision'], 'keep')
        self.assertIsNone(body['ranking'])

    def test_weekly_digest_of_recent_kept_papers(self):
        make_paper('2611.00001', decision='keep', score=0.9)
        make_paper('2611.00002', decision='keep', score=0.8)
        make_paper('2611.00003', decision='skip', score=0.1)
        make_paper('2611.00004', decision='keep', score=0.95, age_minutes=60 * 24 * 10)

        body = self.ask(
            'What was new for me this week?',
            plan_answer('digest', days=7),
            ranking_answer(['2611.00002', '2611.00001']),
        ).json()

        self.assertEqual(body['plan']['intent'], 'digest')
        self.assertEqual(
            [o['paper']['arxiv_id'] for o in body['ranking']['order']], ['2611.00002', '2611.00001']
        )

    def test_unsupported_and_empty_requests(self):
        body = self.ask('write my thesis', plan_answer('unsupported', 'Wants writing help.')).json()
        self.assertEqual(
            (body['plan']['intent'], body['results'], body['ranking']), ('unsupported', [], None)
        )

        for bad in ('', '   ', 'x' * 4001):
            with self.subTest(length=len(bad)):
                response = self.client.post(
                    self.url, {'request': bad}, content_type='application/json'
                )
                self.assertEqual(response.status_code, 400)

    def test_the_supervisor_model_down_is_503(self):
        response = self.ask(
            'which first? 2611.00001 2611.00002', ModelError('all', 'unavailable', 'Down.')
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['kind'], 'model_unavailable')

    def test_command_prints_the_plan_and_the_order(self):
        make_paper('2611.00001', decision='keep', score=0.9, title='Glioma segmentation')
        make_paper('2611.00002', decision='keep', score=0.7, title='Grad-CAM labels')
        out = io.StringIO()
        model = FakeModel(
            plan_answer('rank', 'Wants an order.'), ranking_answer(['2611.00002', '2611.00001'])
        )
        with mock.patch.object(services, 'make_model', return_value=model):
            call_command('ask', 'which first? 2611.00001 2611.00002', stdout=out)

        text = out.getvalue()
        self.assertIn('Plan: rank (decided by model), workers: judge, digest', text)
        self.assertIn('1. READ FIRST keep 0.70  Grad-CAM labels', text)
        self.assertIn('why: Because 2611.00002 matters here.', text)


class JudgeWorkerTests(FreshLibrary, TestCase):
    def test_statuses(self):
        saved = make_paper('2611.00001')
        self.assertEqual(judge_worker('2611.00001').status, 'already_saved')
        self.assertEqual(judge_worker('2611.00001').paper_id, saved.id)

        invalid = judge_worker('not a paper')
        self.assertEqual((invalid.status, invalid.usable), ('failed', False))
        self.assertIn('not an arXiv id', invalid.error)

        missing = FakeArxiv(
            arxiv.ArxivError(arxiv.NOT_FOUND, 'arXiv has no paper with id 2401.99999.')
        )
        with (
            mock.patch.object(services, 'make_model', return_value=FakeModel(*agent_turns())),
            mock.patch.object(services, 'make_fallback', return_value=None),
            mock.patch.object(services, 'make_arxiv_client', return_value=missing),
        ):
            failed = judge_worker('2401.99999')
        self.assertEqual(failed.status, 'failed')
        self.assertIn('arXiv has no paper', failed.error)

    def test_an_unexpected_error_does_not_stop_the_others(self):
        with (
            mock.patch.object(services, 'judge_and_save', side_effect=RuntimeError('boom')),
            self.assertLogs('papers.ask', 'ERROR'),
        ):
            result = judge_worker('2611.00001')

        self.assertEqual(result.status, 'failed')

    def test_the_outcome_carries_the_glance(self):
        paper = make_paper('2611.00001')
        Paper.objects.filter(pk=paper.pk).update(
            crux={
                'problem': {'text': 'Labelling is slow.', 'source': 'abstract'},
                'approach': {'text': 'Grad-CAM.', 'source': 'abstract'},
            }
        )

        outcome = judge_worker('2611.00001')

        self.assertEqual((outcome.problem, outcome.approach), ('Labelling is slow.', 'Grad-CAM.'))


class RecentKeptTests(TestCase):
    def test_only_kept_papers_from_the_last_days(self):
        make_paper('2611.00001', decision='keep')
        make_paper('2611.00002', decision='skip', score=0.1)
        make_paper('2611.00003', decision='keep', age_minutes=60 * 24 * 8)

        self.assertEqual([b.arxiv_id for b in recent_kept(7)], ['2611.00001'])
        self.assertEqual({b.arxiv_id for b in recent_kept(9)}, {'2611.00001', '2611.00003'})

    def test_a_correction_counts(self):
        paper = make_paper('2611.00002', decision='skip', score=0.1)
        services.correct_paper(Paper.objects.get(pk=paper.pk), 'keep', 'Useful after all.')

        self.assertEqual([b.reason for b in recent_kept(7)], ['Useful after all.'])
        self.assertLess(timezone.now() - paper.created_at, timedelta(minutes=5))
