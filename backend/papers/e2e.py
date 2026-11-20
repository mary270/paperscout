"""Stand-ins for arXiv and the model, used only by the Playwright tests.

They are switched on by PAPERSCOUT_E2E=true, which settings.py refuses unless DJANGO_DEBUG is
also true, so a real deployment can never judge with them. They give the same answer every
time and spend no Groq tokens.
"""

import json

from agent.arxiv import NOT_FOUND, ArxivError, Paper
from agent.arxiv_ids import parse_arxiv_id
from llm import ChatResult, ToolCall, Usage

E2E_PAPERS = {
    '2611.00001': Paper(
        arxiv_id='2611.00001',
        version=1,
        title='Glioma Segmentation in Multi-Sequence MRI with a Small U-Net',
        authors=['Ada Example', 'Ben Sample'],
        abstract=(
            'We segment brain tumors (gliomas) in multi-sequence MRI with a small U-Net and '
            'reach a Dice score of 0.90 on a public brain tumor dataset.'
        ),
        primary_category='eess.IV',
        categories=['eess.IV', 'cs.CV'],
        published='2026-11-02T12:00:00Z',
        updated='2026-11-02T12:00:00Z',
        abs_url='https://arxiv.org/abs/2611.00001v1',
        pdf_url='https://arxiv.org/pdf/2611.00001v1',
    ),
    '2611.00002': Paper(
        arxiv_id='2611.00002',
        version=1,
        title='Lane Detection for Self-Driving Cars at Night',
        authors=['Cy Third'],
        abstract='We detect road lanes in night-time street scenes from a car camera.',
        primary_category='cs.CV',
        categories=['cs.CV'],
        published='2026-11-03T12:00:00Z',
        updated='2026-11-03T12:00:00Z',
        abs_url='https://arxiv.org/abs/2611.00002v1',
        pdf_url='https://arxiv.org/pdf/2611.00002v1',
    ),
}
# A re-posted copy of the glioma paper under another id: the library should stop it.
E2E_PAPERS['2611.00003'] = Paper(
    **{
        **E2E_PAPERS['2611.00001'].to_dict(),
        'arxiv_id': '2611.00003',
        'abs_url': 'https://arxiv.org/abs/2611.00003v1',
        'pdf_url': 'https://arxiv.org/pdf/2611.00003v1',
    }
)


class E2EArxivClient:
    """Knows only E2E_PAPERS; any other id is "not found"."""

    last_from_cache = False

    def fetch(self, text):
        arxiv_id = parse_arxiv_id(text)
        paper = E2E_PAPERS.get(arxiv_id.base)
        if paper is None:
            raise ArxivError(NOT_FOUND, f'arXiv has no paper with id {arxiv_id}.')
        return paper


class E2EModel:
    """Keeps papers that mention brain tumors, skips the rest, always through give_verdict."""

    def chat(self, messages, **options):
        paper_text = messages[0]['content'].lower()
        if 'brain tumor' in paper_text or 'glioma' in paper_text:
            arguments = {
                'decision': 'keep',
                'score': 0.91,
                'reason': 'Brain tumor (glioma) segmentation in MRI is the research topic.',
            }
        else:
            arguments = {
                'decision': 'skip',
                'score': 0.04,
                'reason': 'Road scenes from a car camera, with no medical images.',
            }
        call = ToolCall('e2e_call', 'give_verdict', arguments, json.dumps(arguments))
        return ChatResult(
            text='',
            tool_calls=[call],
            usage=Usage(700, 80),
            provider='e2e',
            model='fake-model',
            latency_ms=5,
        )
