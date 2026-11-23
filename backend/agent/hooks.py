"""Hooks: checks that run around every tool call in the agent loop.

The model chooses its tools, but some choices must not happen, whatever the model thinks.
Each rule is a hook with two chances to act:

    before(call, run) -> None to allow the call, or a message saying why it is blocked
    after(call, result, run) -> None, or stops the run by setting run.stop_reason

A blocked call is not run. The message goes back to the model as the tool's result, so it
can correct itself, and the block is recorded in the trace. The rules are in code, not
only in the prompt, so the path tests can rely on them.
"""

from .verdict import UNCLEAR_HIGH, UNCLEAR_LOW

VERDICT = 'give_verdict'
FETCH = 'fetch_arxiv'
TOPIC = 'get_topic'
SEARCH = 'search_library'
CORRECTIONS = 'find_similar_corrections'
COMPARE = 'compare_with_saved'

DEFAULT_TOOL_BUDGET = 8


class Hook:
    def before(self, call, run):
        return None

    def after(self, call, result, run):
        return None


class ReadBeforeVerdict(Hook):
    """Rule 1: no verdict before the agent has read the paper and the topic, and checked
    the library. The library check is what makes the duplicate stop (rule 2) reliable: a
    model that skipped it could judge a paper that is already saved."""

    MUST_SUCCEED = (FETCH, TOPIC)
    # The library search must be tried, but may fail: the library is a helper, and a broken
    # library must never stop the user's papers from being judged.
    MUST_TRY = (SEARCH,)

    def before(self, call, run):
        if call.name != VERDICT:
            return None
        missing = [name for name in self.MUST_SUCCEED if not run.succeeded(name)]
        missing += [name for name in self.MUST_TRY if name not in run.results]
        if not missing:
            return None
        return 'Blocked: before a verdict, call ' + ', '.join(missing) + '.'


# The old name, from W2-5a.
FetchBeforeVerdict = ReadBeforeVerdict


class StopWhenThePaperCannotBeRead(Hook):
    """A paper arXiv does not have, or an id it refuses, cannot be judged: stop at once
    with arXiv's message instead of letting the model try again and again."""

    UNREADABLE = {'invalid_id', 'not_found'}  # a network failure may pass on a retry

    def after(self, call, result, run):
        if call.name == FETCH and not result.get('ok') and result.get('kind') in self.UNREADABLE:
            run.fetch_error = result.get('error', 'The paper could not be fetched.')
            run.stop_reason = 'fetch_failed'


class StopOnDuplicate(Hook):
    """Rule 2: a paper already in the library is not judged again."""

    def after(self, call, result, run):
        if call.name == SEARCH and result.get('ok') and result.get('duplicate'):
            run.duplicate = result['duplicate']
            run.stop_reason = 'duplicate'


class UnclearNeedsEvidence(Hook):
    """Rule 3 (Laraib's note 2): a verdict with a score from 0.40 up to 0.70 is unclear.
    It is blocked until both find_similar_corrections and compare_with_saved have run, then
    the model gives its final verdict with that evidence in front of it."""

    def before(self, call, run):
        if call.name != VERDICT or run.pending_verdict is None:
            return None
        score = run.pending_verdict.score
        if not UNCLEAR_LOW <= score < UNCLEAR_HIGH:
            return None
        run.was_unclear = True
        if run.budget_spent:
            # The evidence tools are blocked by the budget now, so insisting on them would
            # block every verdict. The run is still recorded as unclear.
            return None
        missing = [name for name in (CORRECTIONS, COMPARE) if not run.succeeded(name)]
        if not missing:
            return None
        return (
            f'Blocked: a score of {score:.2f} is unclear (from {UNCLEAR_LOW:.2f} up to '
            f'{UNCLEAR_HIGH:.2f}). Before your final verdict, call '
            + ' and '.join(missing)
            + " with the paper's title and abstract, then give the verdict again."
        )


class ToolBudget(Hook):
    """Rule 4: at most `limit` tool calls besides the verdict. Agent-lab (week 4) showed a
    model can keep calling tools; after the budget, only give_verdict is allowed, and the
    loop forces it."""

    def __init__(self, limit=DEFAULT_TOOL_BUDGET):
        self.limit = limit

    def before(self, call, run):
        if call.name == VERDICT:
            return None
        if run.tool_calls_made >= self.limit:
            run.budget_spent = True
            return (
                f'Blocked: you have used all {self.limit} tool calls for this paper. Give your '
                'verdict now with give_verdict, from what you have read.'
            )
        return None

    def after(self, call, result, run):
        # Spent as soon as the last allowed call has run, not only when the next one is
        # blocked: otherwise an unclear verdict right after would be sent to fetch evidence
        # the budget no longer allows.
        if run.tool_calls_made >= self.limit:
            run.budget_spent = True


def default_hooks(tool_budget=DEFAULT_TOOL_BUDGET):
    return [
        ReadBeforeVerdict(),
        ToolBudget(tool_budget),
        UnclearNeedsEvidence(),
        StopWhenThePaperCannotBeRead(),
        StopOnDuplicate(),
    ]
