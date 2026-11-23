import dataclasses
import json
import time

import httpx

from .types import (
    AUTH,
    BAD_REQUEST,
    BAD_RESPONSE,
    MODEL_MISSING,
    RATE_LIMIT,
    TIMEOUT,
    UNAVAILABLE,
    ChatResult,
    ModelError,
    ToolCall,
    Usage,
)

MAX_RETRIES = 3  # Groq's free tier allows only a few thousand tokens a minute
MAX_WAIT_SECONDS = 30  # a longer wait means a daily limit, so waiting here will not help


def to_openai_tools(tools):
    """[{name, description, parameters}] as OpenAI's function tools."""
    return [
        {
            'type': 'function',
            'function': {
                'name': tool['name'],
                'description': tool['description'],
                'parameters': tool['parameters'],
            },
        }
        for tool in tools
    ]


def parse_tool_calls(message):
    calls = []
    for call in message.get('tool_calls') or []:
        raw = call['function'].get('arguments') or '{}'
        # OpenAI's format sends a JSON string; Ollama's own API uses an object. Accept both.
        if isinstance(raw, dict):
            arguments, raw = raw, json.dumps(raw)
        else:
            try:
                arguments = json.loads(raw)
            except ValueError:
                arguments = None
            if not isinstance(arguments, dict):
                arguments = None
        calls.append(
            ToolCall(
                id=call.get('id') or f'call_{len(calls)}',
                name=call['function']['name'],
                arguments=arguments,
                raw_arguments=raw,
            )
        )
    return calls


class ChatProvider:
    """One OpenAI-compatible chat endpoint: Groq or Ollama."""

    def __init__(
        self,
        settings,
        http=None,
        sleep=time.sleep,
        clock=time.monotonic,
        max_wait_seconds=MAX_WAIT_SECONDS,
        max_retries=MAX_RETRIES,
    ):
        self.settings = settings
        # The app gives up fast so the next provider can answer; the eval waits longer.
        self.max_wait_seconds = max_wait_seconds
        self.max_retries = max_retries
        self.name = settings.name
        self.model = settings.model
        self.http = http or httpx.Client(timeout=settings.timeout_seconds)
        self.sleep = sleep
        self.clock = clock

    def chat(
        self,
        messages,
        *,
        system=None,
        tools=None,
        tool_choice=None,
        max_tokens=1024,
        temperature=0.0,
    ):
        """Send OpenAI-format messages; return a ChatResult or raise ModelError.

        `tool_choice` is a tool name to force that tool, or "required" (call some tool),
        "auto" or "none". Not every model obeys it, so the caller must still check which
        tool, if any, was called.
        """
        if self.settings.problem:
            raise ModelError(self.name, AUTH, self.settings.problem)
        body = {
            'model': self.model,
            'messages': ([{'role': 'system', 'content': system}] if system else []) + messages,
            'max_tokens': max_tokens,
            'temperature': temperature,
        }
        if tools:
            body['tools'] = to_openai_tools(tools)
        if tool_choice in ('required', 'auto', 'none'):
            body['tool_choice'] = tool_choice
        elif tool_choice:
            body['tool_choice'] = {'type': 'function', 'function': {'name': tool_choice}}

        started = self.clock()
        self.waited = 0.0
        response = self.post(body)
        latency_ms = round((self.clock() - started) * 1000)
        result = self.parse(response, latency_ms)
        return dataclasses.replace(result, rate_limit_wait_ms=round(self.waited * 1000))

    def post(self, body):
        """Send the request, waiting and trying again while the provider says "slow down"."""
        headers = {}
        if self.settings.api_key:
            headers['Authorization'] = f'Bearer {self.settings.api_key}'
        url = f'{self.settings.base_url}/chat/completions'
        for attempt in range(self.max_retries + 1):
            try:
                response = self.http.post(url, json=body, headers=headers)
            except httpx.TimeoutException as error:
                raise ModelError(
                    self.name,
                    TIMEOUT,
                    f'No answer within {self.settings.timeout_seconds:.0f} seconds.',
                ) from error
            except httpx.TransportError as error:
                raise ModelError(self.name, UNAVAILABLE, self.cannot_connect()) from error
            if response.status_code != 429:
                return response
            wait = self.retry_after(response, attempt)
            if attempt == self.max_retries or wait > self.max_wait_seconds:
                raise ModelError(
                    self.name,
                    RATE_LIMIT,
                    f'Rate limit reached (asked to wait {wait:.0f} s). Try again later, '
                    'or let the next provider answer.',
                    status=429,
                )
            self.sleep(wait)
            self.waited += wait
        raise AssertionError('unreachable')  # pragma: no cover

    @staticmethod
    def retry_after(response, attempt):
        try:
            return float(response.headers.get('retry-after', ''))
        except ValueError:
            return float(2**attempt)

    def cannot_connect(self):
        if self.name == 'ollama':
            return (
                f'Ollama is not running at {self.settings.base_url.removesuffix("/v1")}. '
                'Start the Ollama app (install it from https://ollama.com), then try again.'
            )
        return f'Cannot connect to {self.settings.base_url}. Check the internet connection.'

    def parse(self, response, latency_ms):
        status = response.status_code
        if status != 200:
            raise self.http_error(response)
        try:
            data = response.json()
            choice = data['choices'][0]
            message = choice['message']
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise ModelError(
                self.name, BAD_RESPONSE, f'Unexpected answer: {response.text[:200]}', status
            ) from error
        counts = data.get('usage') or {}
        return ChatResult(
            text=message.get('content') or '',
            tool_calls=parse_tool_calls(message),
            usage=Usage(counts.get('prompt_tokens', 0), counts.get('completion_tokens', 0)),
            provider=self.name,
            model=data.get('model') or self.model,
            latency_ms=latency_ms,
            finish_reason=choice.get('finish_reason'),
        )

    def http_error(self, response):
        status = response.status_code
        detail = self.error_detail(response)
        if status in (401, 403):
            hint = 'Check GROQ_API_KEY in backend/.env.' if self.name == 'groq' else ''
            return ModelError(self.name, AUTH, f'Key refused ({status}). {hint}'.strip(), status)
        if status == 404 or 'model_not_found' in detail or 'not found' in detail.lower():
            hint = (
                f'Run: ollama pull {self.model}'
                if self.name == 'ollama'
                else f'Check {self.name.upper()}_MODEL in backend/.env.'
            )
            return ModelError(
                self.name, MODEL_MISSING, f'Model "{self.model}" not found. {hint}', status
            )
        if status >= 500:
            return ModelError(self.name, UNAVAILABLE, f'Server error {status}: {detail}', status)
        return ModelError(self.name, BAD_REQUEST, f'Request refused ({status}): {detail}', status)

    @staticmethod
    def error_detail(response):
        try:
            error = response.json().get('error')
        except (ValueError, AttributeError):
            return response.text[:200]
        if isinstance(error, dict):
            return ' '.join(str(error.get(k, '')) for k in ('code', 'message')).strip()
        return str(error or response.text[:200])
