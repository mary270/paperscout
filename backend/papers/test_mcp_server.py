"""The MCP server, read through a real MCP client connected in memory.

The client runs inside async_to_sync, so the tools' sync_to_async calls run on the test's
own thread and see the test's database transaction. The library is the in-memory one with
the hash embedding, and the agent runs with the scripted FakeModel and FakeArxiv: no
network and no tokens.
"""

import json
import logging
from unittest import mock

from asgiref.sync import async_to_sync
from django.test import TestCase, override_settings
from mcp import Client

from agent.judge import FETCH_FAILED, JudgeError
from agent.tests.test_judge import PAPER, FakeArxiv, FakeModel

from . import services
from .mcp_server import LIBRARY_LIMIT, mcp
from .models import Correction, Paper, Topic, Verdict
from .test_api import make_paper
from .test_support import FreshLibrary, agent_turns

TOPIC = 'Brain tumor segmentation in MRI.'

# The SDK logs every refused call; the tests check the errors themselves.
for name in ('mcp', 'paperscout.mcp'):
    logging.getLogger(name).setLevel(logging.CRITICAL)


def run(action):
    """Connect a client to the server, run `action(client)` and return its result."""

    async def connected():
        async with Client(mcp) as client:
            return await action(client)

    return async_to_sync(connected)()


def read(uri):
    result = run(lambda client: client.read_resource(uri))
    return result.contents[0].text


def call(name, arguments):
    return run(lambda client: client.call_tool(name, arguments))


def call_ok(name, arguments):
    result = call(name, arguments)
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


def call_error(name, arguments):
    result = call(name, arguments)
    assert result.is_error
    return result.content[0].text


@override_settings(RESEARCH_TOPIC=TOPIC)
class ListingTests(TestCase):
    def test_lists_the_two_resources(self):
        resources = run(lambda client: client.list_resources()).resources
        self.assertEqual(
            sorted(str(r.uri) for r in resources), ['paperscout://library', 'paperscout://topic']
        )

    def test_lists_the_three_tools_and_marks_which_ones_write(self):
        tools = {t.name: t for t in run(lambda client: client.list_tools()).tools}

        self.assertEqual(sorted(tools), ['get_paper', 'judge_paper', 'search_library'])
        self.assertTrue(tools['search_library'].annotations.read_only_hint)
        self.assertTrue(tools['get_paper'].annotations.read_only_hint)
        self.assertFalse(tools['judge_paper'].annotations.read_only_hint)
        self.assertTrue(tools['judge_paper'].annotations.open_world_hint)


@override_settings(RESEARCH_TOPIC=TOPIC)
class ResourceTests(TestCase):
    def test_topic_is_the_default_until_the_researcher_saves_one(self):
        self.assertEqual(read('paperscout://topic'), TOPIC)

        Topic.objects.create(text='Glioma grading from MRI with explainability.')

        self.assertEqual(read('paperscout://topic'), 'Glioma grading from MRI with explainability.')

    def test_library_lists_kept_papers_newest_first_and_counts_skipped(self):
        make_paper('2611.00001', decision='keep', score=0.9, title='Older keep', age_minutes=5)
        make_paper('2611.00002', decision='skip', score=0.1, title='Lane detection')
        make_paper('2611.00003', decision='keep', score=0.8, title='Newer keep')

        data = json.loads(read('paperscout://library'))

        self.assertEqual([p['title'] for p in data['kept']], ['Newer keep', 'Older keep'])
        self.assertEqual((data['kept_total'], data['skipped_total']), (2, 1))
        first = data['kept'][0]
        self.assertEqual(first['verdict']['decision'], 'keep')
        self.assertEqual(first['verdict']['by'], 'agent')
        self.assertEqual(first['url'], 'https://arxiv.org/abs/2611.00003')

    def test_a_correction_moves_a_paper_into_the_reading_list(self):
        paper = make_paper('2611.00002', decision='skip', score=0.3)
        Verdict.objects.create(
            paper=paper,
            source=Verdict.USER,
            decision='keep',
            score=1.0,
            reason='About glioma after all.',
            topic=TOPIC,
            provider='you',
            model='correction',
        )

        kept = json.loads(read('paperscout://library'))['kept']

        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]['verdict']['by'], 'you')

    def test_library_shows_at_most_the_limit_but_counts_all(self):
        for n in range(LIBRARY_LIMIT + 2):
            make_paper(f'2611.{n:05d}')

        data = json.loads(read('paperscout://library'))

        self.assertEqual((data['shown'], data['kept_total']), (LIBRARY_LIMIT, LIBRARY_LIMIT + 2))

    def test_empty_library(self):
        data = json.loads(read('paperscout://library'))

        self.assertEqual(data, {'kept': [], 'shown': 0, 'kept_total': 0, 'skipped_total': 0})


@override_settings(RESEARCH_TOPIC=TOPIC)
class SearchTests(FreshLibrary, TestCase):
    def setUp(self):
        super().setUp()
        self.library.add(
            arxiv_id='2611.00001',
            title='Glioma segmentation in brain MRI',
            abstract='We segment glioma tumours in brain MRI with a U-Net.',
            decision='keep',
            reason='Brain tumour segmentation.',
        )
        self.library.add(
            arxiv_id='2611.00002',
            title='Lane detection for cars',
            abstract='Road lanes are detected in dash camera video.',
            decision='skip',
            reason='Not medical.',
        )

    def test_finds_kept_papers_by_meaning_by_default(self):
        data = call_ok('search_library', {'query': 'glioma segmentation in brain MRI'})

        self.assertEqual([m['arxiv_id'] for m in data['matches']], ['2611.00001'])
        match = data['matches'][0]
        self.assertEqual(
            (match['decision'], match['reason']), ('keep', 'Brain tumour segmentation.')
        )
        self.assertGreater(match['similarity'], 0.5)

    def test_any_decision_searches_skipped_papers_too(self):
        data = call_ok('search_library', {'query': 'lane detection', 'decision': 'any'})

        self.assertEqual(data['matches'][0]['arxiv_id'], '2611.00002')
        self.assertEqual(len(data['matches']), 2)

    def test_limit(self):
        data = call_ok('search_library', {'query': 'images', 'decision': 'any', 'limit': 1})

        self.assertEqual(len(data['matches']), 1)

    def test_blank_query_is_refused(self):
        self.assertIn('empty', call_error('search_library', {'query': '   '}))

    def test_limit_out_of_range_is_refused(self):
        call_error('search_library', {'query': 'glioma', 'limit': 500})


@override_settings(RESEARCH_TOPIC=TOPIC)
class GetPaperTests(TestCase):
    def test_returns_the_paper_with_its_glance(self):
        paper = make_paper('2611.00001', title='Glioma segmentation')
        paper.crux = {
            'problem': {'text': 'Glioma boundaries are hard to see.', 'source': 'abstract'},
            'future_work': {'text': 'Test on more hospitals.', 'source': 'conclusion'},
            'limitations': {'text': '', 'source': 'not_stated'},
        }
        paper.crux_basis = 'full_text'
        paper.save()

        data = call_ok('get_paper', {'arxiv_id': 'https://arxiv.org/abs/2611.00001v2'})

        self.assertEqual(data['title'], 'Glioma segmentation')
        self.assertEqual(data['abstract'], 'An abstract.')
        self.assertFalse(data['corrected_by_you'])
        self.assertEqual(
            data['at_a_glance'],
            {
                'problem': 'Glioma boundaries are hard to see.',
                'future_work': 'Test on more hospitals.',
                'based_on': 'full_text',
            },
        )

    def test_history_shows_a_correction_after_the_agent_verdict(self):
        paper = make_paper('2611.00001', decision='skip', score=0.3)
        user = Verdict.objects.create(
            paper=paper,
            source=Verdict.USER,
            decision='keep',
            score=1.0,
            reason='It is about glioma.',
            topic=TOPIC,
            provider='you',
            model='correction',
        )
        Correction.objects.create(paper=paper, corrected=paper.verdicts.last(), verdict=user)

        data = call_ok('get_paper', {'arxiv_id': '2611.00001'})

        self.assertTrue(data['corrected_by_you'])
        self.assertEqual([v['by'] for v in data['history']], ['agent', 'you'])
        self.assertEqual(data['verdict']['decision'], 'keep')
        self.assertIsNone(data['at_a_glance'])

    def test_a_paper_not_saved(self):
        self.assertIn('judge_paper', call_error('get_paper', {'arxiv_id': '2611.99999'}))

    def test_not_an_arxiv_id(self):
        self.assertIn('not an arXiv id', call_error('get_paper', {'arxiv_id': 'glioma'}))


@override_settings(RESEARCH_TOPIC=TOPIC)
class JudgePaperTests(FreshLibrary, TestCase):
    def judge(self, text, *answers, arxiv_client=None, error=False):
        self.model = FakeModel(*answers)
        self.arxiv = arxiv_client or FakeArxiv()
        with (
            mock.patch.object(services, 'make_model', return_value=self.model),
            mock.patch.object(services, 'make_fallback', return_value=None),
            mock.patch.object(services, 'make_arxiv_client', return_value=self.arxiv),
        ):
            if error:
                return call_error('judge_paper', {'arxiv_id': text})
            return call_ok('judge_paper', {'arxiv_id': text})

    def test_judges_saves_and_adds_to_the_library(self):
        data = self.judge('https://arxiv.org/abs/2410.01234', *agent_turns())

        self.assertEqual(data['status'], 'judged')
        self.assertEqual(data['paper']['arxiv_id'], '2410.01234')
        self.assertEqual(data['paper']['title'], PAPER.title)
        self.assertEqual(data['paper']['verdict']['decision'], 'keep')
        self.assertEqual(data['paper']['verdict']['path'], 'clear')
        self.assertEqual(Paper.objects.get().verdicts.count(), 1)
        self.assertIsNotNone(self.library.get('2410.01234'))

    def test_a_saved_paper_comes_back_without_judging_again(self):
        make_paper('2410.01234', title='Saved before')

        data = self.judge('2410.01234')

        self.assertEqual(data['status'], 'already_saved')
        self.assertEqual(data['paper']['title'], 'Saved before')
        self.assertEqual((self.model.requests, self.arxiv.requests), ([], []))

    def test_a_judging_failure_is_a_tool_error_and_saves_nothing(self):
        failing = FakeArxiv(error=JudgeError(FETCH_FAILED, 'arXiv did not answer.'))

        message = self.judge('2410.01234', *agent_turns(), arxiv_client=failing, error=True)

        self.assertIn('could not be judged', message)
        self.assertEqual(Paper.objects.count(), 0)

    def test_not_an_arxiv_id_is_refused_before_any_work(self):
        message = self.judge('a glioma paper', error=True)

        self.assertIn('not an arXiv id', message)
        self.assertEqual(self.model.requests, [])


class DatabaseProblemTests(TestCase):
    def test_an_unreadable_database_says_what_to_do(self):
        from django.db import OperationalError
        from mcp import MCPError

        from . import mcp_server

        async def read_library(client):
            try:
                await client.read_resource('paperscout://library')
            except MCPError as error:  # a resource error reaches the client as an MCP error
                return str(error)
            return 'no error'

        with mock.patch.object(
            mcp_server, 'library_json', side_effect=OperationalError('no such table: papers_paper')
        ):
            message = run(read_library)

        self.assertIn('DJANGO_DB_PATH', message)

    def test_a_tool_gets_the_same_message(self):
        from django.db import OperationalError

        from . import mcp_server

        with mock.patch.object(
            mcp_server, 'load_paper', side_effect=OperationalError('no such table: papers_paper')
        ):
            message = call_error('get_paper', {'arxiv_id': '2611.00001'})

        self.assertIn('DJANGO_DB_PATH', message)


class StdioTests(TestCase):
    def test_the_command_serves_over_stdio(self):
        # The real thing: `manage.py mcp_server` as a subprocess, spoken to over its
        # stdin/stdout, as Claude Desktop does. It fails if anything prints to stdout. The
        # Playwright stand-ins (PAPERSCOUT_E2E) keep it off the network, and the database is
        # a temporary file.
        import os
        import sys
        import tempfile
        from pathlib import Path

        from django.conf import settings
        from mcp import StdioServerParameters

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = {
            **os.environ,
            'DJANGO_DEBUG': 'true',
            'PAPERSCOUT_E2E': 'true',
            'DJANGO_DB_PATH': str(Path(folder.name) / 'db.sqlite3'),
            'AGENT_LOG': str(Path(folder.name) / 'agent.jsonl'),
        }
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(Path(settings.BASE_DIR) / 'manage.py'), 'mcp_server'],
            env=env,
            cwd=str(settings.BASE_DIR),
        )

        async def talk():
            async with Client(params) as client:
                tools = await client.list_tools()
                # The library (in memory under PAPERSCOUT_E2E) is empty, and searching it
                # needs no database tables.
                found = await client.call_tool('search_library', {'query': 'glioma'})
            return [t.name for t in tools.tools], found

        names, found = async_to_sync(talk)()

        self.assertEqual(sorted(names), ['get_paper', 'judge_paper', 'search_library'])
        self.assertFalse(found.is_error)
        self.assertEqual(json.loads(found.content[0].text), {'query': 'glioma', 'matches': []})
