"""One model interface for PaperScout, with two providers: Groq (hosted) and Ollama (local).

Both speak OpenAI's chat-completions format, so one provider class serves both and only the
address, key and model differ. `ModelClient` tries them in order, so each can stand in for
the other when one is down or rate limited.

    from llm import ModelClient
    client = ModelClient.from_env()
    result = client.chat([{'role': 'user', 'content': 'Hello'}])
    result.text, result.provider, result.usage

This package does not import Django, so it can be tested and reused on its own.
"""

from .client import ModelClient
from .config import ProviderSettings, providers_from_env
from .provider import ChatProvider
from .types import ChatResult, ModelError, ToolCall, Usage

__all__ = [
    'ChatProvider',
    'ChatResult',
    'ModelClient',
    'ModelError',
    'ProviderSettings',
    'ToolCall',
    'Usage',
    'providers_from_env',
]
