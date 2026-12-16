"""judge_paper: the live check, run here with the scripted model so its output is tested."""

import io
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from agent import arxiv
from agent.tests.test_judge import PAPER, FakeArxiv, FakeModel
from agent.tests.test_loop import reading, turn, verdict
from papers.management.commands import judge_paper as command

from . import services
from .test_support import FreshLibrary

UNCLEAR = {'decision': 'keep', 'score': 0.55, 'reason': 'Brain MRI, not clearly tumours.'}


@override_settings(RESEARCH_TOPIC='Brain tumor segmentation in MRI.', AGENT_LOG=None)
class JudgePaperCommandTests(FreshLibrary, TestCase):
    def run_command(self, *answers, papers=('2410.01234',), arxiv_client=None):
        out = io.StringIO()
        with (
            mock.patch.object(command.Command, 'model', return_value=FakeModel(*answers)),
            mock.patch.object(services, 'make_fallback', return_value=None),
            mock.patch.object(
                services, 'make_arxiv_client', return_value=arxiv_client or FakeArxiv()
            ),
        ):
            call_command('judge_paper', *papers, stdout=out)
        return out.getvalue()

    def test_prints_the_path_every_step_and_the_verdict(self):
        out = self.run_command(
            *reading(
                turn(verdict(UNCLEAR)),
                turn(('find_similar_corrections', {}), ('compare_with_saved', {})),
                turn(verdict(UNCLEAR)),
            )
        )

        self.assertIn('path: unclear', out)
        self.assertIn('BLOCKED: Blocked: a score of 0.55 is unclear', out)
        self.assertIn('find_similar_corrections  -> 0 correction(s)', out)
        self.assertIn('compare_with_saved  -> 0 kept', out)
        self.assertIn('KEEP  0.55', out)
        self.assertIn('6 model calls (fake fake-model)', out)

    def test_prints_a_duplicate(self):
        self.library.add(
            arxiv_id='2409.00001', title=PAPER.title, abstract=PAPER.abstract, decision='keep'
        )

        out = self.run_command(*reading(turn(verdict(UNCLEAR))))

        self.assertIn('path: duplicate', out)
        self.assertIn('DUPLICATE of 2409.00001', out)

    def test_reports_a_failure_and_fails_when_nothing_was_judged(self):
        missing = FakeArxiv(
            arxiv.ArxivError(arxiv.NOT_FOUND, 'arXiv has no paper with id 2410.01234.')
        )

        with self.assertRaisesRegex(CommandError, 'No paper was judged'):
            self.run_command(*reading(turn(verdict(UNCLEAR))), arxiv_client=missing)

    def test_describes_an_invalid_verdict_and_an_error(self):
        out = self.run_command(
            turn(('fetch_arxiv', {'paper': 'x'}), ('read_pdf', {})),
            turn(('get_topic', {})),
            turn(('search_library', {})),
            turn(verdict({'decision': 'keep', 'score': 0.2, 'reason': 'Contradicts itself here.'})),
            turn(
                verdict({'decision': 'keep', 'score': 0.9, 'reason': 'Glioma segmentation in MRI.'})
            ),
        )

        self.assertIn('read_pdf  error: There is no tool named read_pdf.', out)
        self.assertIn('INVALID:', out)
        self.assertIn('keep 0.9  (accepted)', out)
