"""Tests for reading a paper's sections from arXiv's HTML version, and for the paper at a
glance. The HTML copies the structure of real arXiv pages (checked 23 November 2026), with
made-up text."""

import json
import tempfile
from pathlib import Path
from unittest import TestCase

import httpx
from pydantic import ValidationError

from agent.arxiv import Throttle
from agent.crux import ABSTRACT_ONLY, FULL_TEXT, Crux, CruxError, crux_tool, paper_text, summarize
from agent.fulltext import FullTextClient, Sections, parse_sections
from agent.tests.test_judge import PAPER, FakeModel
from llm import ChatResult, ModelError, ToolCall, Usage

LONG = 'This sentence fills the section with enough words to be kept. ' * 3


def section(title, body, sub=False):
    tag, level = ('h3', 'subsection') if sub else ('h2', 'section')
    return (
        f'<section class="ltx_{level}"><{tag} class="ltx_title ltx_title_{level}">'
        f'<span class="ltx_tag">1 </span>{title}</{tag}><div class="ltx_para"><p>{body}</p>'
        f'</div></section>'
    )


PAGE = (
    '<html><body><article class="ltx_document">'
    '<div class="ltx_abstract"><p>An abstract.</p></div>'
    + section(
        'Introduction',
        'Gliomas are common. '
        + LONG
        + section(
            'Research Gap and Contributions',
            'Earlier work ignores tumour regions. ' + LONG,
            sub=True,
        ),
    )
    + section('Methods', 'We train a U-Net. ' + LONG)
    + section(
        'Discussion',
        'The model works. '
        + LONG
        + section('Limitations and Future Directions', 'One dataset only. ' + LONG, sub=True),
    )
    + section('Conclusion', 'Tumour-aware learning helps. ' + LONG)
    + section('Acknowledgements', 'We thank everyone. ' + LONG)
    + '</article></body></html>'
)


class ParseSectionsTests(TestCase):
    def test_finds_the_wanted_parts_including_subsections(self):
        found = parse_sections(PAGE, '2611.00001')

        self.assertEqual(
            set(found.parts),
            {
                'introduction',
                'research_gap',
                'discussion',
                'limitations',
                'future_work',
                'conclusion',
            },
        )
        self.assertEqual(found.titles['research_gap'], 'Research Gap and Contributions')
        self.assertEqual(found.titles['limitations'], 'Limitations and Future Directions')
        self.assertTrue(found.parts['conclusion'].startswith('Tumour-aware learning helps.'))
        self.assertNotIn('Acknowledgements', found.titles.values())
        self.assertTrue(found.found)

    def test_section_numbers_and_titles_are_not_in_the_text(self):
        found = parse_sections(PAGE, '2611.00001')

        self.assertNotIn('Conclusion', found.parts['conclusion'])

    def test_a_page_without_sections_finds_nothing(self):
        found = parse_sections(
            '<html><body><p>HTML is not available for this paper.</p></body></html>', 'x'
        )

        self.assertFalse(found.found)

    def test_long_sections_are_cut_and_the_introduction_keeps_its_end(self):
        page = section('Introduction', 'START ' + 'word ' * 2000 + 'END') + section(
            'Conclusion', 'BEGIN ' + 'word ' * 2000
        )

        found = parse_sections(page, 'x')

        self.assertLessEqual(len(found.parts['introduction']), 2500)
        self.assertTrue(found.parts['introduction'].endswith('END'))
        self.assertTrue(found.parts['conclusion'].startswith('BEGIN'))
        self.assertLessEqual(len(found.parts['conclusion']), 2500)

    def test_an_empty_heading_is_skipped(self):
        found = parse_sections(section('Conclusion', 'Short.'), 'x')

        self.assertFalse(found.found)


class FullTextClientTests(TestCase):
    def client(self, *answers, cache=True):
        requests = []
        queue = list(answers)

        def handle(request):
            requests.append(request)
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer[0], text=answer[1])

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        client = FullTextClient(
            cache_dir=Path(directory.name) if cache else None,
            http=httpx.Client(transport=httpx.MockTransport(handle)),
            throttle=Throttle(0),
        )
        return client, requests

    def test_fetches_the_versioned_html_page(self):
        client, requests = self.client((200, PAGE))

        found = client.sections('2611.00001', 2)

        self.assertEqual(str(requests[0].url), 'https://arxiv.org/html/2611.00001v2')
        self.assertTrue(found.found)

    def test_caches_the_result(self):
        client, requests = self.client((200, PAGE))

        client.sections('2611.00001', 1)
        again = client.sections('2611.00001', 1)

        self.assertEqual(len(requests), 1)
        self.assertTrue(again.found)

    def test_no_html_version_is_cached_as_nothing_found(self):
        client, requests = self.client((404, 'Not found'))

        self.assertFalse(client.sections('cs/0112017').found)
        self.assertFalse(client.sections('cs/0112017').found)
        self.assertEqual(len(requests), 1)

    def test_a_network_failure_is_not_cached(self):
        client, requests = self.client(httpx.ConnectError('offline'), (200, PAGE))

        self.assertFalse(client.sections('2611.00001').found)
        self.assertTrue(client.sections('2611.00001').found)
        self.assertEqual(len(requests), 2)


GOOD_CRUX = {
    'problem': {'text': 'Predicting IDH status in gliomas.', 'source': 'abstract'},
    'research_gap': {'text': 'Earlier work ignores tumour regions.', 'source': 'research_gap'},
    'approach': {'text': 'A tumour-aware U-Net.', 'source': 'abstract'},
    'results': {'text': 'It beats an MRI-only baseline.', 'source': 'abstract'},
    'limitations': {'text': 'One dataset only.', 'source': 'limitations'},
    'future_work': {'text': '', 'source': 'not_stated'},
}


def crux_answer(arguments, name='give_crux'):
    call = ToolCall('c1', name, arguments, json.dumps(arguments) if arguments is not None else '{x')
    return ChatResult(
        text='',
        tool_calls=[call],
        usage=Usage(800, 300),
        provider='fake',
        model='fake-model',
        latency_ms=5,
    )


class CruxModelTests(TestCase):
    def test_a_good_crux(self):
        crux = Crux.model_validate(GOOD_CRUX)

        self.assertEqual(crux.research_gap.source, 'research_gap')
        self.assertEqual(crux.future_work.text, '')

    def test_a_stated_point_needs_text(self):
        with self.assertRaisesRegex(ValidationError, 'the text is empty'):
            Crux.model_validate({**GOOD_CRUX, 'results': {'text': '  ', 'source': 'abstract'}})

    def test_not_stated_drops_any_text(self):
        crux = Crux.model_validate(
            {**GOOD_CRUX, 'future_work': {'text': 'A guess.', 'source': 'not_stated'}}
        )

        self.assertEqual(crux.future_work.text, '')

    def test_refuses_unknown_sources_and_missing_points(self):
        for bad in (
            {**GOOD_CRUX, 'problem': {'text': 'x', 'source': 'my memory'}},
            {k: v for k, v in GOOD_CRUX.items() if k != 'results'},
        ):
            with self.subTest(bad=list(bad)), self.assertRaises(ValidationError):
                Crux.model_validate(bad)

    def test_tool_schema_is_flat_with_all_six_points(self):
        schema = crux_tool()['parameters']

        self.assertEqual(len(schema['required']), 6)
        self.assertNotIn('$defs', json.dumps(schema))
        self.assertIn('not_stated', schema['properties']['problem']['properties']['source']['enum'])


class SummarizeTests(TestCase):
    sections = Sections(
        '2410.01234',
        {
            'research_gap': 'Earlier work ignores tumour regions.',
            'limitations': 'One dataset.',
            'future_work': 'One dataset.',
        },
        {
            'research_gap': 'Research Gap',
            'limitations': 'Limitations and Future Directions',
            'future_work': 'Limitations and Future Directions',
        },
    )

    def test_full_text_summary(self):
        model = FakeModel(crux_answer(GOOD_CRUX))

        result = summarize(PAPER, self.sections, model)

        self.assertEqual(result.basis, FULL_TEXT)
        self.assertEqual(result.crux.limitations.text, 'One dataset only.')
        request = model.requests[0]
        self.assertEqual(request['tool_choice'], 'give_crux')
        text = request['messages'][0]['content']
        self.assertIn('[abstract]', text)
        self.assertIn('[research_gap] (Research Gap)', text)
        # One section that fills two parts is sent once.
        self.assertEqual(text.count('Limitations and Future Directions'), 1)

    def test_without_html_it_uses_the_abstract_and_says_so(self):
        result = summarize(PAPER, Sections('x', {}, {}), FakeModel(crux_answer(GOOD_CRUX)))

        self.assertEqual(result.basis, ABSTRACT_ONLY)

    def test_an_invalid_answer_is_asked_again_with_the_problem(self):
        model = FakeModel(crux_answer({'problem': 'x'}), crux_answer(GOOD_CRUX))

        result = summarize(PAPER, self.sections, model)

        self.assertEqual(result.usage, Usage(1600, 600))
        retry = model.requests[1]['messages'][0]['content']
        self.assertIn('Your last answer was not accepted', retry)

    def test_two_invalid_answers_raise(self):
        with self.assertRaises(CruxError):
            summarize(
                PAPER, self.sections, FakeModel(crux_answer(None), crux_answer({}, name='other'))
            )

    def test_a_model_outage_raises(self):
        with self.assertRaises(CruxError):
            summarize(PAPER, self.sections, FakeModel(ModelError('all', 'unavailable', 'Down.')))

    def test_paper_text_without_sections(self):
        self.assertIn('[abstract]', paper_text(PAPER, None))
