"""Path tests for the agent loop (Laraib's note 2: against a mocked model, so they are not
flaky). A scripted model plays each path; the tools are real, in memory (library,
corrections, topic) with a fake arXiv, and the hooks are the real rules."""

import json
from unittest import TestCase

from agent import arxiv
from agent.hooks import ToolBudget, default_hooks
from agent.judge import FETCH_FAILED, INVALID_VERDICT, MODEL_UNAVAILABLE, JudgeError
from agent.loop import MAX_MODEL_CALLS, REASON_CHARS, Tools, for_model, run_agent
from agent.tests.test_judge import PAPER, FakeArxiv, FakeModel
from llm import ChatResult, ModelError, ToolCall, Usage
from papers.library import memory_corrections, memory_library

TOPIC = 'Brain tumor segmentation in MRI with deep learning.'
CLEAR = {'decision': 'keep', 'score': 0.9, 'reason': 'Glioma segmentation in MRI is the topic.'}
UNCLEAR = {'decision': 'keep', 'score': 0.55, 'reason': 'Brain MRI, but not clearly tumours.'}


def turn(*calls, text='', provider='fake', model='fake-model', waited=0):
    """One scripted model answer making these (name, arguments) tool calls."""
    tool_calls = [
        ToolCall(
            id=f'call_{index}',
            name=name,
            arguments=arguments,
            raw_arguments=json.dumps(arguments) if arguments is not None else '{bad',
        )
        for index, (name, arguments) in enumerate(calls)
    ]
    return ChatResult(
        text=text,
        tool_calls=tool_calls,
        usage=Usage(400, 50),
        provider=provider,
        model=model,
        latency_ms=10,
        rate_limit_wait_ms=waited,
    )


FETCH = ('fetch_arxiv', {'paper': '2410.01234'})
TOPIC_CALL = ('get_topic', {})
SEARCH = ('search_library', {})
CORRECTIONS = ('find_similar_corrections', {})
COMPARE = ('compare_with_saved', {})
READ = (FETCH, TOPIC_CALL, SEARCH)  # what every verdict needs first


def verdict(arguments):
    return ('give_verdict', arguments)


def reading(*then):
    """Turns that read the paper, the topic and the library, then the given turns."""
    return [turn(FETCH), turn(TOPIC_CALL), turn(SEARCH), *then]


class LoopTestCase(TestCase):
    def setUp(self):
        self.library = memory_library()
        self.corrections = memory_corrections()
        self.arxiv = FakeArxiv()

    def tools(self):
        return Tools(
            arxiv_client=self.arxiv,
            library_store=self.library,
            corrections_store=self.corrections,
            read_topic=lambda: TOPIC,
        )

    def run_agent(self, *turns, hooks=None, fallback=None, on_step=None):
        self.model = FakeModel(*turns)
        return run_agent(
            'https://arxiv.org/abs/2410.01234',
            model=self.model,
            tools=self.tools(),
            hooks=hooks,
            fallback=fallback,
            on_step=on_step,
        )

    def tool_names(self, result):
        return [step.name for step in result.tool_steps]

    def told(self, request_index, nth_tool=-1):
        """What the model was told by a tool, as of the given model request."""
        messages = self.model.requests[request_index]['messages']
        return json.loads([m for m in messages if m['role'] == 'tool'][nth_tool]['content'])


class ClearPathTests(LoopTestCase):
    def test_fetch_topic_search_verdict(self):
        result = self.run_agent(*reading(turn(verdict(CLEAR))))

        self.assertEqual((result.outcome, result.path), ('verdict', 'clear'))
        self.assertEqual(
            self.tool_names(result), ['fetch_arxiv', 'get_topic', 'search_library', 'give_verdict']
        )
        self.assertEqual(result.verdict.decision, 'keep')
        self.assertEqual(result.paper, PAPER)
        self.assertEqual(result.usage, Usage(1600, 200))
        self.assertEqual((result.provider, result.model), ('fake', 'fake-model'))
        self.assertFalse(result.fallback_used)
        self.assertEqual(len(result.run_id), 12)

    def test_paper_bound_tools_are_offered_with_no_arguments(self):
        self.run_agent(*reading(turn(verdict(CLEAR))))

        request = self.model.requests[0]
        self.assertEqual(request['tool_choice'], 'required')
        tools = {t['name']: t for t in request['tools']}
        self.assertEqual(
            list(tools),
            [
                'fetch_arxiv',
                'get_topic',
                'search_library',
                'find_similar_corrections',
                'compare_with_saved',
                'give_verdict',
            ],
        )
        for name in ('search_library', 'find_similar_corrections', 'compare_with_saved'):
            self.assertEqual(tools[name]['parameters']['properties'], {})

    def test_the_loop_searches_with_the_fetched_paper_not_the_models_text(self):
        # Seen live in W2-5a: the model searched with a shortened text. Now whatever the
        # model passes, the search uses the fetched title and abstract.
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )

        result = self.run_agent(
            turn(FETCH),
            turn(TOPIC_CALL),
            turn(('search_library', {'text': 'glioma'})),
            turn(verdict(CLEAR)),
        )

        self.assertEqual(result.outcome, 'duplicate')
        self.assertEqual(result.duplicate['why'], 'near_copy')

    def test_two_tool_calls_in_one_turn_both_run(self):
        result = self.run_agent(turn(FETCH, TOPIC_CALL), turn(SEARCH), turn(verdict(CLEAR)))

        self.assertEqual(
            self.tool_names(result), ['fetch_arxiv', 'get_topic', 'search_library', 'give_verdict']
        )
        self.assertEqual(len(result.model_steps), 3)


class ShortResultsTests(LoopTestCase):
    def test_the_model_gets_a_short_paper_and_the_step_keeps_the_full_one(self):
        result = self.run_agent(*reading(turn(verdict(CLEAR))))

        told = self.told(1, 0)['paper']
        self.assertEqual(
            set(told), {'arxiv_id', 'title', 'authors', 'categories', 'published', 'abstract'}
        )
        self.assertEqual(told['published'], '2024-10-01')
        full = result.tool_steps[0].result['paper']
        self.assertIn('pdf_url', full)

    def test_search_results_are_trimmed_to_three(self):
        for number in range(6):
            self.library.add(
                arxiv_id=f'2409.0000{number}',
                title=f'Saved paper {number}',
                abstract=f'Different text number {number}.',
                decision='skip',
            )

        result = self.run_agent(*reading(turn(verdict(CLEAR))))

        told = self.told(3)
        self.assertEqual(len(told['closest']), 3)
        self.assertEqual(set(told['closest'][0]), {'title', 'decision', 'similarity'})
        self.assertEqual(len(result.tool_steps[2].result['matches']), 5)

    def test_long_reasons_are_cut(self):
        long = {
            'ok': True,
            'kept_total': 1,
            'skipped': [],
            'kept': [{'arxiv_id': '1', 'title': 'T', 'similarity': 0.7, 'reason': 'x' * 900}],
        }

        trimmed = for_model('compare_with_saved', long)

        self.assertEqual(len(trimmed['kept'][0]['why_kept']), REASON_CHARS)
        self.assertTrue(trimmed['kept'][0]['why_kept'].endswith('…'))

    def test_errors_go_through_unchanged(self):
        error = {'ok': False, 'error': 'Nope.'}

        self.assertIs(for_model('search_library', error), error)


class DuplicatePathTests(LoopTestCase):
    def test_stops_after_search_library_finds_the_paper(self):
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )

        result = self.run_agent(*reading(turn(verdict(CLEAR))))

        self.assertEqual((result.outcome, result.path), ('duplicate', 'duplicate'))
        self.assertEqual(self.tool_names(result), ['fetch_arxiv', 'get_topic', 'search_library'])
        self.assertEqual(result.duplicate['arxiv_id'], '2409.00001')
        self.assertIsNone(result.verdict)
        self.assertEqual(len(self.model.requests), 3)

    def test_the_same_arxiv_id_is_a_duplicate(self):
        self.library.add(
            arxiv_id='2410.01234', title='Older title', abstract='Older text.', decision='skip'
        )

        result = self.run_agent(*reading(turn(verdict(CLEAR))))

        self.assertEqual(result.duplicate['why'], 'same_arxiv_id')

    def test_a_related_paper_is_not_a_duplicate(self):
        self.library.add(
            arxiv_id='2409.00001',
            title='Lane detection',
            abstract='Road lanes at night.',
            decision='skip',
        )

        self.assertEqual(self.run_agent(*reading(turn(verdict(CLEAR)))).outcome, 'verdict')


class UnclearPathTests(LoopTestCase):
    def test_an_unclear_verdict_must_look_at_corrections_and_saved_papers(self):
        result = self.run_agent(
            *reading(
                turn(verdict(UNCLEAR)), turn(CORRECTIONS), turn(COMPARE), turn(verdict(UNCLEAR))
            )
        )

        self.assertEqual((result.outcome, result.path), ('verdict', 'unclear'))
        self.assertEqual(
            self.tool_names(result),
            [
                'fetch_arxiv',
                'get_topic',
                'search_library',
                'give_verdict',
                'find_similar_corrections',
                'compare_with_saved',
                'give_verdict',
            ],
        )
        blocked = result.tool_steps[3]
        self.assertIn('score of 0.55 is unclear', blocked.blocked)
        self.assertIn('find_similar_corrections and compare_with_saved', blocked.blocked)

    def test_the_block_names_only_what_is_still_missing(self):
        result = self.run_agent(
            *reading(
                turn(CORRECTIONS), turn(verdict(UNCLEAR)), turn(COMPARE), turn(verdict(UNCLEAR))
            )
        )

        blocked = [s for s in result.tool_steps if s.blocked][0]
        self.assertIn('call compare_with_saved with', blocked.blocked)
        self.assertNotIn('find_similar_corrections', blocked.blocked)

    def test_the_model_may_change_its_score_after_the_evidence(self):
        result = self.run_agent(
            *reading(turn(verdict(UNCLEAR)), turn(CORRECTIONS, COMPARE), turn(verdict(CLEAR)))
        )

        self.assertEqual((result.path, result.verdict.score), ('unclear', 0.9))

    def test_the_band_edges(self):
        for score, expected in (
            (0.39, 'clear'),
            (0.40, 'unclear'),
            (0.69, 'unclear'),
            (0.70, 'clear'),
        ):
            with self.subTest(score=score):
                decision = 'keep' if score >= 0.5 else 'skip'
                arguments = {
                    'decision': decision,
                    'score': score,
                    'reason': 'A reason long enough.',
                }
                result = self.run_agent(
                    *reading(
                        turn(verdict(arguments)),
                        turn(CORRECTIONS, COMPARE),
                        turn(verdict(arguments)),
                    )
                )
                self.assertEqual(result.path, expected)

    def test_corrections_reach_the_model_trimmed(self):
        self.corrections.add(
            correction_id=1,
            arxiv_id='2409.00009',
            title=PAPER.title,
            abstract=PAPER.abstract,
            model_said='skip',
            user_said='keep',
            note='Gliomas are brain tumours.',
        )

        self.run_agent(*reading(turn(CORRECTIONS), turn(COMPARE), turn(verdict(UNCLEAR))))

        found = self.told(4)
        self.assertEqual(found['corrections'][0]['note'], 'Gliomas are brain tumours.')
        self.assertEqual(found['corrections'][0]['user_said'], 'keep')

    def test_compare_tells_the_model_why_papers_were_kept(self):
        self.library.add(
            arxiv_id='2409.00001',
            title='Meningioma detection in MRI',
            abstract='Brain tumours in MRI.',
            decision='keep',
            reason='Brain tumour detection in MRI.',
        )

        self.run_agent(*reading(turn(COMPARE), turn(verdict(CLEAR))))

        told = self.told(4)
        self.assertEqual(told['kept'][0]['why_kept'], 'Brain tumour detection in MRI.')


class RuleTests(LoopTestCase):
    def test_a_verdict_before_reading_is_blocked_and_says_what_is_missing(self):
        result = self.run_agent(
            turn(FETCH), turn(verdict(CLEAR)), turn(TOPIC_CALL), turn(SEARCH), turn(verdict(CLEAR))
        )

        first = result.tool_steps[1]
        self.assertEqual(
            first.blocked, 'Blocked: before a verdict, call get_topic, search_library.'
        )
        self.assertEqual(result.outcome, 'verdict')

    def test_a_paper_bound_tool_before_fetching_says_to_fetch(self):
        result = self.run_agent(turn(SEARCH), *reading(turn(verdict(CLEAR))))

        self.assertIn('Call fetch_arxiv first', result.tool_steps[0].result['error'])

    def test_the_budget_blocks_more_tools_then_forces_the_verdict(self):
        result = self.run_agent(
            *reading(turn(TOPIC_CALL), turn(verdict(CLEAR))), hooks=[*default_hooks(tool_budget=3)]
        )

        blocked = result.tool_steps[3]
        self.assertIn('used all 3 tool calls', blocked.blocked)
        self.assertEqual(self.model.requests[4]['tool_choice'], 'give_verdict')
        self.assertEqual(result.outcome, 'verdict')

    def test_after_the_budget_an_unclear_verdict_is_accepted(self):
        result = self.run_agent(
            *reading(turn(verdict(UNCLEAR))), hooks=[*default_hooks(tool_budget=3)]
        )

        self.assertEqual((result.outcome, result.path), ('verdict', 'unclear'))

    def test_a_paper_arxiv_does_not_have_stops_at_once(self):
        self.arxiv = FakeArxiv(
            arxiv.ArxivError(arxiv.NOT_FOUND, 'arXiv has no paper with id 2401.99999.')
        )

        with self.assertRaises(JudgeError) as caught:
            self.run_agent(*reading(turn(verdict(CLEAR))))

        self.assertEqual(caught.exception.kind, FETCH_FAILED)
        self.assertEqual(len(self.model.requests), 1)

    def test_without_the_rules_the_last_guard_still_refuses_an_unread_paper(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(turn(verdict(CLEAR)), hooks=[])

        self.assertEqual(caught.exception.kind, FETCH_FAILED)


class FallbackTests(LoopTestCase):
    def test_two_invalid_verdicts_switch_to_the_fallback_which_continues(self):
        fallback = FakeModel(turn(verdict(CLEAR), provider='groq', model='qwen/qwen3.8-27b'))

        result = self.run_agent(
            *reading(turn(verdict({**CLEAR, 'score': 0.2})), turn(verdict({'decision': 'maybe'}))),
            fallback=fallback,
        )

        self.assertTrue(result.fallback_used)
        self.assertEqual(result.verdict.decision, 'keep')
        self.assertEqual((result.provider, result.model), ('groq', 'qwen/qwen3.8-27b'))
        switch = [s for s in result.steps if s.kind == 'switch'][0]
        self.assertEqual(switch.result['reason'], '2 invalid verdicts')
        # The fallback sees the whole conversation so far, including both invalid verdicts.
        roles = [m['role'] for m in fallback.requests[0]['messages']]
        self.assertEqual(roles.count('tool'), 5)

    def test_the_fallback_failing_twice_ends_the_run(self):
        fallback = FakeModel(turn(verdict({'decision': 'maybe'})), turn(verdict(None)))

        with self.assertRaises(JudgeError) as caught:
            self.run_agent(
                *reading(turn(verdict({'x': 1})), turn(verdict({'y': 2}))), fallback=fallback
            )

        self.assertEqual(caught.exception.kind, INVALID_VERDICT)
        self.assertEqual(len(fallback.requests), 2)

    def test_without_a_fallback_two_invalid_verdicts_end_the_run(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(*reading(turn(verdict({'decision': 'maybe'})), turn(verdict(None))))

        self.assertIn('no valid verdict in 2 tries', caught.exception.message)

    def test_one_invalid_verdict_is_sent_back_with_what_to_fix(self):
        result = self.run_agent(
            *reading(turn(verdict({**CLEAR, 'score': 0.2})), turn(verdict(CLEAR)))
        )

        self.assertEqual(result.invalid_verdicts, 1)
        told = self.told(4)
        self.assertIn('score 0.2 means "skip"', told['error'])


class StepLogTests(LoopTestCase):
    def test_every_step_is_reported_with_the_run_id(self):
        seen = []

        result = self.run_agent(
            *reading(turn(verdict(CLEAR))), on_step=lambda run_id, step: seen.append((run_id, step))
        )

        self.assertEqual({run_id for run_id, _ in seen}, {result.run_id})
        self.assertEqual([step.kind for _, step in seen], ['model', 'tool'] * 4)
        self.assertEqual(seen[-1][1].result['accepted'], True)

    def test_rate_limit_waits_are_recorded(self):
        result = self.run_agent(
            turn(FETCH, waited=1500),
            turn(TOPIC_CALL),
            turn(SEARCH, waited=500),
            turn(verdict(CLEAR)),
        )

        self.assertEqual(result.rate_limit_wait_ms, 2000)


class FailureTests(LoopTestCase):
    def test_a_text_answer_gets_one_reminder(self):
        result = self.run_agent(turn(text='It looks relevant.'), *reading(turn(verdict(CLEAR))))

        reminder = self.model.requests[1]['messages'][-1]
        self.assertIn('calling a tool', reminder['content'])
        self.assertEqual(result.outcome, 'verdict')

    def test_two_text_answers_end_the_run(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(turn(text='Relevant.'), turn(text='Still relevant.'))

        self.assertIn('without using a tool', caught.exception.message)

    def test_an_unknown_tool_is_reported_and_the_run_goes_on(self):
        result = self.run_agent(turn(('read_pdf', {'url': 'x'})), *reading(turn(verdict(CLEAR))))

        self.assertEqual(result.tool_steps[0].result['error'], 'There is no tool named read_pdf.')
        self.assertEqual(result.outcome, 'verdict')

    def test_bad_json_arguments_for_a_tool(self):
        result = self.run_agent(turn(('fetch_arxiv', None)), *reading(turn(verdict(CLEAR))))

        self.assertIn('not valid JSON', result.tool_steps[0].result['error'])

    def test_model_down(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(ModelError('all', 'unavailable', 'Every provider failed.'))

        self.assertEqual(caught.exception.kind, MODEL_UNAVAILABLE)

    def test_a_run_that_never_ends_is_stopped(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(*[turn(TOPIC_CALL) for _ in range(MAX_MODEL_CALLS)], hooks=[])

        self.assertIn(f'No verdict after {MAX_MODEL_CALLS} model calls', caught.exception.message)


class ToolBudgetHookTests(TestCase):
    def test_verdicts_never_count_against_the_budget(self):
        class FakeRun:
            tool_calls_made = 99
            budget_spent = False

        self.assertIsNone(ToolBudget(3).before(ToolCall('1', 'give_verdict', {}, '{}'), FakeRun()))


class BrokenLibraryTests(LoopTestCase):
    def test_a_failed_library_search_still_allows_a_verdict(self):
        class Broken:
            def search(self, *args, **kwargs):
                raise RuntimeError('chroma is down')

            def get(self, arxiv_id):
                raise RuntimeError('chroma is down')

        self.library = Broken()

        result = self.run_agent(*reading(turn(verdict(CLEAR))))

        self.assertFalse(result.tool_steps[2].result['ok'])
        self.assertEqual(result.outcome, 'verdict')


class ToolUseFailedTests(LoopTestCase):
    """Seen live: Groq answered 400 tool_use_failed ("Tool choice is required, but model did
    not call a tool") and the whole run failed as if Groq were down."""

    def refused(self):
        return ModelError(
            'groq',
            'bad_request',
            'Request refused (400): tool_use_failed Tool choice is required, '
            'but model did not call a tool',
        )

    def test_one_refusal_gets_a_reminder_and_the_run_goes_on(self):
        result = self.run_agent(
            turn(FETCH), self.refused(), turn(TOPIC_CALL), turn(SEARCH), turn(verdict(CLEAR))
        )

        self.assertEqual(result.outcome, 'verdict')
        failed = [s for s in result.model_steps if 'tool_use_failed' in s.name]
        self.assertEqual(len(failed), 1)
        self.assertIn('calling one of the tools', self.model.requests[2]['messages'][-1]['content'])

    def test_two_refusals_end_the_run_as_invalid_not_as_an_outage(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(turn(FETCH), self.refused(), self.refused())

        self.assertEqual(caught.exception.kind, INVALID_VERDICT)

    def test_other_refusals_are_still_outages(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(
                ModelError('groq', 'bad_request', 'Request refused (400): max_tokens too large')
            )

        self.assertEqual(caught.exception.kind, MODEL_UNAVAILABLE)
