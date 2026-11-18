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

DEFAULT_ORDER = 'groq,ollama'


@dataclass(frozen=True)
class ProviderSettings:
    name: str
    base_url: str
    model: str
    api_key: str | None = None
    # Why it cannot be used, or None when it can. A provider that is not set up is left
    # out of the failover order instead of failing every request.
    problem: str | None = None


def _get(environ, name, default=''):
    return (environ.get(name) or '').strip() or default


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
