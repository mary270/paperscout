"""Tests for the supervisor and the digest worker, with scripted models and fake workers."""

import json
from unittest import TestCase

from agent.digest import Brief, Ranking, by_score, check, rank
from agent.supervisor import (
    DEFAULT_TOP,
    MAX_PAPERS,
    JudgeOutcome,
    RouterError,
    asked_top,
    find_arxiv_ids,
    only_links,
    plan_request,
    route_tool,
    run_supervisor,
)
from agent.tests.test_judge import FakeModel
from llm import ChatResult, ModelError, ToolCall, Usage


def tool_answer(name, arguments):
    call = ToolCall('c1', name, arguments, json.dumps(arguments) if arguments is not None else '{x')
    return ChatResult(
        text='',
        tool_calls=[call],
        usage=Usage(300, 60),
        provider='fake',
        model='fake-model',
        latency_ms=5,
    )


def plan_answer(intent, understood='Asked something.', **extra):
    return tool_answer('make_plan', {'intent': intent, 'understood': understood, **extra})


BRIEFS = [
    Brief(
        arxiv_id='2611.00001',
        title='Lane detection',
        decision='skip',
        score=0.05,
        reason='Street scenes.',
    ),
    Brief(
        arxiv_id='2611.00002',
        title='Glioma segmentation',
        decision='keep',
        score=0.9,
        reason='Glioma segmentation in MRI.',
    ),
    Brief(
        arxiv_id='2611.00003',
        title='Grad-CAM labels',
        decision='keep',
        score=0.7,
        reason='Helps label tumours.',
        problem='Labelling is slow.',
        approach='Grad-CAM.',
    ),
]


def ranking_answer(ids, summary='A short summary of the set.'):
    order = [{'arxiv_id': i, 'why': f'Because {i} matters here.'} for i in ids]
    return tool_answer('give_ranking', {'order': order, 'summary': summary})


class FindIdsTests(TestCase):
    def test_finds_every_form_once_in_order(self):
        text = (
            'Which first? https://arxiv.org/abs/2611.17712, 2611.24440v2; arXiv:2611.13912 and '
            '(hep-th/9901001). Also 2611.17712 again.'
        )

        self.assertEqual(
            find_arxiv_ids(text), ['2611.17712', '2611.24440v2', '2611.13912', 'hep-th/9901001']
        )

    def test_ignores_numbers_and_words_that_are_not_ids(self):
        self.assertEqual(find_arxiv_ids('In 2026 I read 3 papers on version 1.5 of BraTS.'), [])

    def test_bare_links_need_no_interpretation(self):
        self.assertTrue(only_links('2611.17712', ['2611.17712']))
        self.assertTrue(only_links('2611.17712, 2611.24440', ['2611.17712', '2611.24440']))
        self.assertFalse(only_links('is 2611.17712 useful?', ['2611.17712']))
        self.assertFalse(only_links('hello', []))


class AskedTopTests(TestCase):
    def test_reads_the_number_asked_for(self):
        cases = {
            'Which 3 of these should I read first?': 3,
            'top 2 please': 2,
            'the best five': 5,
            'pick 4': 4,
            '3 papers to read': 3,
            'which should I read first?': None,
            'Is 2611.17712 useful?': None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(asked_top(text), expected)


class PlanTests(TestCase):
    def test_one_bare_link_goes_to_the_judge_without_a_model_call(self):
        model = FakeModel()

        plan = plan_request('https://arxiv.org/abs/2611.17712', model).plan

        self.assertEqual(
            (plan.intent, plan.papers, plan.decided_by), ('judge', ['2611.17712'], 'code')
        )
        self.assertEqual(plan.workers, ['judge'])
        self.assertEqual(model.requests, [])

    def test_several_bare_links_are_ranked_without_a_model_call(self):
        plan = plan_request('2611.17712 2611.24440', FakeModel()).plan

        self.assertEqual((plan.intent, plan.workers), ('rank', ['judge', 'digest']))

    def test_words_are_read_by_the_model_and_links_by_code(self):
        model = FakeModel(plan_answer('rank', 'Wants an order.'))

        routed = plan_request('Which of these first? 2611.17712 and 2611.24440', model)

        self.assertEqual(routed.plan.papers, ['2611.17712', '2611.24440'])
        self.assertEqual((routed.plan.intent, routed.plan.decided_by), ('rank', 'model'))
        self.assertEqual(routed.plan.top, DEFAULT_TOP)
        request = model.requests[0]
        self.assertEqual(request['tool_choice'], 'make_plan')
        self.assertIn('Papers found in it: 2', request['messages'][0]['content'])

    def test_the_model_does_not_choose_how_many_to_read_first(self):
        self.assertNotIn('top', route_tool()['parameters']['properties'])
        model = FakeModel(plan_answer('rank'))

        plan = plan_request(
            'Which 2 should I read first? 2611.17712 2611.24440 2611.13912', model
        ).plan

        self.assertEqual(plan.top, 2)

    def test_code_corrects_the_models_plan_when_it_does_not_fit_the_request(self):
        cases = [
            ('rank these please', plan_answer('rank'), 'unsupported', 'No arXiv links'),
            ('is this good? 2611.17712', plan_answer('rank'), 'judge', 'Only one paper'),
            (
                'summary of these 2611.17712 2611.24440',
                plan_answer('digest'),
                'rank',
                'Papers were given',
            ),
        ]
        for text, answer, intent, note in cases:
            with self.subTest(text=text):
                plan = plan_request(text, FakeModel(answer)).plan
                self.assertEqual(plan.intent, intent)
                self.assertIn(note, plan.note)

    def test_a_digest_has_no_papers_and_reads_the_days(self):
        plan = plan_request(
            'what did I keep in the last 14 days?', FakeModel(plan_answer('digest', days=14))
        ).plan

        self.assertEqual(
            (plan.intent, plan.papers, plan.days, plan.workers), ('digest', [], 14, ['digest'])
        )

    def test_too_many_papers_are_cut_and_the_plan_says_so(self):
        ids = ' '.join(f'2611.{n:05d}' for n in range(MAX_PAPERS + 3))

        plan = plan_request(ids, FakeModel()).plan

        self.assertEqual(len(plan.papers), MAX_PAPERS)
        self.assertIn(f'first {MAX_PAPERS} of {MAX_PAPERS + 3}', plan.note)

    def test_unsupported_requests(self):
        plan = plan_request(
            'write my thesis introduction', FakeModel(plan_answer('unsupported'))
        ).plan

        self.assertEqual((plan.intent, plan.workers), ('unsupported', []))

    def test_a_broken_plan_or_an_outage_is_a_router_error(self):
        for answer in (
            tool_answer('make_plan', {'intent': 'dance'}),
            tool_answer('make_plan', None),
            ModelError('all', 'unavailable', 'Down.'),
        ):
            with self.subTest(answer=type(answer).__name__), self.assertRaises(RouterError):
                plan_request('which first? 2611.17712 2611.24440', FakeModel(answer))


class DigestTests(TestCase):
    def test_a_valid_ranking_is_used(self):
        model = FakeModel(ranking_answer(['2611.00002', '2611.00003', '2611.00001']))

        result = rank(BRIEFS, 'Brain tumour MRI.', model)

        self.assertTrue(result.by_model)
        self.assertEqual(
            [r.arxiv_id for r in result.order], ['2611.00002', '2611.00003', '2611.00001']
        )
        prompt = model.requests[0]['messages'][0]['content']
        self.assertIn('Research topic: Brain tumour MRI.', prompt)
        self.assertIn('problem: Labelling is slow.', prompt)

    def test_a_ranking_that_drops_or_invents_a_paper_is_sent_back_once(self):
        model = FakeModel(
            ranking_answer(['2611.00002', '2611.09999']),
            ranking_answer(['2611.00003', '2611.00002', '2611.00001']),
        )

        result = rank(BRIEFS, 'topic', model)

        self.assertTrue(result.by_model)
        retry = model.requests[1]['messages'][0]['content']
        self.assertIn('not in the list: 2611.09999', retry)
        self.assertIn('missing: 2611.00001, 2611.00003', retry)
        self.assertEqual(result.usage, Usage(600, 120))

    def test_two_bad_rankings_fall_back_to_the_score_and_say_so(self):
        model = FakeModel(
            ranking_answer(['2611.00002']), ranking_answer(['2611.00002', '2611.00002'])
        )

        result = rank(BRIEFS, 'topic', model)

        self.assertFalse(result.by_model)
        self.assertEqual(
            [r.arxiv_id for r in result.order], ['2611.00002', '2611.00003', '2611.00001']
        )
        self.assertIn('listed twice: 2611.00002', result.problem)
        self.assertIn('Ordered by verdict and score', result.summary)

    def test_an_outage_falls_back_to_the_score(self):
        result = rank(BRIEFS, 'topic', FakeModel(ModelError('all', 'unavailable', 'Down.')))

        self.assertFalse(result.by_model)
        self.assertIn('unavailable', result.problem)

    def test_one_paper_needs_no_model(self):
        model = FakeModel()

        result = rank(BRIEFS[:1], 'topic', model)

        self.assertEqual(len(result.order), 1)
        self.assertEqual(model.requests, [])

    def test_check_and_by_score(self):
        ranking = Ranking.model_validate(
            {
                'order': [{'arxiv_id': '2611.00002', 'why': 'Relevant enough.'}],
                'summary': 'Only one here.',
            }
        )

        self.assertIn('missing: 2611.00001, 2611.00003', check(ranking, BRIEFS))
        self.assertEqual(
            [r.arxiv_id for r in by_score(BRIEFS)], ['2611.00002', '2611.00003', '2611.00001']
        )


def outcome(link, decision='keep', score=0.8, status='judged', paper_id=1):
    return JudgeOutcome(
        pasted=link,
        status=status,
        paper_id=paper_id,
        arxiv_id=link,
        title=f'Paper {link}',
        decision=decision,
        score=score,
        reason=f'Reason for {link}.',
    )


class RunSupervisorTests(TestCase):
    def test_rank_judges_each_paper_then_ranks_them(self):
        judged = []

        def judge(link):
            judged.append(link)
            return outcome(link, score={'2611.00001': 0.6, '2611.00002': 0.9}[link])

        model = FakeModel(
            plan_answer('rank', 'Wants an order.'), ranking_answer(['2611.00002', '2611.00001'])
        )

        result = run_supervisor(
            'which first? 2611.00001 2611.00002',
            model=model,
            judge=judge,
            recent=lambda days: [],
            topic='topic',
        )

        self.assertEqual(judged, ['2611.00001', '2611.00002'])
        self.assertEqual([r.arxiv_id for r in result.digest.order], ['2611.00002', '2611.00001'])
        self.assertEqual(result.usage, Usage(600, 120))
        self.assertIn('Judge 2/2: 2611.00002 -> judged (keep 0.90)', result.events)

    def test_a_failed_paper_is_reported_and_left_out_of_the_ranking(self):
        def judge(link):
            if link == '2611.00002':
                return JudgeOutcome(pasted=link, status='failed', error='arXiv has no such paper.')
            return outcome(link)

        model = FakeModel(plan_answer('rank'))

        result = run_supervisor(
            'which first? 2611.00001 2611.00002',
            model=model,
            judge=judge,
            recent=lambda days: [],
            topic='topic',
        )

        self.assertEqual(len(result.outcomes), 2)
        self.assertIn('2611.00002 -> failed (arXiv has no such paper.)', ' '.join(result.events))
        self.assertEqual(len(result.digest.order), 1)  # one paper: ranked without the model

    def test_nothing_to_rank_when_every_paper_fails(self):
        result = run_supervisor(
            'which first? 2611.00001 2611.00002',
            model=FakeModel(plan_answer('rank')),
            judge=lambda link: JudgeOutcome(pasted=link, status='failed', error='x'),
            recent=lambda days: [],
            topic='topic',
        )

        self.assertIsNone(result.digest)
        self.assertIn('nothing to rank', result.events[-1])

    def test_digest_ranks_recent_papers_without_judging(self):
        asked = []
        model = FakeModel(
            plan_answer('digest', days=7), ranking_answer(['2611.00003', '2611.00002'])
        )

        result = run_supervisor(
            'what was new this week?',
            model=model,
            judge=lambda link: self.fail('no judging'),
            recent=lambda days: asked.append(days) or BRIEFS[1:],
            topic='topic',
        )

        self.assertEqual(asked, [7])
        self.assertTrue(result.digest.by_model)
        self.assertIn('Research topic', model.requests[1]['messages'][0]['content'])

    def test_an_empty_week(self):
        result = run_supervisor(
            'what was new this week?',
            model=FakeModel(plan_answer('digest')),
            judge=None,
            recent=lambda days: [],
            topic='topic',
        )

        self.assertIsNone(result.digest)
        self.assertIn('no papers kept in the last 7 days', result.events[-1])

    def test_judge_only(self):
        result = run_supervisor(
            '2611.00001', model=FakeModel(), judge=outcome, recent=lambda days: [], topic='topic'
        )

        self.assertEqual(result.plan.intent, 'judge')
        self.assertIsNone(result.digest)
        self.assertEqual(result.usage, Usage(0, 0))
