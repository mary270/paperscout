"""The agent's step log: one JSON line per model call, tool call, block and model switch.

Written to settings.AGENT_LOG (backend/logs/agent.jsonl by default, not committed), so
a run can be inspected after the fact, and the time of each call shows where a slow run
spent it (for example waiting for the provider's rate limit). The trace view (W2-6) reads
the same steps from the database; this file is the raw record.
"""

import json
import logging
import threading
from datetime import UTC, datetime

from django.conf import settings

log = logging.getLogger(__name__)
_lock = threading.Lock()
MAX_STRING = 300


def clip(value):
    """Long strings (abstracts, reasons) are cut so the log stays readable."""
    if isinstance(value, str):
        return value if len(value) <= MAX_STRING else value[:MAX_STRING] + '…'
    if isinstance(value, dict):
        return {key: clip(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clip(item) for item in value[:10]]
    return value


def entry(run_id, step):
    record = {
        'time': datetime.now(UTC).isoformat(timespec='milliseconds'),
        'run_id': run_id,
        'kind': step.kind,
        'name': step.name,
        'latency_ms': step.latency_ms,
    }
    if step.kind == 'model' and step.usage is not None:
        record['input_tokens'] = step.usage.input_tokens
        record['output_tokens'] = step.usage.output_tokens
        record['rate_limit_wait_ms'] = step.rate_limit_wait_ms
    if step.kind in ('tool', 'switch'):
        result = step.result if isinstance(step.result, dict) else {}
        record['arguments'] = clip(step.arguments)
        record['ok'] = result.get('ok', step.kind == 'switch')
        if step.blocked:
            record['blocked'] = step.blocked
        elif result.get('error'):
            record['error'] = clip(result['error'])
        if step.kind == 'switch':
            record['result'] = result
    return record


def log_step(run_id, step):
    """Append one step. Never raises: losing a log line must not lose a judgement."""
    path = settings.AGENT_LOG
    if not path:
        return
    try:
        line = json.dumps(entry(run_id, step), ensure_ascii=False)
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('a', encoding='utf-8') as file:
                file.write(line + '\n')
    except Exception:  # noqa: BLE001
        log.exception('Could not write the agent log.')
