"""The trace: every agent run saved with its steps, described in plain words, and served
for the card's "Show trace"."""

from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from agent import arxiv
from agent.loop import Step
from agent.tests.test_judge import PAPER, FakeArxiv, FakeModel
from agent.tests.test_loop import reading, turn, verdict
from llm import Usage

from . import services
from .models import AgentRun, Paper
from .test_api import make_paper
from .test_support import FreshLibrary
from .trace import save_run, step_view

GOOD = {'decision': 'keep', 'score': 0.92, 'reason': 'Glioma segmentation in MRI is the topic.'}
UNCLEAR = {'decision': 'keep', 'score': 0.55, 'reason': 'Brain MRI, not clearly tumours.'}


def tool(name, result, blocked=None):
    return Step(kind='tool', name=name, result=result, blocked=blocked)


class StepViewTests(SimpleTestCase):
    def test_each_kind_of_step_in_plain_words(self):
        cases = [
            (
                Step(
                    kind='model',
                    name='groq (m)',
                    latency_ms=1200,
                    usage=Usage(1, 1),
                    rate_limit_wait_ms=900,
                ),
                'model',
                'groq (m) chose its next step in 1.2 s (0.9 s of it waiting for the rate limit)',
            ),
            (
                tool('fetch_arxiv', {'ok': True, 'paper': {'title': 'Glioma MRI'}}),
                'ok',
                'Read the paper: Glioma MRI',
            ),
            (tool('get_topic', {'ok': True, 'topic': 'x'}), 'ok', 'Read your research topic.'),
            (
                tool('search_library', {'ok': True, 'duplicate': None, 'matches': []}),
                'ok',
                'Checked your library: it is empty.',
            ),
            (
                tool(
                    'search_library',
                    {
                        'ok': True,
                        'duplicate': None,
                        'matches': [{'title': 'MicroBT', 'similarity': 0.69}],
                    },
                ),
                'ok',
                'Checked your library: not a duplicate. Closest saved paper 0.69: "MicroBT".',
            ),
            (
                tool(
                    'search_library',
                    {
                        'ok': True,
                        'duplicate': {
                            'title': 'Cityscapes',
                            'similarity': 1.0,
                            'why': 'same_arxiv_id',
                        },
                        'matches': [],
                    },
                ),
                'ok',
                'Found it in your library (the same arXiv id, similarity 1.00): "Cityscapes". '
                'Stopped: not judged again.',
            ),
            (
                tool('find_similar_corrections', {'ok': True, 'corrections': []}),
                'ok',
                'Looked for your corrections on similar papers: none yet.',
            ),
            (
                tool(
                    'compare_with_saved',
                    {
                        'ok': True,
                        'kept_total': 4,
                        'skipped': [],
                        'kept': [{'title': 'BrainAid', 'similarity': 0.73}],
                    },
                ),
                'ok',
                'Compared with your 4 kept papers. Closest (0.73): "BrainAid".',
            ),
            (
                tool(
                    'give_verdict',
                    {'ok': False, 'blocked': True},
                    blocked='Blocked: a score of 0.58 is unclear.',
                ),
                'blocked',
                'a score of 0.58 is unclear.',
            ),
            (
                tool(
                    'give_verdict',
                    {'ok': True, 'accepted': True, 'verdict': {'decision': 'keep', 'score': 0.78}},
                ),
                'accepted',
                'Verdict: keep 0.78',
            ),
            (
                tool(
                    'give_verdict',
                    {'ok': False, 'invalid': True, 'error': 'Not valid:\n- score: too high'},
                ),
                'invalid',
                'Invalid verdict: - score: too high',
            ),
            (
                Step(kind='switch', name='fallback', result={'reason': '2 invalid verdicts'}),
                'switch',
                'Switched to the fallback model after 2 invalid verdicts.',
            ),
            (
                tool('fetch_arxiv', {'ok': False, 'error': 'arXiv did not answer.'}),
                'error',
                'fetch_arxiv failed: arXiv did not answer.',
            ),
        ]
        for step, status, summary in cases:
            with self.subTest(step=step.name, status=status):
                self.assertEqual(step_view(step), (status, summary))

    def test_a_correction_found_names_what_you_said(self):
        found = {
            'ok': True,
            'corrections': [{'title': 'Stroke MRI', 'similarity': 0.81, 'user_said': 'skip'}],
        }

        status, summary = step_view(tool('find_similar_corrections', found))

        self.assertIn('Found 1 of your corrections', summary)
        self.assertIn('where you said skip', summary)


class SaveRunTests(TestCase):
    def test_saves_the_run_and_its_steps_in_order_with_totals(self):
        steps = [
            Step(
                kind='model',
                name='groq (m)',
                latency_ms=1000,
                usage=Usage(500, 40),
                rate_limit_wait_ms=200,
            ),
            tool('get_topic', {'ok': True, 'topic': 'x' * 900}),
        ]

        run = save_run('abc123', '2410.01234', steps, outcome='verdict', path='clear')

        self.assertEqual(
            (run.input_tokens, run.output_tokens, run.rate_limit_wait_ms), (500, 40, 200)
        )
        saved = list(run.steps.all())
        self.assertEqual([s.position for s in saved], [1, 2])
        self.assertEqual(saved[1].summary, 'Read your research topic.')
        self.assertLessEqual(len(saved[1].result['topic']), 301)  # long text is cut

    def test_nothing_is_saved_without_a_run_id(self):
        self.assertIsNone(save_run('', 'x', [], outcome='error'))
        self.assertFalse(AgentRun.objects.exists())


@override_settings(RESEARCH_TOPIC='Brain tumor segmentation in MRI.')
class RunsFromTheAppTests(FreshLibrary, TestCase):
    def paste(self, *answers, arxiv_client=None):
        with (
            mock.patch.object(services, 'make_model', return_value=FakeModel(*answers)),
            mock.patch.object(services, 'make_fallback', return_value=None),
            mock.patch.object(
                services, 'make_arxiv_client', return_value=arxiv_client or FakeArxiv()
            ),
        ):
            return self.client.post(
                reverse('papers:paper-list'),
                {'paper': '2410.01234'},
                content_type='application/json',
            )

    def test_an_unclear_run_is_saved_and_served_as_the_trace(self):
        body = self.paste(
            *reading(
                turn(verdict(UNCLEAR)),
                turn(('find_similar_corrections', {}), ('compare_with_saved', {})),
                turn(verdict(UNCLEAR)),
            )
        ).json()

        run = AgentRun.objects.get()
        self.assertEqual((run.outcome, run.path, run.paper_id), ('verdict', 'unclear', body['id']))
        self.assertEqual(body['verdict']['run_id'], run.run_id)

        trace = self.client.get(reverse('papers:paper-trace', args=[body['id']])).json()

        self.assertEqual(trace['path'], 'unclear')
        self.assertEqual((trace['model_calls'], trace['tool_calls']), (6, 7))
        statuses = [s['status'] for s in trace['steps'] if s['kind'] == 'tool']
        self.assertEqual(statuses, ['ok', 'ok', 'ok', 'blocked', 'ok', 'ok', 'accepted'])

    def test_a_duplicate_run_is_saved_against_the_original(self):
        original = make_paper('2409.00001', title=PAPER.title)
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )

        self.paste(*reading(turn(verdict(GOOD))))

        run = AgentRun.objects.get()
        self.assertEqual(
            (run.outcome, run.path, run.paper_id), ('duplicate', 'duplicate', original.id)
        )
        self.assertIn('Stopped: not judged again.', run.steps.get(position=6).summary)

    def test_a_failed_run_keeps_the_steps_it_made(self):
        missing = FakeArxiv(
            arxiv.ArxivError(arxiv.NOT_FOUND, 'arXiv has no paper with id 2410.01234.')
        )

        response = self.paste(*reading(turn(verdict(GOOD))), arxiv_client=missing)

        self.assertEqual(response.status_code, 400)
        run = AgentRun.objects.get()
        self.assertEqual(run.outcome, 'error')
        self.assertIn('arXiv has no paper', run.error)
        self.assertEqual(run.steps.count(), 2)  # the model call and the failed fetch
        self.assertIsNone(run.paper)
        self.assertFalse(Paper.objects.exists())

    def test_a_corrected_paper_still_shows_the_models_trace(self):
        body = self.paste(*reading(turn(verdict(GOOD)))).json()
        services.correct_paper(Paper.objects.get(pk=body['id']), 'skip', 'Not for me.')

        trace = self.client.get(reverse('papers:paper-trace', args=[body['id']]))

        self.assertEqual(trace.status_code, 200)
        self.assertEqual(trace.json()['path'], 'clear')

    def test_a_paper_judged_before_traces_were_kept(self):
        paper = make_paper('2410.00009')

        response = self.client.get(reverse('papers:paper-trace', args=[paper.pk]))

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['kind'], 'no_trace')

    def test_a_missing_paper(self):
        self.assertEqual(
            self.client.get(reverse('papers:paper-trace', args=[999])).status_code, 404
        )
