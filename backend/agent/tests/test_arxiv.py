"""Tests for fetch_arxiv. arXiv is never called: the replies below copy the shape of real
API answers (checked on 19 November 2026), with a made-up paper."""

import io
import tempfile
from unittest import TestCase, mock

import httpx
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from agent import arxiv
from agent.arxiv import (
    BAD_RESPONSE,
    INVALID_ID,
    NOT_FOUND,
    TIMEOUT,
    UNAVAILABLE,
    ArxivClient,
    ArxivError,
    FileCache,
    Throttle,
    parse_feed,
    run_tool,
)
from agent.arxiv_ids import ArxivId, InvalidArxivId, parse_arxiv_id

FEED_HEAD = (
    "<?xml version='1.0' encoding='UTF-8'?>\n"
    '<feed xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" '
    'xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns="http://www.w3.org/2005/Atom">\n'
    '  <id>https://arxiv.org/api/abc</id>\n'
)


def paper_feed(arxiv_id='2410.01234', version=2):
    return (
        FEED_HEAD
        + f"""
  <opensearch:totalResults>1</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/{arxiv_id}v{version}</id>
    <title>A Small Test Network for
      Glioma Segmentation in MRI</title>
    <updated>2024-10-03T09:00:00Z</updated>
    <link href="https://arxiv.org/abs/{arxiv_id}v{version}" rel="alternate" type="text/html"/>
    <link href="https://arxiv.org/pdf/{arxiv_id}v{version}" rel="related"
      type="application/pdf" title="pdf"/>
    <summary>We segment gliomas in multi-sequence MRI.
  Our model reaches a Dice score of 0.90 on BraTS.</summary>
    <category term="eess.IV" scheme="http://arxiv.org/schemas/atom"/>
    <category term="cs.CV" scheme="http://arxiv.org/schemas/atom"/>
    <published>2024-10-01T12:00:00Z</published>
    <arxiv:comment>12 pages, 4 figures</arxiv:comment>
    <arxiv:primary_category term="eess.IV"/>
    <author><name>Ada Example</name></author>
    <author><name>Ben Sample</name></author>
  </entry>
</feed>"""
    )


NOT_FOUND_FEED = FEED_HEAD + '  <opensearch:totalResults>0</opensearch:totalResults>\n</feed>'

ERROR_FEED = (
    FEED_HEAD
    + """
  <entry>
    <id>https://arxiv.org/api/errors#incorrect_id_format_for_1234</id>
    <title>Error</title>
    <summary>incorrect id format for 1234</summary>
    <author><name>arXiv api core</name></author>
  </entry>
</feed>"""
)


class ParseIdTests(TestCase):
    def test_accepts_the_forms_people_paste(self):
        cases = {
            '2410.01234': ArxivId('2410.01234', None),
            '  2410.01234v3 ': ArxivId('2410.01234', 3),
            'arXiv:2410.01234': ArxivId('2410.01234', None),
            '0704.0001': ArxivId('0704.0001', None),
            'https://arxiv.org/abs/2410.01234': ArxivId('2410.01234', None),
            'https://arxiv.org/abs/2410.01234v2?context=cs': ArxivId('2410.01234', 2),
            'http://www.arxiv.org/pdf/2410.01234v1.pdf': ArxivId('2410.01234', 1),
            'https://arxiv.org/pdf/2410.01234': ArxivId('2410.01234', None),
            'https://arxiv.org/html/2410.01234v1/': ArxivId('2410.01234', 1),
            'arxiv.org/abs/2410.01234': ArxivId('2410.01234', None),
            'https://export.arxiv.org/abs/2410.01234': ArxivId('2410.01234', None),
            'hep-th/9901001': ArxivId('hep-th/9901001', None),
            'cs/0112017v1': ArxivId('cs/0112017', 1),
            'math.gt/0309136': ArxivId('math.GT/0309136', None),
            'https://arxiv.org/abs/hep-th/9901001v2': ArxivId('hep-th/9901001', 2),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_arxiv_id(text), expected)

    def test_str_includes_the_version_only_when_given(self):
        self.assertEqual(str(ArxivId('2410.01234', 2)), '2410.01234v2')
        self.assertEqual(str(ArxivId('2410.01234', None)), '2410.01234')

    def test_refuses_what_is_not_an_arxiv_paper(self):
        cases = {
            '': 'Paste an arXiv link',
            '   ': 'Paste an arXiv link',
            'glioma segmentation': 'not an arXiv id',
            '2410.123': 'not an arXiv id',
            '2410.012345': 'not an arXiv id',
            'https://doi.org/10.1000/xyz': 'Only arxiv.org links',
            'https://example.com/abs/2410.01234': 'Only arxiv.org links',
            'https://arxiv.org/list/cs.CV/recent': 'link to a paper page',
            'https://arxiv.org/abs/': 'not an arXiv id',
        }
        for text, message in cases.items():
            with self.subTest(text=text), self.assertRaisesRegex(InvalidArxivId, message):
                parse_arxiv_id(text)

    def test_none_is_refused(self):
        with self.assertRaises(InvalidArxivId):
            parse_arxiv_id(None)


class ParseFeedTests(TestCase):
    def test_reads_every_field_and_joins_wrapped_lines(self):
        paper = parse_feed(paper_feed(), '2410.01234')

        self.assertEqual((paper.arxiv_id, paper.version), ('2410.01234', 2))
        self.assertEqual(paper.title, 'A Small Test Network for Glioma Segmentation in MRI')
        self.assertEqual(paper.authors, ['Ada Example', 'Ben Sample'])
        self.assertEqual(
            paper.abstract,
            'We segment gliomas in multi-sequence MRI. Our model reaches a Dice score of 0.90 '
            'on BraTS.',
        )
        self.assertEqual(paper.primary_category, 'eess.IV')
        self.assertEqual(paper.categories, ['eess.IV', 'cs.CV'])
        self.assertEqual(paper.published, '2024-10-01T12:00:00Z')
        self.assertEqual(paper.abs_url, 'https://arxiv.org/abs/2410.01234v2')
        self.assertEqual(paper.pdf_url, 'https://arxiv.org/pdf/2410.01234v2')
        self.assertEqual(paper.comment, '12 pages, 4 figures')

    def test_old_style_id(self):
        paper = parse_feed(paper_feed('hep-th/9901001', 1), 'hep-th/9901001')

        self.assertEqual((paper.arxiv_id, paper.version), ('hep-th/9901001', 1))

    def test_no_entry_means_not_found(self):
        with self.assertRaises(ArxivError) as caught:
            parse_feed(NOT_FOUND_FEED, '2401.99999')

        self.assertEqual(caught.exception.kind, NOT_FOUND)
        self.assertIn('2401.99999', caught.exception.message)

    def test_error_entry_means_invalid_id(self):
        with self.assertRaises(ArxivError) as caught:
            parse_feed(ERROR_FEED, '1234')

        self.assertEqual(caught.exception.kind, INVALID_ID)
        self.assertIn('incorrect id format for 1234', caught.exception.message)

    def test_reply_that_is_not_xml(self):
        with self.assertRaises(ArxivError) as caught:
            parse_feed('<html>Service unavailable', '2410.01234')

        self.assertEqual(caught.exception.kind, BAD_RESPONSE)

    def test_entry_without_a_title(self):
        title = '<title>A Small Test Network for\n      Glioma Segmentation in MRI</title>'
        feed = paper_feed().replace(title, '<title> </title>')

        with self.assertRaises(ArxivError) as caught:
            parse_feed(feed, '2410.01234')

        self.assertEqual(caught.exception.kind, BAD_RESPONSE)


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def fake_arxiv(*answers):
    """An arXiv stand-in giving each answer in turn: (status, text[, headers]) or an
    exception. Returns the client and the list of requests it received."""
    requests = []
    queue = list(answers)

    def handle(request):
        requests.append(request)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, text, *headers = answer
        return httpx.Response(status, text=text, headers=headers[0] if headers else None)

    return httpx.Client(transport=httpx.MockTransport(handle)), requests


class ClientTests(TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.throttle = Throttle(interval=3.0, clock=self.clock, sleep=self.clock.sleep)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache_dir = directory.name

    def client(self, *answers, cache=True, cache_clock=None):
        http, requests = fake_arxiv(*answers)
        cache = FileCache(self.cache_dir, clock=cache_clock or self.clock) if cache else None
        client = ArxivClient(cache=cache, http=http, throttle=self.throttle, sleep=self.clock.sleep)
        return client, requests

    def test_asks_arxiv_for_one_paper_by_id(self):
        client, requests = self.client((200, paper_feed()))

        paper = client.fetch('https://arxiv.org/abs/2410.01234v2')

        self.assertEqual(paper.title, 'A Small Test Network for Glioma Segmentation in MRI')
        url = requests[0].url
        self.assertEqual(str(url.copy_with(query=None)), 'https://export.arxiv.org/api/query')
        self.assertEqual(url.params['id_list'], '2410.01234v2')
        self.assertEqual(url.params['max_results'], '1')
        self.assertFalse(client.last_from_cache)

    def test_second_fetch_comes_from_the_cache(self):
        client, requests = self.client((200, paper_feed()))

        first = client.fetch('2410.01234')
        second = client.fetch('arXiv:2410.01234')

        self.assertEqual(first, second)
        self.assertEqual(len(requests), 1)
        self.assertTrue(client.last_from_cache)

    def test_latest_version_is_refetched_after_a_week(self):
        client, requests = self.client((200, paper_feed()), (200, paper_feed(version=3)))

        client.fetch('2410.01234')
        self.clock.now += 8 * 24 * 3600
        paper = client.fetch('2410.01234')

        self.assertEqual(paper.version, 3)
        self.assertEqual(len(requests), 2)

    def test_a_specific_version_is_cached_for_good(self):
        client, requests = self.client((200, paper_feed()))

        client.fetch('2410.01234v2')
        self.clock.now += 365 * 24 * 3600
        client.fetch('2410.01234v2')

        self.assertEqual(len(requests), 1)

    def test_a_broken_cache_file_is_ignored(self):
        client, requests = self.client((200, paper_feed()))
        FileCache(self.cache_dir).path('2410.01234').parent.mkdir(parents=True, exist_ok=True)
        FileCache(self.cache_dir).path('2410.01234').write_text('{not json', encoding='utf-8')

        paper = client.fetch('2410.01234')

        self.assertEqual(paper.version, 2)
        self.assertEqual(len(requests), 1)

    def test_old_style_ids_get_a_safe_file_name(self):
        client, _ = self.client((200, paper_feed('hep-th/9901001', 1)))

        client.fetch('hep-th/9901001')

        path = FileCache(self.cache_dir).path('hep-th/9901001')
        self.assertEqual(path.name, 'hep-th_9901001.json')
        self.assertTrue(path.exists())

    def test_waits_three_seconds_between_requests(self):
        client, _ = self.client((200, paper_feed()), (200, paper_feed('2410.05678')), cache=False)

        client.fetch('2410.01234')
        self.clock.now += 1.0  # the next request comes one second later
        client.fetch('2410.05678')

        self.assertEqual(self.clock.sleeps, [2.0])

    def test_no_wait_when_the_last_request_was_long_ago(self):
        client, _ = self.client((200, paper_feed()), (200, paper_feed('2410.05678')), cache=False)

        client.fetch('2410.01234')
        self.clock.now += 10.0
        client.fetch('2410.05678')

        self.assertEqual(self.clock.sleeps, [])

    def test_a_cache_hit_does_not_wait(self):
        client, _ = self.client((200, paper_feed()))

        client.fetch('2410.01234')
        client.fetch('2410.01234')

        self.assertEqual(self.clock.sleeps, [])

    def test_retries_when_arxiv_is_busy(self):
        client, requests = self.client(
            (503, 'busy', {'retry-after': '5'}), (200, paper_feed()), cache=False
        )

        paper = client.fetch('2410.01234')

        self.assertEqual(paper.version, 2)
        self.assertEqual(len(requests), 2)
        self.assertIn(5.0, self.clock.sleeps)

    def test_gives_up_after_the_retries(self):
        client, requests = self.client(*[(503, 'busy')] * 3, cache=False)

        with self.assertRaises(ArxivError) as caught:
            client.fetch('2410.01234')

        self.assertEqual(caught.exception.kind, UNAVAILABLE)
        self.assertIn('503', caught.exception.message)
        self.assertEqual(len(requests), 3)

    def test_does_not_wait_out_a_long_retry_after(self):
        client, requests = self.client((503, 'busy', {'retry-after': '600'}), cache=False)

        with self.assertRaises(ArxivError):
            client.fetch('2410.01234')

        self.assertEqual(len(requests), 1)
        self.assertNotIn(600.0, self.clock.sleeps)

    def test_does_not_retry_a_client_error(self):
        client, requests = self.client((400, 'bad'), cache=False)

        with self.assertRaises(ArxivError) as caught:
            client.fetch('2410.01234')

        self.assertEqual(caught.exception.kind, UNAVAILABLE)
        self.assertEqual(len(requests), 1)

    def test_timeout(self):
        client, _ = self.client(httpx.ReadTimeout('slow'), cache=False)

        with self.assertRaises(ArxivError) as caught:
            client.fetch('2410.01234')

        self.assertEqual(caught.exception.kind, TIMEOUT)

    def test_no_connection(self):
        client, _ = self.client(httpx.ConnectError('offline'), cache=False)

        with self.assertRaises(ArxivError) as caught:
            client.fetch('2410.01234')

        self.assertEqual(caught.exception.kind, UNAVAILABLE)
        self.assertIn('internet connection', caught.exception.message)

    def test_an_invalid_id_never_reaches_arxiv(self):
        client, requests = self.client()

        with self.assertRaises(ArxivError) as caught:
            client.fetch('glioma segmentation')

        self.assertEqual(caught.exception.kind, INVALID_ID)
        self.assertEqual(requests, [])

    def test_not_found_is_not_cached(self):
        client, requests = self.client((200, NOT_FOUND_FEED), (200, NOT_FOUND_FEED))

        for _ in range(2):
            with self.assertRaises(ArxivError):
                client.fetch('2401.99999')

        self.assertEqual(len(requests), 2)


class ThrottleTests(TestCase):
    def test_first_call_never_waits(self):
        clock = FakeClock()
        Throttle(3.0, clock=clock, sleep=clock.sleep).wait()

        self.assertEqual(clock.sleeps, [])

    def test_back_to_back_calls_are_spaced_out(self):
        clock = FakeClock()
        throttle = Throttle(3.0, clock=clock, sleep=clock.sleep)

        for _ in range(3):
            throttle.wait()

        self.assertEqual(clock.sleeps, [3.0, 3.0])

    def test_one_throttle_is_shared_by_default(self):
        self.assertIs(ArxivClient(http=mock.Mock()).throttle, arxiv.SHARED_THROTTLE)


class RunToolTests(TestCase):
    def client(self, *answers):
        http, _ = fake_arxiv(*answers)
        clock = FakeClock()
        return ArxivClient(http=http, throttle=Throttle(0, clock=clock, sleep=clock.sleep))

    def test_returns_the_paper_as_data(self):
        result = run_tool(self.client((200, paper_feed())), {'paper': '2410.01234'})

        self.assertTrue(result['ok'])
        self.assertFalse(result['cached'])
        self.assertEqual(result['paper']['authors'], ['Ada Example', 'Ben Sample'])

    def test_errors_come_back_as_data_not_exceptions(self):
        result = run_tool(self.client((200, NOT_FOUND_FEED)), {'paper': '2401.99999'})

        self.assertFalse(result['ok'])
        self.assertEqual(result['kind'], NOT_FOUND)

    def test_a_missing_or_wrong_argument(self):
        for arguments in (None, {}, {'paper': 2410.01234}):
            with self.subTest(arguments=arguments):
                result = run_tool(self.client(), arguments)
                self.assertEqual((result['ok'], result['kind']), (False, INVALID_ID))

    def test_tool_definition_requires_only_the_paper(self):
        self.assertEqual(arxiv.TOOL['name'], 'fetch_arxiv')
        self.assertEqual(arxiv.TOOL['parameters']['required'], ['paper'])


class FetchPaperCommandTests(SimpleTestCase):
    def run_command(self, *answers, args=()):
        http, requests = fake_arxiv(*answers)
        real_init = ArxivClient.__init__

        def init(self, cache=None, **kwargs):
            clock = FakeClock()
            real_init(self, cache=cache, http=http, throttle=Throttle(0, clock, clock.sleep))

        out = io.StringIO()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        with (
            override_settings(ARXIV_CACHE_DIR=directory.name),
            mock.patch.object(ArxivClient, '__init__', init),
        ):
            call_command('fetch_paper', *args, stdout=out)
        return out.getvalue(), requests

    def test_prints_the_paper(self):
        out, _ = self.run_command((200, paper_feed()), args=['2410.01234'])

        self.assertIn('A Small Test Network for Glioma Segmentation in MRI', out)
        self.assertIn('2410.01234v2  (eess.IV)', out)
        self.assertIn('Ada Example, Ben Sample', out)
        self.assertIn('From arXiv in', out)

    def test_reports_errors_as_a_command_error(self):
        with self.assertRaisesRegex(CommandError, r'\[not_found\] arXiv has no paper'):
            self.run_command((200, NOT_FOUND_FEED), args=['2401.99999'])


SEARCH_FEED = (
    paper_feed('2611.00001', 1).replace('</feed>', '')
    + paper_feed('2611.00002', 3).split('<opensearch:totalResults>1</opensearch:totalResults>')[1]
)


class SearchTests(TestCase):
    def client(self, *answers):
        http, requests = fake_arxiv(*answers)
        clock = FakeClock()
        return ArxivClient(http=http, throttle=Throttle(3.0, clock, clock.sleep)), requests, clock

    def test_returns_every_paper_newest_first_as_asked(self):
        client, requests, _ = self.client((200, SEARCH_FEED))

        papers = client.search('abs:glioma', max_results=25)

        self.assertEqual(
            [(p.arxiv_id, p.version) for p in papers], [('2611.00001', 1), ('2611.00002', 3)]
        )
        params = requests[0].url.params
        self.assertEqual(params['search_query'], 'abs:glioma')
        self.assertEqual(params['max_results'], '25')
        self.assertEqual((params['sortBy'], params['sortOrder']), ('submittedDate', 'descending'))

    def test_no_match_is_an_empty_list(self):
        client, _, _ = self.client((200, NOT_FOUND_FEED))

        self.assertEqual(client.search('abs:nothing'), [])

    def test_a_refused_query_is_an_error(self):
        client, _, _ = self.client((200, ERROR_FEED))

        with self.assertRaises(ArxivError) as caught:
            client.search('abs:(')

        self.assertEqual(caught.exception.kind, BAD_RESPONSE)

    def test_searches_share_the_throttle(self):
        client, _, clock = self.client((200, NOT_FOUND_FEED), (200, NOT_FOUND_FEED))

        client.search('a')
        client.search('b')

        self.assertEqual(clock.sleeps, [3.0])
