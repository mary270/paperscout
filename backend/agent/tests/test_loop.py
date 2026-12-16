"""Path tests for the agent loop (Laraib's note 2: against a mocked model, so they are not
flaky). A scripted model plays each path; the tools are real, in memory (library,
corrections, topic) with a fake arXiv, and the hooks are the real rules."""

import json
from unittest import TestCase

from agent import arxiv
from agent.hooks import ToolBudget, default_hooks
from agent.judge import FETCH_FAILED, INVALID_VERDICT, MODEL_UNAVAILABLE, JudgeError
from agent.library import document_text
from agent.loop import MAX_MODEL_CALLS, Tools, run_agent
from agent.tests.test_judge import PAPER, FakeArxiv, FakeModel
from llm import ChatResult, ModelError, ToolCall, Usage
from papers.library import memory_corrections, memory_library

TOPIC = 'Brain tumor segmentation in MRI with deep learning.'
PAPER_TEXT = document_text(PAPER.title, PAPER.abstract)
CLEAR = {'decision': 'keep', 'score': 0.9, 'reason': 'Glioma segmentation in MRI is the topic.'}
UNCLEAR = {'decision': 'keep', 'score': 0.55, 'reason': 'Brain MRI, but not clearly tumours.'}


def turn(*calls, text=''):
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
        provider='fake',
        model='fake-model',
        latency_ms=10,
    )


FETCH = ('fetch_arxiv', {'paper': '2410.01234'})
TOPIC_CALL = ('get_topic', {})
SEARCH = ('search_library', {'text': PAPER_TEXT, 'arxiv_id': '2410.01234'})
CORRECTIONS = ('find_similar_corrections', {'text': PAPER_TEXT, 'arxiv_id': '2410.01234'})
COMPARE = ('compare_with_saved', {'text': PAPER_TEXT, 'arxiv_id': '2410.01234'})


def verdict(arguments):
    return ('give_verdict', arguments)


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

    def run_agent(self, *turns, hooks=None):
        self.model = FakeModel(*turns)
        return run_agent(
            'https://arxiv.org/abs/2410.01234', model=self.model, tools=self.tools(), hooks=hooks
        )

    def tool_names(self, result):
        return [step.name for step in result.tool_steps]


class ClearPathTests(LoopTestCase):
    def test_fetch_topic_search_verdict(self):
        result = self.run_agent(turn(FETCH), turn(TOPIC_CALL), turn(SEARCH), turn(verdict(CLEAR)))

        self.assertEqual((result.outcome, result.path), ('verdict', 'clear'))
        self.assertEqual(
            self.tool_names(result), ['fetch_arxiv', 'get_topic', 'search_library', 'give_verdict']
        )
        self.assertEqual(result.verdict.decision, 'keep')
        self.assertEqual(result.paper, PAPER)
        self.assertEqual(result.usage, Usage(1600, 200))
        self.assertEqual((result.provider, result.model), ('fake', 'fake-model'))

    def test_every_tool_is_offered_and_a_tool_is_required(self):
        self.run_agent(turn(FETCH), turn(verdict(CLEAR)))

        request = self.model.requests[0]
        self.assertEqual(request['tool_choice'], 'required')
        self.assertEqual(
            [t['name'] for t in request['tools']],
            [
                'fetch_arxiv',
                'get_topic',
                'search_library',
                'find_similar_corrections',
                'compare_with_saved',
                'give_verdict',
            ],
        )
        self.assertIn(
            'Judge this paper: https://arxiv.org/abs/2410.01234', request['messages'][0]['content']
        )

    def test_tool_results_go_back_to_the_model(self):
        self.run_agent(turn(FETCH), turn(TOPIC_CALL), turn(verdict(CLEAR)))

        messages = self.model.requests[2]['messages']
        tool_results = [json.loads(m['content']) for m in messages if m['role'] == 'tool']
        self.assertEqual(tool_results[0]['paper']['title'], PAPER.title)
        self.assertEqual(tool_results[1], {'ok': True, 'topic': TOPIC})

    def test_two_tool_calls_in_one_turn_both_run(self):
        result = self.run_agent(turn(FETCH, TOPIC_CALL), turn(verdict(CLEAR)))

        self.assertEqual(self.tool_names(result), ['fetch_arxiv', 'get_topic', 'give_verdict'])
        self.assertEqual(len(result.model_steps), 2)


class DuplicatePathTests(LoopTestCase):
    def test_stops_after_search_library_finds_the_paper(self):
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )

        # The script has a verdict ready, but the run must stop before asking for it.
        result = self.run_agent(turn(FETCH), turn(SEARCH), turn(verdict(CLEAR)))

        self.assertEqual((result.outcome, result.path), ('duplicate', 'duplicate'))
        self.assertEqual(self.tool_names(result), ['fetch_arxiv', 'search_library'])
        self.assertEqual(result.duplicate['arxiv_id'], '2409.00001')
        self.assertIsNone(result.verdict)
        self.assertEqual(len(self.model.requests), 2)

    def test_a_related_paper_is_not_a_duplicate(self):
        self.library.add(
            arxiv_id='2409.00001',
            title='Lane detection',
            abstract='Road lanes at night.',
            decision='skip',
        )

        result = self.run_agent(turn(FETCH), turn(SEARCH), turn(verdict(CLEAR)))

        self.assertEqual(result.outcome, 'verdict')


class UnclearPathTests(LoopTestCase):
    def test_an_unclear_verdict_must_look_at_corrections_and_saved_papers(self):
        result = self.run_agent(
            turn(FETCH),
            turn(TOPIC_CALL),
            turn(SEARCH),
            turn(verdict(UNCLEAR)),
            turn(CORRECTIONS),
            turn(COMPARE),
            turn(verdict(UNCLEAR)),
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
        self.assertEqual(result.verdict.score, 0.55)

    def test_the_block_names_only_what_is_still_missing(self):
        result = self.run_agent(
            turn(FETCH),
            turn(CORRECTIONS),
            turn(verdict(UNCLEAR)),
            turn(COMPARE),
            turn(verdict(UNCLEAR)),
        )

        blocked = [s for s in result.tool_steps if s.blocked][0]
        self.assertIn('call compare_with_saved with', blocked.blocked)
        self.assertNotIn('find_similar_corrections', blocked.blocked)

    def test_the_model_may_change_its_score_after_the_evidence(self):
        result = self.run_agent(
            turn(FETCH), turn(verdict(UNCLEAR)), turn(CORRECTIONS, COMPARE), turn(verdict(CLEAR))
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
                    turn(FETCH),
                    turn(verdict(arguments)),
                    turn(CORRECTIONS, COMPARE),
                    turn(verdict(arguments)),
                )
                self.assertEqual(result.path, expected)

    def test_corrections_reach_the_model(self):
        self.corrections.add(
            correction_id=1,
            arxiv_id='2409.00009',
            title=PAPER.title,
            abstract=PAPER.abstract,
            model_said='skip',
            user_said='keep',
            note='Gliomas are brain tumours.',
        )

        self.run_agent(
            turn(FETCH),
            turn(verdict(UNCLEAR)),
            turn(CORRECTIONS),
            turn(COMPARE),
            turn(verdict(UNCLEAR)),
        )

        messages = self.model.requests[3]['messages']
        found = json.loads([m for m in messages if m['role'] == 'tool'][-1]['content'])
        self.assertEqual(found['corrections'][0]['note'], 'Gliomas are brain tumours.')


class RuleTests(LoopTestCase):
    def test_a_verdict_before_fetching_is_blocked(self):
        result = self.run_agent(turn(verdict(CLEAR)), turn(FETCH), turn(verdict(CLEAR)))

        first = result.tool_steps[0]
        self.assertIn('call fetch_arxiv first', first.blocked)
        self.assertEqual(result.outcome, 'verdict')

    def test_the_budget_blocks_more_tools_then_forces_the_verdict(self):
        result = self.run_agent(
            turn(FETCH),
            turn(TOPIC_CALL),
            turn(TOPIC_CALL),
            turn(TOPIC_CALL),
            turn(verdict(CLEAR)),
            hooks=[*default_hooks(tool_budget=3)],
        )

        blocked = result.tool_steps[3]
        self.assertIn('used all 3 tool calls', blocked.blocked)
        self.assertEqual(self.model.requests[4]['tool_choice'], 'give_verdict')
        self.assertEqual(result.outcome, 'verdict')

    def test_after_the_budget_an_unclear_verdict_is_accepted(self):
        result = self.run_agent(
            turn(FETCH),
            turn(TOPIC_CALL),
            turn(SEARCH),
            turn(verdict(UNCLEAR)),
            hooks=[*default_hooks(tool_budget=2)],
        )

        self.assertEqual((result.outcome, result.path), ('verdict', 'unclear'))

    def test_a_paper_arxiv_does_not_have_stops_at_once(self):
        self.arxiv = FakeArxiv(
            arxiv.ArxivError(arxiv.NOT_FOUND, 'arXiv has no paper with id 2401.99999.')
        )

        with self.assertRaises(JudgeError) as caught:
            self.run_agent(turn(FETCH), turn(verdict(CLEAR)))

        self.assertEqual(caught.exception.kind, FETCH_FAILED)
        self.assertIn('2401.99999', caught.exception.message)
        self.assertEqual(len(self.model.requests), 1)

    def test_without_the_rules_the_last_guard_still_refuses_an_unread_paper(self):
        # With no hooks, a verdict before fetching gets through the loop; finish() still
        # refuses it, so a verdict can never be saved without its paper.
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(turn(verdict(CLEAR)), hooks=[])

        self.assertEqual(caught.exception.kind, FETCH_FAILED)


class FailureTests(LoopTestCase):
    def test_one_invalid_verdict_is_sent_back_then_a_valid_one_counts(self):
        result = self.run_agent(
            turn(FETCH), turn(verdict({**CLEAR, 'score': 0.2})), turn(verdict(CLEAR))
        )

        self.assertEqual(result.invalid_verdicts, 1)
        told = json.loads(
            [m for m in self.model.requests[2]['messages'] if m['role'] == 'tool'][-1]['content']
        )
        self.assertIn('score 0.2 means "skip"', told['error'])
        self.assertIn('Call give_verdict again', told['error'])

    def test_two_invalid_verdicts_end_the_run(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(turn(FETCH), turn(verdict({'decision': 'maybe'})), turn(verdict(None)))

        self.assertEqual(caught.exception.kind, INVALID_VERDICT)
        self.assertIn('no valid verdict in 2 tries', caught.exception.message)

    def test_a_text_answer_gets_one_reminder(self):
        result = self.run_agent(turn(text='It looks relevant.'), turn(FETCH), turn(verdict(CLEAR)))

        reminder = self.model.requests[1]['messages'][-1]
        self.assertEqual(reminder['role'], 'user')
        self.assertIn('calling a tool', reminder['content'])
        self.assertEqual(result.outcome, 'verdict')

    def test_two_text_answers_end_the_run(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(turn(text='Relevant.'), turn(text='Still relevant.'))

        self.assertIn('without using a tool', caught.exception.message)

    def test_an_unknown_tool_is_reported_and_the_run_goes_on(self):
        result = self.run_agent(turn(('read_pdf', {'url': 'x'})), turn(FETCH), turn(verdict(CLEAR)))

        self.assertEqual(result.tool_steps[0].result['error'], 'There is no tool named read_pdf.')
        self.assertEqual(result.outcome, 'verdict')

    def test_bad_json_arguments_for_a_tool(self):
        result = self.run_agent(turn(('fetch_arxiv', None)), turn(FETCH), turn(verdict(CLEAR)))

        self.assertIn('not valid JSON', result.tool_steps[0].result['error'])

    def test_model_down(self):
        with self.assertRaises(JudgeError) as caught:
            self.run_agent(ModelError('all', 'unavailable', 'Every provider failed.'))

        self.assertEqual(caught.exception.kind, MODEL_UNAVAILABLE)

    def test_a_run_that_never_ends_is_stopped(self):
        endless = [turn(TOPIC_CALL) for _ in range(MAX_MODEL_CALLS)]

        with self.assertRaises(JudgeError) as caught:
            self.run_agent(*endless, hooks=[])

        self.assertIn(f'No verdict after {MAX_MODEL_CALLS} model calls', caught.exception.message)


class ToolBudgetHookTests(TestCase):
    def test_verdicts_never_count_against_the_budget(self):
        class FakeRun:
            tool_calls_made = 99
            budget_spent = False

        call = ToolCall('1', 'give_verdict', {}, '{}')

        self.assertIsNone(ToolBudget(3).before(call, FakeRun()))
