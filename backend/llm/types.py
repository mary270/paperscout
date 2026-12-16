from dataclasses import dataclass, field
from typing import Any

# What went wrong, in words the caller can act on. `ModelClient` moves on to the next
# provider only for the kinds that another provider could fix.
AUTH = 'auth'  # missing or wrong API key
RATE_LIMIT = 'rate_limit'  # still limited after waiting, or the wait would be too long
UNAVAILABLE = 'unavailable'  # cannot connect, or the provider answered 5xx
TIMEOUT = 'timeout'
MODEL_MISSING = 'model_missing'  # the model name is unknown (Ollama: not pulled yet)
BAD_REQUEST = 'bad_request'  # our request was wrong; another provider will not help
BAD_RESPONSE = 'bad_response'  # the answer was not the JSON shape we expect

FAILOVER_KINDS = frozenset({RATE_LIMIT, UNAVAILABLE, TIMEOUT, MODEL_MISSING, BAD_RESPONSE})


class ModelError(Exception):
    def __init__(self, provider, kind, message, status=None):
        super().__init__(f'{provider}: {message}')
        self.provider = provider
        self.kind = kind
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    # None when the model wrote arguments that are not valid JSON. The raw text is kept so
    # the caller can show the model what it got wrong.
    arguments: dict[str, Any] | None
    raw_arguments: str


@dataclass(frozen=True)
class ChatResult:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    provider: str
    model: str
    latency_ms: int
    finish_reason: str | None = None
    # Errors from providers tried before this one, so a trace can show the failover.
    failed_over_from: list[ModelError] = field(default_factory=list)
    # Part of latency_ms spent waiting because the provider said "too many requests" (429).
    rate_limit_wait_ms: int = 0
