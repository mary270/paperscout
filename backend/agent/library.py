"""The library: every saved paper's title and abstract in ChromaDB, searched by meaning.

`search_library` uses it to find a paper that is already saved, or a near-copy of one (the
same work under another id, or a slightly edited version). A near-copy stops the judge
before it spends a model call, and the trace shows why.

The embedding model turns text into a vector that captures its meaning, and similarity is
the cosine similarity of two vectors: 1.0 for the same text, around 0.5 to 0.8 for papers
on the same subject, lower for unrelated ones. The duplicate threshold was checked on real
papers (see the W2-2 entry in prompts.md).

Like the rest of `agent`, this does not import Django. The app passes a persistent client
and the real embedding model; tests pass an in-memory client and fake embeddings.
"""

from dataclasses import dataclass

COLLECTION = 'papers'
# Similarity at or above this means "the same paper": a near-copy, not just a related one.
DUPLICATE_THRESHOLD = 0.92
DEFAULT_RESULTS = 5


def document_text(title, abstract):
    """What is embedded for a paper: its title, then its abstract."""
    return f'{title.strip()}\n\n{abstract.strip()}'


@dataclass(frozen=True)
class Match:
    arxiv_id: str
    title: str
    decision: str  # the latest verdict when it was added: keep or skip
    similarity: float
    reason: str = ''  # the reason for that verdict (the model's, or the user's note)

    @property
    def is_duplicate(self):
        return self.similarity >= DUPLICATE_THRESHOLD

    def to_dict(self):
        return {
            'arxiv_id': self.arxiv_id,
            'title': self.title,
            'decision': self.decision,
            'similarity': round(self.similarity, 3),
            'duplicate': self.is_duplicate,
            'reason': self.reason,
        }


class Library:
    def __init__(self, client, embedding_function, name=COLLECTION):
        self.collection = client.get_or_create_collection(
            name=name,
            embedding_function=embedding_function,
            # Cosine distance, so similarity = 1 - distance, from 0 (unrelated) to 1.
            metadata={'hnsw:space': 'cosine'},
        )

    def count(self):
        return self.collection.count()

    def count_with(self, *, decision):
        """How many saved papers have this latest verdict."""
        return len(self.collection.get(where={'decision': decision}, include=[])['ids'])

    def add(self, *, arxiv_id, title, abstract, decision, reason=''):
        """Add or replace one paper. The arXiv id (without version) is the key."""
        self.collection.upsert(
            ids=[arxiv_id],
            documents=[document_text(title, abstract)],
            metadatas=[{'title': title, 'decision': decision, 'reason': reason or ''}],
        )

    def remove(self, arxiv_id):
        self.collection.delete(ids=[arxiv_id])

    def get(self, arxiv_id):
        """The saved paper with this arXiv id, as a Match with similarity 1.0, or None."""
        saved = self.collection.get(ids=[arxiv_id], include=['metadatas'])
        if not saved['ids']:
            return None
        metadata = saved['metadatas'][0]
        return Match(
            arxiv_id,
            metadata.get('title', ''),
            metadata.get('decision', ''),
            1.0,
            metadata.get('reason', ''),
        )

    def ids(self):
        return set(self.collection.get(include=[])['ids'])

    def search(self, text, n_results=DEFAULT_RESULTS, exclude=None, decision=None):
        """The saved papers most similar to `text`, most similar first. `decision` keeps only
        papers whose latest verdict is keep (or skip)."""
        where = {'decision': decision} if decision else None
        size = self.count_with(decision=decision) if decision else self.count()
        if size == 0 or not text.strip():
            return []
        wanted = min(size, n_results + (1 if exclude else 0))
        found = self.collection.query(
            query_texts=[text], n_results=wanted, where=where, include=['metadatas', 'distances']
        )
        matches = []
        for arxiv_id, metadata, distance in zip(
            found['ids'][0], found['metadatas'][0], found['distances'][0], strict=True
        ):
            if arxiv_id == exclude:
                continue
            matches.append(
                Match(
                    arxiv_id=arxiv_id,
                    title=metadata.get('title', ''),
                    decision=metadata.get('decision', ''),
                    similarity=max(0.0, min(1.0, 1.0 - distance)),
                    reason=metadata.get('reason', ''),
                )
            )
        return matches[:n_results]

    def find_duplicate(self, *, arxiv_id, title, abstract):
        """The saved paper this one duplicates, or None.

        The same arXiv id is always a duplicate. Otherwise the most similar saved paper is a
        duplicate when its similarity reaches DUPLICATE_THRESHOLD.
        """
        same = self.get(arxiv_id)
        if same is not None:
            return same
        best = self.search(document_text(title, abstract), n_results=1)
        if best and best[0].is_duplicate:
            return best[0]
        return None


TOOL = {
    'name': 'search_library',
    'description': (
        "Search the researcher's saved papers by meaning. Call it after fetch_arxiv, with "
        "the new paper's title and abstract, to check whether the paper (or a near-copy of "
        'it) is already saved. Returns {"ok": true, "duplicate": {...} or null, "matches": '
        '[{"arxiv_id", "title", "decision", "similarity", "duplicate"}]}. Similarity is 0 '
        f'to 1; {DUPLICATE_THRESHOLD} or more means the same paper. If "duplicate" is not '
        'null, stop: do not judge the paper again.'
    ),
    'parameters': {
        'type': 'object',
        'properties': {
            'text': {
                'type': 'string',
                'description': "The paper's title and abstract, or any text to search with.",
            },
            'arxiv_id': {
                'type': 'string',
                'description': "The paper's arXiv id, if known, to match it exactly.",
            },
        },
        'required': ['text'],
        'additionalProperties': False,
    },
}


def run_tool(library, arguments):
    """Never raises: errors go back to the model as data."""
    arguments = arguments or {}
    text = arguments.get('text')
    if not isinstance(text, str) or not text.strip():
        return {'ok': False, 'error': 'The "text" argument must be the title and abstract.'}
    arxiv_id = arguments.get('arxiv_id') or None
    try:
        matches = library.search(text)
        # The same arXiv id is the paper itself, whatever text was searched with: report
        # it as similarity 1.0, not the score of the (perhaps shortened) search text.
        same = library.get(arxiv_id) if arxiv_id else None
        if same is not None:
            duplicate = {**same.to_dict(), 'why': 'same_arxiv_id'}
        elif matches and matches[0].is_duplicate:
            duplicate = {**matches[0].to_dict(), 'why': 'near_copy'}
        else:
            duplicate = None
    except Exception as error:  # noqa: BLE001 - a storage failure goes back as data
        return {'ok': False, 'error': f'The library could not be searched: {error}'}
    return {
        'ok': True,
        'duplicate': duplicate,
        'matches': [match.to_dict() for match in matches],
    }
