from .config import providers_from_env
from .provider import ChatProvider
from .types import FAILOVER_KINDS, ModelError


class ModelClient:
    """Tries each provider in order. Moves on only for failures another provider can fix
    (down, slow, rate limited, model missing, garbled answer). A refused request or a bad
    key stops at once, because those are mistakes to fix, not outages to route around."""

    def __init__(self, providers):
        if not providers:
            raise ValueError('ModelClient needs at least one provider.')
        self.providers = list(providers)

    @classmethod
    def from_env(cls, environ=None, http=None):
        settings = providers_from_env(environ)
        usable = [s for s in settings if not s.problem]
        if not usable:
            problems = '; '.join(f'{s.name}: {s.problem}' for s in settings)
            raise ValueError(f'No model provider is set up. {problems}')
        return cls([ChatProvider(s, http=http) for s in usable])

    def chat(self, messages, **options):
        failures = []
        for provider in self.providers:
            try:
                result = provider.chat(messages, **options)
            except ModelError as error:
                failures.append(error)
                if error.kind not in FAILOVER_KINDS:
                    raise
                continue
            result.failed_over_from.extend(failures)
            return result
        if len(failures) == 1:
            raise failures[0]
        summary = ' | '.join(str(error) for error in failures)
        raise ModelError('all', failures[-1].kind, f'Every provider failed. {summary}')
