"""The agent inside the app: the step log, the fallback model, and what a verdict records."""

import json
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from agent.tests.test_judge import FakeArxiv, FakeModel
from agent.tests.test_loop import reading, turn, verdict
from llm import Usage

from . import services
from .agent_log import entry, log_step
from .models import Verdict
from .test_support import FreshLibrary

GOOD = {'decision': 'keep', 'score': 0.92, 'reason': 'Glioma segmentation in MRI is the topic.'}


class AgentLogTests(SimpleTestCase):
    def test_writes_one_json_line_per_step(self):
        from agent.loop import Step

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'logs' / 'agent.jsonl'
            with override_settings(AGENT_LOG=path):
                log_step(
                    'run1',
                    Step(
                        kind='model',
                        name='groq (m)',
                        latency_ms=900,
                        usage=Usage(1000, 50),
                        rate_limit_wait_ms=400,
                    ),
                )
                log_step(
                    'run1',
                    Step(
                        kind='tool',
                        name='get_topic',
                        arguments={},
                        result={'ok': True, 'topic': 'x'},
                    ),
                )

            lines = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]

        self.assertEqual([line['kind'] for line in lines], ['model', 'tool'])
        self.assertEqual(lines[0]['rate_limit_wait_ms'], 400)
        self.assertEqual(lines[0]['input_tokens'], 1000)
        self.assertEqual((lines[1]['name'], lines[1]['ok']), ('get_topic', True))
        self.assertEqual({line['run_id'] for line in lines}, {'run1'})

    def test_blocks_and_errors_are_recorded_and_long_text_is_cut(self):
        from agent.loop import Step

        blocked = entry(
            'r',
            Step(
                kind='tool',
                name='give_verdict',
                arguments={'reason': 'x' * 900},
                result={'ok': False, 'blocked': True, 'error': 'no'},
                blocked='Blocked: no',
            ),
        )

        self.assertEqual(blocked['blocked'], 'Blocked: no')
        self.assertLessEqual(len(blocked['arguments']['reason']), 301)

    def test_off_when_no_path_is_set(self):
        from agent.loop import Step

        with override_settings(AGENT_LOG=None):
            log_step('r', Step(kind='tool', name='x'))  # nothing to assert: it must not fail


class FallbackSetupTests(SimpleTestCase):
    def test_built_from_the_groq_settings_with_the_fallback_model(self):
        environ = {'GROQ_API_KEY': 'k', 'LLM_PROVIDERS': 'groq,ollama'}
        with (
            mock.patch.dict('os.environ', environ, clear=True),
            override_settings(LLM_FALLBACK_MODEL='qwen/qwen3.8-27b', E2E_FAKES=False),
        ):
            fallback = services.make_fallback()

        self.assertEqual((fallback.name, fallback.model), ('groq', 'qwen/qwen3.8-27b'))

    def test_none_without_a_groq_key(self):
        with (
            mock.patch.dict('os.environ', {'LLM_PROVIDERS': 'groq'}, clear=True),
            override_settings(E2E_FAKES=False),
        ):
            self.assertIsNone(services.make_fallback())


@override_settings(RESEARCH_TOPIC='Brain tumor segmentation in MRI.')
class VerdictRecordsTheRunTests(FreshLibrary, TestCase):
    def paste(self, model, fallback=None):
        with (
            mock.patch.object(services, 'make_model', return_value=model),
            mock.patch.object(services, 'make_fallback', return_value=fallback),
            mock.patch.object(services, 'make_arxiv_client', return_value=FakeArxiv()),
        ):
            return self.client.post(
                reverse('papers:paper-list'),
                {'paper': '2410.01234'},
                content_type='application/json',
            )

    def test_an_unclear_path_is_saved(self):
        unclear = {'decision': 'keep', 'score': 0.55, 'reason': 'Brain MRI, not clearly tumours.'}
        model = FakeModel(
            *reading(
                turn(verdict(unclear)),
                turn(('find_similar_corrections', {}), ('compare_with_saved', {})),
                turn(verdict(unclear)),
            )
        )

        body = self.paste(model).json()

        self.assertEqual(body['verdict']['path'], 'unclear')
        self.assertEqual(Verdict.objects.get().path, 'unclear')

    def test_a_verdict_from_the_fallback_records_it(self):
        model = FakeModel(*reading(turn(verdict({'decision': 'maybe'})), turn(verdict({'x': 1}))))
        fallback = FakeModel(turn(verdict(GOOD), provider='groq', model='qwen/qwen3.8-27b'))

        body = self.paste(model, fallback).json()

        self.assertTrue(body['verdict']['fallback_used'])
        self.assertEqual(body['verdict']['model'], 'qwen/qwen3.8-27b')
