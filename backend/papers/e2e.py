"""Stand-ins for arXiv and the model, used only by the Playwright tests.

They are switched on by PAPERSCOUT_E2E=true, which settings.py refuses unless DJANGO_DEBUG is
also true, so a real deployment can never judge with them. They give the same answer every
time and spend no Groq tokens.
"""

import json
import re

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
# Two more for the "which should I read first?" test: one on topic, one not.
E2E_PAPERS['2611.00004'] = Paper(
    **{
        **E2E_PAPERS['2611.00001'].to_dict(),
        'arxiv_id': '2611.00004',
        'title': 'Meningioma Detection in Contrast-Enhanced Brain MRI',
        'abstract': 'We detect meningiomas, a brain tumor, in contrast-enhanced MRI scans.',
        'abs_url': 'https://arxiv.org/abs/2611.00004v1',
        'pdf_url': 'https://arxiv.org/pdf/2611.00004v1',
    }
)
E2E_PAPERS['2611.00005'] = Paper(
    **{
        **E2E_PAPERS['2611.00002'].to_dict(),
        'arxiv_id': '2611.00005',
        'title': 'Crop Field Segmentation in Satellite Images',
        'abstract': 'We segment crop fields in satellite images of farmland.',
        'abs_url': 'https://arxiv.org/abs/2611.00005v1',
        'pdf_url': 'https://arxiv.org/pdf/2611.00005v1',
    }
)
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


class E2EFullText:
    """No HTML version for the stand-in papers: the summary uses the abstract."""

    def sections(self, arxiv_id, version=None):
        from agent.fulltext import Sections

        return Sections(arxiv_id, {}, {})


class E2EModel:
    """Plays the agent's turns, the same way every time: fetch, topic, library search, then
    keep for papers about brain tumours and skip for the rest. A near-copy is stopped by the
    loop itself after the library search."""

    def chat(self, messages, **options):
        if options.get('tool_choice') == 'give_crux':
            return self.crux(messages[0]['content'])
        if options.get('tool_choice') == 'make_plan':
            return self.plan(messages[0]['content'])
        if options.get('tool_choice') == 'give_ranking':
            return self.ranking(messages[0]['content'])
        called = [
            call['function']['name']
            for message in messages
            if message['role'] == 'assistant'
            for call in message.get('tool_calls') or []
        ]
        if 'fetch_arxiv' not in called:
            pasted = messages[0]['content'].removeprefix('Judge this paper: ')
            return self.answer('fetch_arxiv', {'paper': pasted})
        if 'get_topic' not in called:
            return self.answer('get_topic', {})
        if 'search_library' not in called:
            return self.answer('search_library', {})
        fetched = next(m['content'] for m in messages if m['role'] == 'tool')
        text = fetched.lower()
        if 'brain tumor' in text or 'glioma' in text:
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
        return self.answer('give_verdict', arguments)

    def plan(self, text):
        lowered = text.lower()
        found = int(re.search(r'Papers found in it: (\d+)', text).group(1))
        if found == 0 and ('new' in lowered or 'week' in lowered):
            intent = 'digest'
        elif found > 1:
            intent = 'rank'
        elif found == 1:
            intent = 'judge'
        else:
            intent = 'unsupported'
        return self.answer('make_plan', {'intent': intent, 'understood': f'E2E plan: {intent}.'})

    def ranking(self, text):
        # Highest score first, as the papers' verdict lines give it.
        papers = re.findall(r'arxiv_id: (\S+)\n  title: (.+)\n  verdict: \w+ ([\d.]+)', text)
        ordered = sorted(papers, key=lambda p: -float(p[2]))
        order = [{'arxiv_id': i, 'why': f'Score {float(s):.2f}: {t[:40]}.'} for i, t, s in ordered]
        return self.answer('give_ranking', {'order': order, 'summary': 'E2E ranking by score.'})

    def crux(self, text):
        glioma = 'glioma' in text.lower()
        point = {'source': 'abstract'}
        arguments = {
            'problem': {
                **point,
                'text': 'Segmenting gliomas in multi-sequence MRI.'
                if glioma
                else 'Detecting road lanes at night.',
            },
            'research_gap': {'text': '', 'source': 'not_stated'},
            'approach': {**point, 'text': 'A small U-Net.' if glioma else 'A car camera model.'},
            'results': {**point, 'text': 'Dice 0.90.' if glioma else 'Lanes found at night.'},
            'limitations': {'text': '', 'source': 'not_stated'},
            'future_work': {'text': '', 'source': 'not_stated'},
        }
        return self.answer('give_crux', arguments)

    @staticmethod
    def answer(name, arguments):
        call = ToolCall(f'e2e_{name}', name, arguments, json.dumps(arguments))
        return ChatResult(
            text='',
            tool_calls=[call],
            usage=Usage(700, 80),
            provider='e2e',
            model='fake-model',
            latency_ms=5,
        )
