"""Tests for the ChromaDB library, with an in-memory client and the hash embedding: exact,
repeatable similarities and no model download. The real embedding model is checked live
(see prompts.md, W2-2)."""

from unittest import TestCase

from agent import library as library_module
from agent.hash_embeddings import DIMENSIONS, embed
from agent.library import DUPLICATE_THRESHOLD, Match, document_text, run_tool
from papers.library import memory_library

GLIOMA = (
    '2611.00001',
    'Glioma segmentation in multi-sequence MRI',
    'We segment gliomas in brain MRI with a small U-Net and report Dice scores on BraTS.',
)
LANES = (
    '2611.00002',
    'Lane detection at night',
    'We detect road lanes in street scenes recorded by a car camera at night.',
)
STROKE = (
    '2611.00003',
    'Stroke lesion segmentation in diffusion MRI',
    'We segment stroke lesions in brain MRI with a U-Net and report Dice scores.',
)


def filled(*papers, decisions=None):
    library = memory_library()
    for index, (arxiv_id, title, abstract) in enumerate(papers):
        decision = (decisions or {}).get(arxiv_id, 'keep' if index % 2 == 0 else 'skip')
        library.add(arxiv_id=arxiv_id, title=title, abstract=abstract, decision=decision)
    return library


class HashEmbeddingTests(TestCase):
    def test_vectors_are_unit_length_and_repeatable(self):
        vector = embed('Glioma segmentation in MRI')

        self.assertEqual(len(vector), DIMENSIONS)
        self.assertAlmostEqual(sum(v * v for v in vector), 1.0)
        self.assertEqual(vector, embed('glioma SEGMENTATION in mri!'))

    def test_empty_text_still_gives_a_vector(self):
        self.assertAlmostEqual(sum(v * v for v in embed('')), 1.0)


class LibraryTests(TestCase):
    def test_a_new_library_is_empty(self):
        library = memory_library()

        self.assertEqual(library.count(), 0)
        self.assertEqual(library.search('anything'), [])

    def test_search_puts_the_most_similar_first(self):
        library = filled(GLIOMA, LANES, STROKE)

        matches = library.search(document_text(*GLIOMA[1:]))

        self.assertEqual([m.arxiv_id for m in matches], ['2611.00001', '2611.00003', '2611.00002'])
        self.assertAlmostEqual(matches[0].similarity, 1.0, places=5)
        self.assertGreater(matches[1].similarity, matches[2].similarity)
        self.assertEqual((matches[0].title, matches[0].decision), (GLIOMA[1], 'keep'))

    def test_search_limits_and_excludes(self):
        library = filled(GLIOMA, LANES, STROKE)

        matches = library.search(GLIOMA[2], n_results=2, exclude='2611.00001')

        self.assertEqual([m.arxiv_id for m in matches], ['2611.00003', '2611.00002'])

    def test_blank_search_finds_nothing(self):
        self.assertEqual(filled(GLIOMA).search('   '), [])

    def test_adding_again_replaces_instead_of_duplicating(self):
        library = filled(GLIOMA)

        library.add(
            arxiv_id='2611.00001', title='New title', abstract='New abstract.', decision='skip'
        )

        self.assertEqual(library.count(), 1)
        self.assertEqual(library.search('New title')[0].decision, 'skip')

    def test_remove_and_ids(self):
        library = filled(GLIOMA, LANES)

        library.remove('2611.00002')

        self.assertEqual(library.ids(), {'2611.00001'})


class DuplicateTests(TestCase):
    def test_the_same_arxiv_id_is_always_a_duplicate(self):
        library = filled(GLIOMA)

        match = library.find_duplicate(arxiv_id='2611.00001', title='Other', abstract='Other text.')

        self.assertEqual((match.arxiv_id, match.similarity), ('2611.00001', 1.0))

    def test_a_near_copy_under_another_id_is_a_duplicate(self):
        library = filled(GLIOMA, LANES)
        # The same abstract with one word changed: a re-posted or lightly edited paper.
        abstract = GLIOMA[2].replace('small', 'compact')

        match = library.find_duplicate(arxiv_id='2611.09999', title=GLIOMA[1], abstract=abstract)

        self.assertEqual(match.arxiv_id, '2611.00001')
        self.assertGreaterEqual(match.similarity, DUPLICATE_THRESHOLD)

    def test_a_related_paper_is_not_a_duplicate(self):
        library = filled(GLIOMA)

        match = library.find_duplicate(arxiv_id='2611.00003', title=STROKE[1], abstract=STROKE[2])

        self.assertIsNone(match)
        similarity = library.search(document_text(*STROKE[1:]))[0].similarity
        self.assertLess(similarity, DUPLICATE_THRESHOLD)

    def test_an_empty_library_has_no_duplicates(self):
        self.assertIsNone(
            memory_library().find_duplicate(arxiv_id='x', title=GLIOMA[1], abstract=GLIOMA[2])
        )

    def test_threshold_is_inclusive(self):
        self.assertTrue(Match('a', 't', 'keep', DUPLICATE_THRESHOLD).is_duplicate)
        self.assertFalse(Match('a', 't', 'keep', DUPLICATE_THRESHOLD - 0.001).is_duplicate)


class SearchLibraryToolTests(TestCase):
    def test_returns_matches_and_no_duplicate(self):
        result = run_tool(filled(GLIOMA, LANES), {'text': document_text(*STROKE[1:])})

        self.assertTrue(result['ok'])
        self.assertIsNone(result['duplicate'])
        self.assertEqual(result['matches'][0]['arxiv_id'], '2611.00001')
        self.assertEqual(
            set(result['matches'][0]),
            {'arxiv_id', 'title', 'decision', 'similarity', 'duplicate', 'reason'},
        )

    def test_reports_a_near_copy(self):
        result = run_tool(filled(GLIOMA), {'text': document_text(*GLIOMA[1:])})

        self.assertEqual(result['duplicate']['arxiv_id'], '2611.00001')
        self.assertTrue(result['duplicate']['duplicate'])

    def test_reports_the_same_id_even_with_different_text(self):
        result = run_tool(filled(GLIOMA, LANES), {'text': 'road lanes', 'arxiv_id': '2611.00001'})

        duplicate = result['duplicate']
        self.assertEqual(duplicate['arxiv_id'], '2611.00001')
        self.assertEqual(duplicate['title'], GLIOMA[1])

    def test_a_same_id_duplicate_reports_1_0_even_from_a_short_search_text(self):
        # Seen live: the model searched with a shortened text, the paper's own entry scored
        # 0.761, and the result said "duplicate": false inside the duplicate.
        result = run_tool(filled(GLIOMA, LANES), {'text': 'Glioma', 'arxiv_id': '2611.00001'})

        duplicate = result['duplicate']
        self.assertEqual((duplicate['similarity'], duplicate['duplicate']), (1.0, True))
        self.assertEqual(duplicate['why'], 'same_arxiv_id')

    def test_a_near_copy_says_why(self):
        result = run_tool(
            filled(GLIOMA), {'text': document_text(*GLIOMA[1:]), 'arxiv_id': '2611.09999'}
        )

        self.assertEqual(result['duplicate']['why'], 'near_copy')

    def test_get_one_saved_paper(self):
        library = filled(GLIOMA)

        self.assertEqual(library.get('2611.00001').title, GLIOMA[1])
        self.assertIsNone(library.get('2611.09999'))

    def test_needs_text(self):
        for arguments in (None, {}, {'text': '  '}, {'text': 3}):
            with self.subTest(arguments=arguments):
                self.assertFalse(run_tool(filled(GLIOMA), arguments)['ok'])

    def test_a_storage_failure_is_returned_not_raised(self):
        class Broken:
            def search(self, text):
                raise RuntimeError('collection is locked')

        result = run_tool(Broken(), {'text': 'glioma'})

        self.assertFalse(result['ok'])
        self.assertIn('collection is locked', result['error'])

    def test_tool_definition(self):
        self.assertEqual(library_module.TOOL['name'], 'search_library')
        self.assertEqual(library_module.TOOL['parameters']['required'], ['text'])
        self.assertIn(str(DUPLICATE_THRESHOLD), library_module.TOOL['description'])
