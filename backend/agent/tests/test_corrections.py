"""Tests for the corrections memory and find_similar_corrections, in memory with the hash
embedding (exact, repeatable similarities; the real model is checked live)."""

from unittest import TestCase

from agent import corrections as corrections_module
from agent.corrections import APPLIES_FROM, CorrectionMatch, run_tool
from agent.library import document_text
from papers.library import memory_corrections

STROKE = (
    '2611.00003',
    'Stroke lesion segmentation in diffusion MRI',
    'We segment stroke lesions in brain MRI with a U-Net and report Dice scores.',
)
CLASSIFICATION = (
    '2611.00004',
    'Brain tumour classification from MRI with EfficientNet',
    'We classify brain tumour types in MRI slices with a fine-tuned EfficientNet and Grad-CAM.',
)


def remembered(*entries):
    memory = memory_corrections()
    for number, (arxiv_id, title, abstract, model_said, user_said, note) in enumerate(entries, 1):
        memory.add(
            correction_id=number,
            arxiv_id=arxiv_id,
            title=title,
            abstract=abstract,
            model_said=model_said,
            user_said=user_said,
            note=note,
        )
    return memory


class CorrectionMemoryTests(TestCase):
    def test_finds_the_correction_on_the_most_similar_paper_first(self):
        memory = remembered(
            (*STROKE, 'keep', 'skip', 'Brain MRI, but stroke, not tumours.'),
            (*CLASSIFICATION, 'skip', 'keep', 'Classification, but the Grad-CAM part is useful.'),
        )

        matches = memory.search(
            document_text(
                'Brain tumour type classification in MRI',
                'We classify brain tumour types in MRI with EfficientNet and Grad-CAM maps.',
            )
        )

        self.assertEqual(matches[0].arxiv_id, '2611.00004')
        self.assertEqual((matches[0].model_said, matches[0].user_said), ('skip', 'keep'))
        self.assertEqual(matches[0].note, 'Classification, but the Grad-CAM part is useful.')
        self.assertGreater(matches[0].similarity, matches[1].similarity)

    def test_leaves_out_corrections_on_the_paper_being_judged(self):
        memory = remembered((*STROKE, 'keep', 'skip', ''), (*CLASSIFICATION, 'skip', 'keep', ''))

        matches = memory.search(document_text(*STROKE[1:]), exclude_arxiv_id='2611.00003')

        self.assertEqual([m.arxiv_id for m in matches], ['2611.00004'])

    def test_an_empty_memory_finds_nothing(self):
        self.assertEqual(memory_corrections().search('anything'), [])

    def test_upsert_remove_and_ids(self):
        memory = remembered((*STROKE, 'keep', 'skip', ''))

        memory.add(
            correction_id=1,
            arxiv_id=STROKE[0],
            title=STROKE[1],
            abstract=STROKE[2],
            model_said='keep',
            user_said='skip',
            note='Changed note.',
        )
        self.assertEqual((memory.count(), memory.search(STROKE[1])[0].note), (1, 'Changed note.'))

        memory.remove(1)
        self.assertEqual(memory.ids(), set())

    def test_likely_applies_from_the_threshold(self):
        def match(similarity):
            return CorrectionMatch('1', 'x', 't', 'keep', 'skip', '', similarity).to_dict()

        self.assertTrue(match(APPLIES_FROM)['likely_applies'])
        self.assertFalse(match(APPLIES_FROM - 0.01)['likely_applies'])


class FindSimilarCorrectionsToolTests(TestCase):
    def test_returns_corrections_as_data(self):
        memory = remembered((*CLASSIFICATION, 'skip', 'keep', 'Grad-CAM part is useful.'))

        result = run_tool(memory, {'text': document_text(*CLASSIFICATION[1:])})

        self.assertTrue(result['ok'])
        self.assertEqual(
            set(result['corrections'][0]),
            {
                'arxiv_id',
                'title',
                'model_said',
                'user_said',
                'note',
                'similarity',
                'likely_applies',
            },
        )
        self.assertTrue(result['corrections'][0]['likely_applies'])

    def test_no_corrections_yet_is_an_empty_list(self):
        self.assertEqual(
            run_tool(memory_corrections(), {'text': 'glioma'}), {'ok': True, 'corrections': []}
        )

    def test_leaves_out_the_papers_own_corrections(self):
        memory = remembered((*STROKE, 'keep', 'skip', ''))

        result = run_tool(memory, {'text': STROKE[2], 'arxiv_id': STROKE[0]})

        self.assertEqual(result['corrections'], [])

    def test_needs_text(self):
        for arguments in (None, {}, {'text': ' '}, {'text': 1}):
            with self.subTest(arguments=arguments):
                self.assertFalse(run_tool(memory_corrections(), arguments)['ok'])

    def test_a_storage_failure_is_returned_not_raised(self):
        class Broken:
            def search(self, text, exclude_arxiv_id=None):
                raise RuntimeError('chroma is down')

        result = run_tool(Broken(), {'text': 'glioma'})

        self.assertEqual(result['ok'], False)
        self.assertIn('chroma is down', result['error'])

    def test_tool_definition(self):
        self.assertEqual(corrections_module.TOOL['name'], 'find_similar_corrections')
        self.assertEqual(corrections_module.TOOL['parameters']['required'], ['text'])
        self.assertIn(str(APPLIES_FROM), corrections_module.TOOL['description'])
