"""The library in the app: near-copies stop before judging, new papers are added, a broken
library never blocks judging, and the library command."""

import io
import tempfile
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from agent import arxiv
from agent.tests.test_judge import GOOD, PAPER, FakeArxiv, FakeModel

from . import services
from .models import Paper
from .test_api import make_paper
from .test_support import FreshLibrary, agent_turns

TOPIC = 'Brain tumor segmentation in MRI.'


@override_settings(RESEARCH_TOPIC=TOPIC)
class LibraryInPasteTests(FreshLibrary, TestCase):
    url = reverse('papers:paper-list')

    def paste(self, text, *answers, paper=PAPER):
        self.model = FakeModel(*answers)

        class OnePaper(FakeArxiv):
            def fetch(self, text):
                self.requests.append(text)
                return paper

        self.arxiv = OnePaper()
        with (
            mock.patch.object(services, 'make_model', return_value=self.model),
            mock.patch.object(services, 'make_arxiv_client', return_value=self.arxiv),
        ):
            return self.client.post(self.url, {'paper': text}, content_type='application/json')

    def test_a_judged_paper_is_added_to_the_library(self):
        self.paste('2410.01234', *agent_turns())

        self.assertEqual(self.library.ids(), {'2410.01234'})
        match = self.library.search(PAPER.title)[0]
        self.assertEqual((match.title, match.decision), (PAPER.title, 'keep'))

    def test_a_near_copy_is_not_judged_again(self):
        saved = make_paper('2409.00001', title=PAPER.title)
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )

        response = self.paste('2410.01234', *agent_turns())

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body['already_saved'])
        self.assertEqual(body['id'], saved.id)
        self.assertEqual(body['duplicate']['pasted_arxiv_id'], '2410.01234')
        self.assertEqual(body['duplicate']['pasted_title'], PAPER.title)
        self.assertGreaterEqual(body['duplicate']['similarity'], 0.92)
        self.assertEqual(body['duplicate']['why'], 'near_copy')
        # The agent found it: fetch, topic, search. It never asked for a verdict.
        self.assertEqual(len(self.model.requests), 3)
        self.assertEqual(Paper.objects.count(), 1)

    def test_a_related_paper_is_judged(self):
        make_paper('2409.00001')
        self.library.add(
            arxiv_id='2409.00001',
            title='Lane detection at night',
            abstract='We detect road lanes in street scenes.',
            decision='skip',
        )

        response = self.paste('2410.01234', *agent_turns())

        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()['duplicate'])
        self.assertEqual(self.library.count(), 2)

    def test_arxiv_is_asked_once_even_though_the_judge_fetches_too(self):
        # As in the app: a FileCache, so the judge's second fetch is answered from it.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        client = arxiv.ArxivClient(
            cache=arxiv.FileCache(directory.name), http=mock.Mock(), throttle=arxiv.Throttle(0)
        )
        with (
            mock.patch.object(client, 'request', return_value='<feed/>') as request,
            mock.patch.object(arxiv, 'parse_feed', return_value=PAPER),
            mock.patch.object(services, 'make_model', return_value=FakeModel(*agent_turns())),
            mock.patch.object(services, 'make_arxiv_client', return_value=client),
        ):
            response = self.client.post(
                self.url, {'paper': '2410.01234'}, content_type='application/json'
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(request.call_count, 1)

    def test_a_broken_library_never_blocks_judging(self):
        broken = mock.Mock()
        broken.search.side_effect = RuntimeError('chroma is down')
        broken.get.side_effect = RuntimeError('chroma is down')
        broken.add.side_effect = RuntimeError('chroma is down')

        with (
            mock.patch.object(services, 'make_library', return_value=broken),
            self.assertLogs('papers.services', 'ERROR') as logs,
        ):
            response = self.paste('2410.01234', *agent_turns())

        self.assertEqual(response.status_code, 201)
        self.assertTrue(Paper.objects.exists())
        # The failed search went back to the agent as data; only the failed add is logged.
        self.assertEqual(len(logs.records), 1)

    def test_a_library_entry_missing_from_the_database_says_to_sync(self):
        # The agent's run ends at the duplicate, so it cannot judge the paper anyway (as the
        # W2-2 code did); the page says how to fix the library instead.
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )

        response = self.paste('2410.01234', *agent_turns())

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['kind'], 'library_out_of_sync')
        self.assertIn('library sync', response.json()['error'])

    def test_a_paper_arxiv_does_not_have_never_reaches_the_library(self):
        class Missing(FakeArxiv):
            pass

        missing = Missing(
            arxiv.ArxivError(arxiv.NOT_FOUND, 'arXiv has no paper with id 2401.99999.')
        )
        with mock.patch.object(services, 'make_arxiv_client', return_value=missing):
            response = self.client.post(
                self.url, {'paper': '2401.99999'}, content_type='application/json'
            )

        self.assertEqual((response.status_code, response.json()['kind']), (400, 'fetch_failed'))
        self.assertEqual(self.library.count(), 0)


class LibraryCommandTests(FreshLibrary, TestCase):
    def run_command(self, *args):
        out = io.StringIO()
        call_command('library', *args, stdout=out)
        return out.getvalue()

    def test_sync_adds_saved_papers_and_removes_deleted_ones(self):
        make_paper('2410.00001', title='Glioma segmentation', decision='keep')
        make_paper('2410.00002', title='Lane detection', decision='skip', score=0.1)
        self.library.add(arxiv_id='2399.00001', title='Deleted', abstract='Gone.', decision='keep')

        out = self.run_command('sync')

        self.assertIn('Library has 2 paper(s): 2 added or updated, 1 removed.', out)
        self.assertEqual(self.library.ids(), {'2410.00001', '2410.00002'})
        self.assertEqual(self.library.search('Lane detection')[0].decision, 'skip')

    def test_search_prints_scores(self):
        make_paper('2410.00001', title='Glioma segmentation in MRI')
        self.run_command('sync')

        out = self.run_command('search', 'Glioma segmentation in MRI')

        self.assertIn('2410.00001', out)
        self.assertRegex(out, r'\d\.\d{3}  2410\.00001')

    def test_search_on_an_empty_library_says_how_to_fill_it(self):
        self.assertIn('library sync', self.run_command('search', 'glioma'))

    def test_check_reports_whether_a_paper_is_a_duplicate(self):
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )
        with mock.patch.object(services, 'make_arxiv_client', return_value=FakeArxiv()):
            out = self.run_command('check', '2410.01234')

        self.assertIn('Duplicate of 2409.00001', out)

    def test_runs_through_the_real_command_line_path(self):
        # call_command skips Django's system checks; run_from_argv runs them, which is how a
        # method named check() once broke the real command without failing a test.
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            from django.core.management import ManagementUtility

            ManagementUtility(['manage.py', 'library', 'search', 'glioma']).execute()

        self.assertIn('library sync', out.getvalue())


class ReasonsInTheLibraryTests(FreshLibrary, TestCase):
    """The library keeps the reason for each paper's latest verdict, for compare_with_saved."""

    def test_judging_stores_the_models_reason(self):
        model = FakeModel(*agent_turns())
        with (
            mock.patch.object(services, 'make_model', return_value=model),
            mock.patch.object(services, 'make_arxiv_client', return_value=FakeArxiv()),
        ):
            self.client.post(
                reverse('papers:paper-list'),
                {'paper': '2410.01234'},
                content_type='application/json',
            )

        self.assertEqual(self.library.search(PAPER.title)[0].reason, GOOD['reason'])

    def test_a_correction_stores_the_users_note_as_the_reason(self):
        paper = make_paper('2410.00001', title='Stroke lesion segmentation', decision='keep')

        services.correct_paper(Paper.objects.get(pk=paper.pk), 'skip', 'Stroke, not tumours.')

        match = self.library.search('Stroke lesion segmentation')[0]
        self.assertEqual((match.decision, match.reason), ('skip', 'Stroke, not tumours.'))

    def test_sync_stores_reasons(self):
        make_paper('2410.00001', title='Glioma segmentation')
        out = io.StringIO()

        call_command('library', 'sync', stdout=out)

        self.assertEqual(
            self.library.search('Glioma segmentation')[0].reason, 'A reason that is long enough.'
        )

    def test_compare_command(self):
        make_paper('2410.00001', title=PAPER.title, decision='keep')
        make_paper('2410.00002', title='Lane detection at night', decision='skip', score=0.1)
        call_command('library', 'sync', stdout=io.StringIO())
        out = io.StringIO()

        with mock.patch.object(services, 'make_arxiv_client', return_value=FakeArxiv()):
            call_command('library', 'compare', '2410.01234', stdout=out)

        text = out.getvalue()
        self.assertIn('Closest kept papers (1 kept in total):', text)
        self.assertIn('why kept: A reason that is long enough.', text)
        self.assertIn('Closest skipped papers:', text)
        self.assertIn('Lane detection at night', text)
