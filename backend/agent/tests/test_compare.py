"""Tests for compare_with_saved and the library's decision filter and reasons, in memory
with the hash embedding."""

from unittest import TestCase

from agent import compare as compare_module
from agent.compare import run_tool
from agent.library import document_text
from papers.library import memory_library

KEPT = [
    (
        '2611.00001',
        'Glioma segmentation in MRI',
        'We segment gliomas in brain MRI with a U-Net.',
        'Glioma segmentation in MRI is the topic.',
    ),
    (
        '2611.00002',
        'Meningioma detection in MRI',
        'We detect meningiomas in brain MRI scans.',
        'Brain tumour detection in MRI.',
    ),
    (
        '2611.00003',
        'Grad-CAM for brain tumour labels',
        'We use Grad-CAM to label brain tumours in MRI.',
        'Helps label brain tumour data, which I do.',
    ),
    (
        '2611.00004',
        'Tumour volume in brain MRI',
        'We measure brain tumour volume in MRI.',
        'Brain tumour MRI analysis.',
    ),
]
SKIPPED = [
    (
        '2611.00010',
        'Stroke lesion segmentation in brain MRI',
        'We segment stroke lesions in brain MRI with a U-Net.',
        'Brain MRI, but stroke, not tumours.',
    ),
    (
        '2611.00011',
        'Lane detection at night',
        'We detect road lanes in street scenes.',
        'Street scenes, no medical images.',
    ),
    (
        '2611.00012',
        'Knee cartilage segmentation in MRI',
        'We segment knee cartilage in MRI.',
        'MRI, but the knee.',
    ),
]


def saved_library():
    library = memory_library()
    for arxiv_id, title, abstract, reason in KEPT:
        library.add(
            arxiv_id=arxiv_id, title=title, abstract=abstract, decision='keep', reason=reason
        )
    for arxiv_id, title, abstract, reason in SKIPPED:
        library.add(
            arxiv_id=arxiv_id, title=title, abstract=abstract, decision='skip', reason=reason
        )
    return library


UNCLEAR = document_text(
    'Brain tumour segmentation in MRI with a U-Net',
    'We segment brain tumours and gliomas in MRI with a U-Net.',
)


class DecisionFilterTests(TestCase):
    def test_search_can_keep_only_one_decision(self):
        library = saved_library()

        kept = library.search(UNCLEAR, n_results=10, decision='keep')
        skipped = library.search(UNCLEAR, n_results=10, decision='skip')

        self.assertEqual({m.arxiv_id for m in kept}, {k[0] for k in KEPT})
        self.assertEqual({m.arxiv_id for m in skipped}, {s[0] for s in SKIPPED})

    def test_count_with_a_decision(self):
        library = saved_library()

        self.assertEqual(library.count_with(decision='keep'), 4)
        self.assertEqual(library.count_with(decision='skip'), 3)

    def test_a_decision_with_no_papers_finds_nothing(self):
        library = memory_library()
        library.add(arxiv_id='1', title='Kept', abstract='A kept paper.', decision='keep')

        self.assertEqual(library.search('paper', decision='skip'), [])

    def test_reasons_are_stored_and_returned(self):
        match = saved_library().search(document_text(KEPT[2][1], KEPT[2][2]), n_results=1)[0]

        self.assertEqual(match.reason, 'Helps label brain tumour data, which I do.')

    def test_a_reason_is_optional(self):
        library = memory_library()
        library.add(arxiv_id='1', title='Paper', abstract='Text.', decision='keep')

        self.assertEqual(library.search('Paper')[0].reason, '')


class CompareWithSavedTests(TestCase):
    def test_returns_the_closest_kept_and_skipped_papers_with_reasons(self):
        result = run_tool(saved_library(), {'text': UNCLEAR})

        self.assertTrue(result['ok'])
        self.assertEqual(len(result['kept']), 3)
        self.assertEqual(len(result['skipped']), 2)
        self.assertEqual(result['kept_total'], 4)
        self.assertEqual(result['kept'][0]['arxiv_id'], '2611.00001')
        self.assertEqual(result['kept'][0]['reason'], 'Glioma segmentation in MRI is the topic.')
        self.assertEqual(result['skipped'][0]['arxiv_id'], '2611.00010')
        self.assertEqual(set(result['kept'][0]), {'arxiv_id', 'title', 'similarity', 'reason'})
        similarities = [k['similarity'] for k in result['kept']]
        self.assertEqual(similarities, sorted(similarities, reverse=True))

    def test_the_paper_is_not_compared_with_itself(self):
        result = run_tool(
            saved_library(), {'text': document_text(*KEPT[0][1:3]), 'arxiv_id': '2611.00001'}
        )

        self.assertNotIn('2611.00001', [k['arxiv_id'] for k in result['kept']])

    def test_a_corrected_paper_counts_under_its_new_decision(self):
        library = saved_library()
        # The user corrected the stroke paper to keep; the library records the new decision.
        library.add(
            arxiv_id='2611.00010',
            title=SKIPPED[0][1],
            abstract=SKIPPED[0][2],
            decision='keep',
            reason='Stroke, but the U-Net tricks transfer.',
        )

        result = run_tool(library, {'text': UNCLEAR})

        self.assertEqual(result['kept_total'], 5)
        self.assertNotIn('2611.00010', [s['arxiv_id'] for s in result['skipped']])

    def test_an_empty_library_returns_empty_lists(self):
        self.assertEqual(
            run_tool(memory_library(), {'text': UNCLEAR}),
            {'ok': True, 'kept': [], 'skipped': [], 'kept_total': 0},
        )

    def test_needs_text(self):
        for arguments in (None, {}, {'text': '  '}, {'text': ['x']}):
            with self.subTest(arguments=arguments):
                self.assertFalse(run_tool(memory_library(), arguments)['ok'])

    def test_a_storage_failure_is_returned_not_raised(self):
        class Broken:
            def search(self, *args, **kwargs):
                raise RuntimeError('chroma is down')

        result = run_tool(Broken(), {'text': 'glioma'})

        self.assertFalse(result['ok'])
        self.assertIn('chroma is down', result['error'])

    def test_tool_definition(self):
        self.assertEqual(compare_module.TOOL['name'], 'compare_with_saved')
        self.assertEqual(compare_module.TOOL['parameters']['required'], ['text'])
