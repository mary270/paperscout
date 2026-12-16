"""Tests for the model interface. No network: every provider answers through
httpx.MockTransport, so they run offline and never spend Groq tokens."""

import io
import json
from unittest import TestCase, mock

import httpx
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from llm import ChatProvider, ModelClient, ModelError, ProviderSettings, providers_from_env
from llm.types import (
    AUTH,
    BAD_REQUEST,
    BAD_RESPONSE,
    MODEL_MISSING,
    RATE_LIMIT,
    TIMEOUT,
    UNAVAILABLE,
)

GROQ = ProviderSettings('groq', 'https://groq.test/openai/v1', 'groq-model', api_key='key-1')
OLLAMA = ProviderSettings('ollama', 'http://ollama.test/v1', 'small-model')


def completion(content='ready', tool_calls=None, model='groq-model'):
    message = {'role': 'assistant', 'content': content}
    if tool_calls:
        message['tool_calls'] = tool_calls
    return {
        'model': model,
        'choices': [{'message': message, 'finish_reason': 'stop'}],
        'usage': {'prompt_tokens': 12, 'completion_tokens': 3},
    }


def transport(*answers):
    """A fake server that gives each answer in turn. An answer is (status, body) or an
    exception to raise. Records every request it receives."""
    requests = []
    queue = list(answers)

    def handle(request):
        requests.append(request)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, body, *headers = answer
        if isinstance(body, str):
            return httpx.Response(status, text=body, headers=headers[0] if headers else None)
        return httpx.Response(status, json=body, headers=headers[0] if headers else None)

    return httpx.Client(transport=httpx.MockTransport(handle)), requests


def provider(settings, *answers, sleep=None, **limits):
    http, requests = transport(*answers)
    sleeps = []
    chat = ChatProvider(settings, http=http, sleep=sleep or sleeps.append, **limits)
    return chat, requests, sleeps


class ProviderRequestTests(TestCase):
    def test_sends_openai_format_with_the_key_and_model(self):
        chat, requests, _ = provider(GROQ, (200, completion()))

        result = chat.chat([{'role': 'user', 'content': 'Hi'}], system='Be brief', max_tokens=50)

        request = requests[0]
        self.assertEqual(str(request.url), 'https://groq.test/openai/v1/chat/completions')
        self.assertEqual(request.headers['Authorization'], 'Bearer key-1')
        body = json.loads(request.content)
        self.assertEqual(body['model'], 'groq-model')
        self.assertEqual(body['max_tokens'], 50)
        self.assertEqual(body['temperature'], 0.0)
        self.assertEqual(
            body['messages'],
            [{'role': 'system', 'content': 'Be brief'}, {'role': 'user', 'content': 'Hi'}],
        )
        self.assertNotIn('tools', body)
        self.assertEqual(result.text, 'ready')
        self.assertEqual((result.usage.input_tokens, result.usage.output_tokens), (12, 3))
        self.assertEqual((result.provider, result.model), ('groq', 'groq-model'))

    def test_ollama_sends_no_authorization_header(self):
        chat, requests, _ = provider(OLLAMA, (200, completion(model='small-model')))

        chat.chat([{'role': 'user', 'content': 'Hi'}])

        self.assertEqual(str(requests[0].url), 'http://ollama.test/v1/chat/completions')
        self.assertNotIn('Authorization', requests[0].headers)

    def test_sends_tools_and_forces_one(self):
        chat, requests, _ = provider(GROQ, (200, completion()))
        tool = {'name': 'give_verdict', 'description': 'd', 'parameters': {'type': 'object'}}

        chat.chat([{'role': 'user', 'content': 'x'}], tools=[tool], tool_choice='give_verdict')

        body = json.loads(requests[0].content)
        self.assertEqual(
            body['tools'],
            [
                {
                    'type': 'function',
                    'function': {
                        'name': 'give_verdict',
                        'description': 'd',
                        'parameters': {'type': 'object'},
                    },
                }
            ],
        )
        self.assertEqual(
            body['tool_choice'], {'type': 'function', 'function': {'name': 'give_verdict'}}
        )


class ToolChoiceTests(TestCase):
    def test_required_auto_and_none_are_sent_as_words(self):
        for choice in ('required', 'auto', 'none'):
            with self.subTest(choice=choice):
                chat, requests, _ = provider(GROQ, (200, completion()))
                tool = {'name': 'f', 'description': 'd', 'parameters': {'type': 'object'}}

                chat.chat([{'role': 'user', 'content': 'x'}], tools=[tool], tool_choice=choice)

                self.assertEqual(json.loads(requests[0].content)['tool_choice'], choice)


class ToolCallParsingTests(TestCase):
    def call(self, arguments):
        return {'id': 'c1', 'type': 'function', 'function': {'name': 'f', 'arguments': arguments}}

    def parse(self, arguments):
        chat, _, _ = provider(GROQ, (200, completion('', [self.call(arguments)])))
        return chat.chat([{'role': 'user', 'content': 'x'}]).tool_calls[0]

    def test_reads_json_string_arguments(self):
        call = self.parse('{"keep": true}')

        self.assertEqual((call.id, call.name, call.arguments), ('c1', 'f', {'keep': True}))

    def test_reads_object_arguments_from_ollama(self):
        call = self.parse({'keep': False})

        self.assertEqual(call.arguments, {'keep': False})
        self.assertEqual(json.loads(call.raw_arguments), {'keep': False})

    def test_keeps_invalid_json_as_raw_text(self):
        call = self.parse('{"keep": tru')

        self.assertIsNone(call.arguments)
        self.assertEqual(call.raw_arguments, '{"keep": tru')

    def test_non_object_json_counts_as_invalid(self):
        self.assertIsNone(self.parse('[1, 2]').arguments)


class ProviderErrorTests(TestCase):
    def error(self, settings, *answers):
        chat, _, _ = provider(settings, *answers)
        with self.assertRaises(ModelError) as caught:
            chat.chat([{'role': 'user', 'content': 'x'}])
        return caught.exception

    def test_missing_key_fails_before_any_request(self):
        settings = ProviderSettings('groq', 'https://g', 'm', problem='GROQ_API_KEY is not set')
        chat, requests, _ = provider(settings)

        with self.assertRaises(ModelError) as caught:
            chat.chat([])

        self.assertEqual(caught.exception.kind, AUTH)
        self.assertEqual(requests, [])

    def test_refused_key(self):
        error = self.error(GROQ, (401, {'error': {'message': 'Invalid API Key'}}))

        self.assertEqual(error.kind, AUTH)
        self.assertIn('GROQ_API_KEY', error.message)

    def test_ollama_not_running_says_how_to_start_it(self):
        error = self.error(OLLAMA, httpx.ConnectError('refused'))

        self.assertEqual(error.kind, UNAVAILABLE)
        self.assertIn('Ollama is not running at http://ollama.test', error.message)

    def test_ollama_model_not_pulled_gives_the_pull_command(self):
        error = self.error(OLLAMA, (404, {'error': 'model "small-model" not found'}))

        self.assertEqual(error.kind, MODEL_MISSING)
        self.assertIn('ollama pull small-model', error.message)

    def test_groq_unknown_model(self):
        error = self.error(GROQ, (404, {'error': {'code': 'model_not_found', 'message': 'x'}}))

        self.assertEqual(error.kind, MODEL_MISSING)
        self.assertIn('GROQ_MODEL', error.message)

    def test_timeout_names_the_providers_limit(self):
        error = self.error(OLLAMA, httpx.ReadTimeout('slow'))

        self.assertEqual(error.kind, TIMEOUT)
        self.assertIn('within 60 seconds', error.message)

    def test_server_error(self):
        self.assertEqual(self.error(GROQ, (503, 'down')).kind, UNAVAILABLE)

    def test_bad_request_keeps_the_providers_message(self):
        error = self.error(GROQ, (400, {'error': {'message': 'max_tokens too large'}}))

        self.assertEqual(error.kind, BAD_REQUEST)
        self.assertIn('max_tokens too large', error.message)

    def test_answer_that_is_not_json(self):
        self.assertEqual(self.error(GROQ, (200, '<html>')).kind, BAD_RESPONSE)

    def test_answer_without_choices(self):
        self.assertEqual(self.error(GROQ, (200, {'choices': []})).kind, BAD_RESPONSE)


class RateLimitTests(TestCase):
    def test_waits_as_told_then_succeeds(self):
        chat, requests, sleeps = provider(
            GROQ, (429, 'slow down', {'retry-after': '2'}), (200, completion())
        )

        result = chat.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(result.text, 'ready')
        self.assertEqual(sleeps, [2.0])
        self.assertEqual(len(requests), 2)

    def test_records_how_long_it_waited(self):
        chat, _, _ = provider(
            GROQ,
            (429, 'x', {'retry-after': '2'}),
            (429, 'x', {'retry-after': '3'}),
            (200, completion()),
        )

        result = chat.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(result.rate_limit_wait_ms, 5000)

    def test_no_wait_is_zero(self):
        chat, _, _ = provider(GROQ, (200, completion()))

        self.assertEqual(chat.chat([{'role': 'user', 'content': 'x'}]).rate_limit_wait_ms, 0)

    def test_backs_off_when_no_wait_is_given(self):
        chat, _, sleeps = provider(GROQ, (429, 'x'), (429, 'x'), (200, completion()))

        chat.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(sleeps, [1.0, 2.0])

    def test_gives_up_on_a_long_wait_without_sleeping(self):
        chat, requests, sleeps = provider(GROQ, (429, 'daily limit', {'retry-after': '3600'}))

        with self.assertRaises(ModelError) as caught:
            chat.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(caught.exception.kind, RATE_LIMIT)
        self.assertEqual((sleeps, len(requests)), ([], 1))

    def test_gives_up_after_the_last_retry(self):
        chat, requests, _ = provider(GROQ, *[(429, 'x', {'retry-after': '1'})] * 4)

        with self.assertRaises(ModelError) as caught:
            chat.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(caught.exception.kind, RATE_LIMIT)
        self.assertEqual(len(requests), 4)

    def test_a_longer_limit_waits_out_a_cool_down_inside_the_call(self):
        # The eval's setting: a 338 s cool-down is waited out, the same request is sent
        # again, and the paper is not restarted.
        chat, requests, sleeps = provider(
            GROQ,
            (429, 'x', {'retry-after': '338'}),
            (200, completion()),
            max_wait_seconds=900,
        )

        result = chat.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual((result.text, sleeps, len(requests)), ('ready', [338.0], 2))
        self.assertEqual(result.rate_limit_wait_ms, 338000)

    def test_more_retries_when_asked(self):
        chat, requests, _ = provider(
            GROQ, *[(429, 'x', {'retry-after': '1'})] * 6, (200, completion()), max_retries=8
        )

        self.assertEqual(chat.chat([{'role': 'user', 'content': 'x'}]).text, 'ready')
        self.assertEqual(len(requests), 7)


class FailoverTests(TestCase):
    def client(self, groq_answers, ollama_answers):
        groq, groq_requests, _ = provider(GROQ, *groq_answers)
        ollama, ollama_requests, _ = provider(OLLAMA, *ollama_answers)
        return ModelClient([groq, ollama]), groq_requests, ollama_requests

    def test_uses_the_first_provider_when_it_works(self):
        client, _, ollama_requests = self.client([(200, completion())], [])

        result = client.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual((result.provider, result.failed_over_from), ('groq', []))
        self.assertEqual(ollama_requests, [])

    def test_ollama_stands_in_when_groq_is_rate_limited(self):
        client, _, _ = self.client(
            [(429, 'x', {'retry-after': '999'})], [(200, completion(model='small-model'))]
        )

        result = client.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(result.provider, 'ollama')
        self.assertEqual([e.kind for e in result.failed_over_from], [RATE_LIMIT])

    def test_groq_stands_in_when_ollama_is_down(self):
        ollama, _, _ = provider(OLLAMA, httpx.ConnectError('refused'))
        groq, _, _ = provider(GROQ, (200, completion()))

        result = ModelClient([ollama, groq]).chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(result.provider, 'groq')
        self.assertEqual(result.failed_over_from[0].provider, 'ollama')

    def test_a_refused_request_does_not_fail_over(self):
        client, _, ollama_requests = self.client([(400, {'error': {'message': 'bad'}})], [])

        with self.assertRaises(ModelError) as caught:
            client.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(caught.exception.kind, BAD_REQUEST)
        self.assertEqual(ollama_requests, [])

    def test_reports_every_failure_when_all_fail(self):
        client, _, _ = self.client([(503, 'down')], [httpx.ConnectError('refused')])

        with self.assertRaises(ModelError) as caught:
            client.chat([{'role': 'user', 'content': 'x'}])

        self.assertEqual(caught.exception.provider, 'all')
        self.assertIn('groq: Server error 503', caught.exception.message)
        self.assertIn('Ollama is not running', caught.exception.message)


class ConfigTests(TestCase):
    def test_defaults_are_groq_then_ollama(self):
        groq, ollama = providers_from_env({'GROQ_API_KEY': 'k'})

        self.assertEqual(
            (groq.name, groq.model, groq.problem), ('groq', 'openai/gpt-oss-120b', None)
        )
        self.assertEqual(groq.base_url, 'https://api.groq.com/openai/v1')
        self.assertEqual((ollama.name, ollama.model), ('ollama', 'qwen2.5:3b'))
        self.assertEqual(ollama.base_url, 'http://127.0.0.1:11434/v1')

    def test_order_and_models_come_from_the_environment(self):
        environ = {
            'LLM_PROVIDERS': ' Ollama , groq, ollama',
            'OLLAMA_URL': 'http://box:11434/',
            'OLLAMA_MODEL': 'llama3.2:3b',
        }
        ollama, groq = providers_from_env(environ)

        self.assertEqual((ollama.base_url, ollama.model), ('http://box:11434/v1', 'llama3.2:3b'))
        self.assertIn('GROQ_API_KEY', groq.problem)

    def test_ollama_waits_longer_than_groq_by_default(self):
        groq, ollama = providers_from_env({'GROQ_API_KEY': 'k'})

        self.assertEqual((groq.timeout_seconds, ollama.timeout_seconds), (60.0, 180.0))

    def test_ollama_timeout_from_the_environment(self):
        (ollama,) = providers_from_env({'LLM_PROVIDERS': 'ollama', 'OLLAMA_TIMEOUT': '300'})

        self.assertEqual(ollama.timeout_seconds, 300.0)

    def test_a_bad_timeout_is_refused(self):
        for value in ('soon', '0', '-5'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'OLLAMA_TIMEOUT'):
                providers_from_env({'LLM_PROVIDERS': 'ollama', 'OLLAMA_TIMEOUT': value})

    def test_unknown_provider_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'unknown provider.*openai'):
            providers_from_env({'LLM_PROVIDERS': 'groq,openai'})

    def test_from_env_leaves_out_providers_that_are_not_set_up(self):
        client = ModelClient.from_env({'LLM_PROVIDERS': 'groq,ollama'})

        self.assertEqual([p.name for p in client.providers], ['ollama'])

    def test_from_env_refuses_when_nothing_is_set_up(self):
        with self.assertRaisesRegex(ValueError, 'No model provider is set up'):
            ModelClient.from_env({'LLM_PROVIDERS': 'groq'})


class CheckModelsCommandTests(SimpleTestCase):
    def run_command(self, environ, *answers, args=()):
        http, _ = transport(*answers)
        out = io.StringIO()
        real_init = ChatProvider.__init__

        def init(self, settings, **kwargs):
            real_init(self, settings, http=http)

        with (
            mock.patch.dict('os.environ', environ, clear=True),
            mock.patch.object(ChatProvider, '__init__', init),
        ):
            try:
                call_command('check_models', *args, stdout=out)
            except CommandError as error:
                return out.getvalue(), error
        return out.getvalue(), None

    def test_reports_each_provider(self):
        out, error = self.run_command(
            {'GROQ_API_KEY': 'k'}, (200, completion()), httpx.ConnectError('refused')
        )

        self.assertIsNone(error)
        self.assertIn('OK    groq (openai/gpt-oss-120b): "ready"', out)
        self.assertIn('FAIL  ollama (qwen2.5:3b): [unavailable] Ollama is not running', out)
        self.assertIn('1 of 2 provider(s) working.', out)

    def test_skips_groq_without_a_key_and_fails_when_nothing_works(self):
        out, error = self.run_command({}, httpx.ConnectError('refused'))

        self.assertIn('SKIP  groq', out)
        self.assertIsNotNone(error)
        self.assertIn('No provider answered', str(error))

    def test_failover_shows_which_provider_answered(self):
        out, error = self.run_command(
            {'GROQ_API_KEY': 'k'},
            (200, completion()),  # groq, direct check
            (200, completion(model='small-model')),  # ollama, direct check
            (503, 'down'),  # groq, through ModelClient
            (200, completion(model='small-model')),  # ollama stands in
            args=['--failover'],
        )

        self.assertIsNone(error)
        self.assertIn('FAILOVER: answered by ollama after skipping groq [unavailable]', out)
