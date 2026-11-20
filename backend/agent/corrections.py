"""The corrections memory: every time the user said a verdict was wrong, stored by the
paper's meaning, so the judge can see how the user decided on similar papers.

Each entry is embedded from the corrected paper's title and abstract, and carries what the
model said, what the user said instead, and the user's note. find_similar_corrections
searches it with a new paper's text. The model is never retrained: corrections help
because similar ones are shown to it as examples (the proposal's design).

Like the rest of `agent`, this does not import Django or choose an embedding model; the app
and the tests pass those in (see agent/library.py).
"""

from dataclasses import dataclass

from .library import document_text

COLLECTION = 'corrections'
DEFAULT_RESULTS = 3
# A hint, not a rule. Measured with the real model on the 137 eval candidates: papers in
# unrelated fields stay below about 0.56, but medical-imaging papers of different kinds
# also reach 0.6 to 0.7 with each other, so no single value separates "similar work" from
# "same broad field". The model reads each correction's title and note to decide. See the
# W2-3 entry in prompts.md.
APPLIES_FROM = 0.6


@dataclass(frozen=True)
class CorrectionMatch:
    correction_id: str
    arxiv_id: str
    title: str
    model_said: str
    user_said: str
    note: str
    similarity: float

    def to_dict(self):
        return {
            'arxiv_id': self.arxiv_id,
            'title': self.title,
            'model_said': self.model_said,
            'user_said': self.user_said,
            'note': self.note,
            'similarity': round(self.similarity, 3),
            'likely_applies': self.similarity >= APPLIES_FROM,
        }


class CorrectionMemory:
    def __init__(self, client, embedding_function, name=COLLECTION):
        self.collection = client.get_or_create_collection(
            name=name,
            embedding_function=embedding_function,
            metadata={'hnsw:space': 'cosine'},
        )

    def count(self):
        return self.collection.count()

    def ids(self):
        return set(self.collection.get(include=[])['ids'])

    def add(self, *, correction_id, arxiv_id, title, abstract, model_said, user_said, note=''):
        self.collection.upsert(
            ids=[str(correction_id)],
            documents=[document_text(title, abstract)],
            metadatas=[
                {
                    'arxiv_id': arxiv_id,
                    'title': title,
                    'model_said': model_said,
                    'user_said': user_said,
                    'note': note or '',
                }
            ],
        )

    def remove(self, correction_id):
        self.collection.delete(ids=[str(correction_id)])

    def search(self, text, n_results=DEFAULT_RESULTS, exclude_arxiv_id=None):
        """The corrections on papers most similar to `text`, most similar first. Corrections
        on the paper being judged itself (`exclude_arxiv_id`) are left out."""
        size = self.count()
        if size == 0 or not text.strip():
            return []
        found = self.collection.query(
            query_texts=[text],
            n_results=min(size, n_results + (5 if exclude_arxiv_id else 0)),
            include=['metadatas', 'distances'],
        )
        matches = []
        for correction_id, meta, distance in zip(
            found['ids'][0], found['metadatas'][0], found['distances'][0], strict=True
        ):
            if exclude_arxiv_id and meta.get('arxiv_id') == exclude_arxiv_id:
                continue
            matches.append(
                CorrectionMatch(
                    correction_id=correction_id,
                    arxiv_id=meta.get('arxiv_id', ''),
                    title=meta.get('title', ''),
                    model_said=meta.get('model_said', ''),
                    user_said=meta.get('user_said', ''),
                    note=meta.get('note', ''),
                    similarity=max(0.0, min(1.0, 1.0 - distance)),
                )
            )
        return matches[:n_results]


TOOL = {
    'name': 'find_similar_corrections',
    'description': (
        "Find the user's past corrections on papers similar to this one: what the model "
        'said, what the user said instead, and why. Use it for an unclear paper, before the '
        'final verdict. Pass the paper\'s title and abstract. Returns {"ok": true, '
        '"corrections": [{"title", "model_said", "user_said", "note", "similarity", '
        f'"likely_applies"}}]}}. Similarity below {APPLIES_FROM} usually means different '
        'work, but a high similarity alone does not mean the correction applies: read its '
        'title and note, and follow how the user decided only when the work is truly '
        'similar. An empty list means there are no corrections yet.'
    ),
    'parameters': {
        'type': 'object',
        'properties': {
            'text': {
                'type': 'string',
                'description': "The paper's title and abstract.",
            },
            'arxiv_id': {
                'type': 'string',
                'description': "The paper's arXiv id, so its own corrections are left out.",
            },
        },
        'required': ['text'],
        'additionalProperties': False,
    },
}


def run_tool(memory, arguments):
    """Never raises: errors go back to the model as data."""
    arguments = arguments or {}
    text = arguments.get('text')
    if not isinstance(text, str) or not text.strip():
        return {'ok': False, 'error': 'The "text" argument must be the title and abstract.'}
    try:
        matches = memory.search(text, exclude_arxiv_id=arguments.get('arxiv_id') or None)
    except Exception as error:  # noqa: BLE001 - a storage failure goes back as data
        return {'ok': False, 'error': f'The corrections could not be searched: {error}'}
    return {'ok': True, 'corrections': [match.to_dict() for match in matches]}
