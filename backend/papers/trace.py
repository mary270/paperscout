"""Saving an agent run's steps and describing each one in plain words, for the trace view.

Every run is saved (a verdict, a duplicate, or a failure), so "what did the agent do?" can
always be answered. The steps come from the loop's on_step callback, so a run that fails
part-way keeps the steps it made.
"""

import json

from django.db import transaction

from .agent_log import clip
from .models import AgentRun, AgentStep


def step_view(step):
    """(status, summary): how the trace shows one step. Status is one of model, switch,
    ok, accepted, blocked, invalid, stopped and error."""
    if step.kind == 'model':
        text = f'{step.name} chose its next step in {step.latency_ms / 1000:.1f} s'
        if step.rate_limit_wait_ms:
            text += f' ({step.rate_limit_wait_ms / 1000:.1f} s of it waiting for the rate limit)'
        if 'tool_use_failed' in step.name:
            return 'error', 'The model wrote text instead of calling a tool; it was reminded.'
        return 'model', text
    if step.kind == 'switch':
        reason = (step.result or {}).get('reason', 'invalid verdicts')
        return 'switch', f'Switched to the fallback model after {reason}.'
    if step.blocked:
        return 'blocked', step.blocked.removeprefix('Blocked: ')
    result = step.result if isinstance(step.result, dict) else {}
    if step.name == 'give_verdict':
        if result.get('invalid'):
            return 'invalid', 'Invalid verdict: ' + result.get('error', '').splitlines()[-1]
        verdict = result.get('verdict', {})
        return 'accepted', f'Verdict: {verdict.get("decision")} {verdict.get("score"):.2f}'
    if not result.get('ok'):
        return 'error', f'{step.name} failed: {result.get("error", "")[:160]}'
    return 'ok', describe_tool(step.name, result)


def describe_tool(name, result):
    if name == 'fetch_arxiv':
        return f'Read the paper: {result["paper"]["title"]}'
    if name == 'get_topic':
        return 'Read your research topic.'
    if name == 'search_library':
        duplicate = result.get('duplicate')
        if duplicate:
            why = 'the same arXiv id' if duplicate.get('why') == 'same_arxiv_id' else 'a near-copy'
            return (
                f'Found it in your library ({why}, similarity {duplicate["similarity"]:.2f}): '
                f'"{duplicate["title"]}". Stopped: not judged again.'
            )
        matches = result.get('matches') or []
        if not matches:
            return 'Checked your library: it is empty.'
        best = matches[0]
        return (
            f'Checked your library: not a duplicate. Closest saved paper {best["similarity"]:.2f}: '
            f'"{best["title"]}".'
        )
    if name == 'find_similar_corrections':
        found = result.get('corrections') or []
        if not found:
            return 'Looked for your corrections on similar papers: none yet.'
        first = found[0]
        return (
            f'Found {len(found)} of your corrections on similar papers. Closest '
            f'({first["similarity"]:.2f}): "{first["title"]}", where you said {first["user_said"]}.'
        )
    if name == 'compare_with_saved':
        kept = result.get('kept') or []
        if not kept:
            return 'Compared with your saved papers: you have not kept any yet.'
        return (
            f'Compared with your {result.get("kept_total", len(kept))} kept papers. Closest '
            f'({kept[0]["similarity"]:.2f}): "{kept[0]["title"]}".'
        )
    return f'{name}: ' + json.dumps(result)[:160]


def save_run(run_id, pasted, steps, *, outcome, paper=None, path='', error=''):
    """Save one run and its steps. `steps` are the loop's Step objects, in order."""
    if not run_id:
        return None
    model_steps = [s for s in steps if s.kind == 'model']
    with transaction.atomic():
        run = AgentRun.objects.create(
            run_id=run_id,
            paper=paper,
            pasted=pasted[:500],
            outcome=outcome,
            path=path,
            error=error[:500],
            input_tokens=sum(s.usage.input_tokens for s in model_steps if s.usage),
            output_tokens=sum(s.usage.output_tokens for s in model_steps if s.usage),
            latency_ms=sum(s.latency_ms for s in steps),
            rate_limit_wait_ms=sum(s.rate_limit_wait_ms for s in model_steps),
        )
        AgentStep.objects.bulk_create(
            [
                AgentStep(
                    run=run,
                    position=position,
                    kind=step.kind,
                    name=step.name,
                    status=view[0],
                    summary=view[1][:600],
                    arguments=clip(step.arguments),
                    result=clip(step.result) if isinstance(step.result, dict | list) else None,
                    latency_ms=step.latency_ms,
                    input_tokens=step.usage.input_tokens if step.usage else 0,
                    output_tokens=step.usage.output_tokens if step.usage else 0,
                    rate_limit_wait_ms=step.rate_limit_wait_ms,
                )
                for position, (step, view) in enumerate(
                    ((step, step_view(step)) for step in steps), start=1
                )
            ]
        )
    return run
