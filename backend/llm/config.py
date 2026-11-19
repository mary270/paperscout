"""Which providers to use, from environment variables (see backend/.env.example)."""

import os
from dataclasses import dataclass

GROQ_URL = 'https://api.groq.com/openai/v1'
# Used in the week 4 and 5 work: it follows tool-call instructions well on the free tier.
# The 20b model looped on multi-step questions there.
GROQ_DEFAULT_MODEL = 'openai/gpt-oss-120b'

OLLAMA_DEFAULT_URL = 'http://127.0.0.1:11434'
# Small enough for a laptop without a GPU, and trained for tool calls.
OLLAMA_DEFAULT_MODEL = 'qwen2.5:3b'

# A local model on a CPU can take over a minute on its first request, while it loads into
# memory (seen live: the first judge request timed out at 60 s).
OLLAMA_DEFAULT_TIMEOUT = 180.0

DEFAULT_ORDER = 'groq,ollama'


@dataclass(frozen=True)
class ProviderSettings:
    name: str
    base_url: str
    model: str
    api_key: str | None = None
    timeout_seconds: float = 60.0
    # Why it cannot be used, or None when it can. A provider that is not set up is left
    # out of the failover order instead of failing every request.
    problem: str | None = None


def _get(environ, name, default=''):
    return (environ.get(name) or '').strip() or default


def _seconds(environ, name, default):
    value = _get(environ, name)
    try:
        seconds = float(value) if value else default
    except ValueError as error:
        raise ValueError(f'{name} must be a number of seconds, not "{value}".') from error
    if seconds <= 0:
        raise ValueError(f'{name} must be more than 0 seconds.')
    return seconds


def groq_settings(environ):
    key = _get(environ, 'GROQ_API_KEY')
    return ProviderSettings(
        name='groq',
        base_url=_get(environ, 'GROQ_URL', GROQ_URL).rstrip('/'),
        model=_get(environ, 'GROQ_MODEL', GROQ_DEFAULT_MODEL),
        api_key=key or None,
        problem=None if key else 'GROQ_API_KEY is not set in backend/.env.',
    )


def ollama_settings(environ):
    # Ollama serves OpenAI's format under /v1.
    base = _get(environ, 'OLLAMA_URL', OLLAMA_DEFAULT_URL).rstrip('/')
    return ProviderSettings(
        name='ollama',
        base_url=f'{base}/v1',
        model=_get(environ, 'OLLAMA_MODEL', OLLAMA_DEFAULT_MODEL),
        timeout_seconds=_seconds(environ, 'OLLAMA_TIMEOUT', OLLAMA_DEFAULT_TIMEOUT),
    )


BUILDERS = {'groq': groq_settings, 'ollama': ollama_settings}


def providers_from_env(environ=None):
    """Settings for each provider in LLM_PROVIDERS order (default: groq, then ollama)."""
    environ = os.environ if environ is None else environ
    names = [n.strip().lower() for n in _get(environ, 'LLM_PROVIDERS', DEFAULT_ORDER).split(',')]
    names = [n for n in names if n]
    unknown = [n for n in names if n not in BUILDERS]
    if unknown:
        raise ValueError(
            f'LLM_PROVIDERS has unknown provider(s): {", ".join(unknown)}. '
            f'Use any of: {", ".join(BUILDERS)}.'
        )
    if not names:
        raise ValueError('LLM_PROVIDERS is empty. Use for example: groq,ollama')
    return [BUILDERS[name](environ) for name in dict.fromkeys(names)]
