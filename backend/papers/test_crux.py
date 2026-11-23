"""The paper at a glance in the app: made after the verdict, saved on the paper, failing softly."""

import io
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from agent.fulltext import Sections
from agent.tests.test_crux import GOOD_CRUX, crux_answer
from agent.tests.test_judge import FakeArxiv, FakeModel

from . import services
from .models import Paper
from .test_api import make_paper
from .test_support import FreshLibrary, agent_turns


class NoHtml:
    def sections(self, arxiv_id, version=None):
        return Sections(arxiv_id, {}, {})


class WithHtml:
    def sections(self, arxiv_id, version=None):
        return Sections(arxiv_id, {'conclusion': 'It works.'}, {'conclusion': 'Conclusion'})


@override_settings(RESEARCH_TOPIC='Brain tumor segmentation in MRI.')
class CruxInTheAppTests(FreshLibrary, TestCase):
    make_crux_real = True

    def paste(self, *answers, fulltext=None):
        with (
            mock.patch.object(services, 'make_model', return_value=FakeModel(*answers)),
            mock.patch.object(services, 'make_fallback', return_value=None),
            mock.patch.object(services, 'make_arxiv_client', return_value=FakeArxiv()),
            mock.patch.object(services, 'make_fulltext', return_value=fulltext or WithHtml()),
        ):
            return self.client.post(
                reverse('papers:paper-list'),
                {'paper': '2410.01234'},
                content_type='application/json',
            )

    def test_a_judged_paper_comes_back_with_its_crux(self):
        body = self.paste(*agent_turns(), crux_answer(GOOD_CRUX)).json()

        self.assertEqual(
            body['crux']['research_gap']['text'], 'Earlier work ignores tumour regions.'
        )
        self.assertEqual(body['crux_basis'], 'full_text')
        self.assertEqual(body['crux_error'], '')
        self.assertEqual(Paper.objects.get().crux['future_work']['source'], 'not_stated')

    def test_without_html_the_basis_says_abstract_only(self):
        body = self.paste(*agent_turns(), crux_answer(GOOD_CRUX), fulltext=NoHtml()).json()

        self.assertEqual(body['crux_basis'], 'abstract_only')

    def test_a_failed_summary_keeps_the_verdict(self):
        with self.assertLogs('papers.services', 'WARNING'):
            response = self.paste(*agent_turns(), crux_answer(None), crux_answer(None))

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body['verdict']['decision'], 'keep')
        self.assertIsNone(body['crux'])
        self.assertIn('No valid summary', body['crux_error'])

    def test_an_unexpected_error_keeps_the_verdict(self):
        broken = mock.Mock()
        broken.sections.side_effect = RuntimeError('parser crashed')

        with self.assertLogs('papers.services', 'ERROR'):
            response = self.paste(*agent_turns(), fulltext=broken)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['crux_error'], 'The summary step failed.')

    def test_make_it_later_for_a_saved_paper(self):
        paper = make_paper('2410.01234')
        with (
            mock.patch.object(
                services, 'make_model', return_value=FakeModel(crux_answer(GOOD_CRUX))
            ),
            mock.patch.object(services, 'make_fulltext', return_value=NoHtml()),
        ):
            response = self.client.post(reverse('papers:paper-crux', args=[paper.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['crux']['problem']['source'], 'abstract')

    def test_make_it_for_a_missing_paper(self):
        response = self.client.post(reverse('papers:paper-crux', args=[999]))

        self.assertEqual(response.status_code, 404)

    def test_command_fills_papers_without_one(self):
        make_paper('2410.00001')
        make_paper('2410.00002')
        out = io.StringIO()
        model = FakeModel(crux_answer(GOOD_CRUX), crux_answer(GOOD_CRUX))
        with (
            mock.patch.object(services, 'make_model', return_value=model),
            mock.patch.object(services, 'make_fulltext', return_value=NoHtml()),
        ):
            call_command('crux', '--missing', stdout=out)

        self.assertIn('0 paper(s) still without one.', out.getvalue())
        self.assertEqual(Paper.objects.filter(crux__isnull=False).count(), 2)
