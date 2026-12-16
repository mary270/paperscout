"""Opening the ChromaDB library for the app.

The app uses ChromaDB's default embedding model (all-MiniLM-L6-v2, run with ONNX on the
CPU), downloaded once, about 80 MB, into the user's .cache/chroma folder. The Playwright
run uses the hash embedding in memory instead, so it needs no download.
"""

from django.conf import settings

from agent.corrections import CorrectionMemory
from agent.library import Library


def client_settings():
    from chromadb.config import Settings

    # ChromaDB sends anonymous usage data by default; PaperScout turns that off.
    return Settings(anonymized_telemetry=False)


def memory_library():
    """An empty in-memory library with the hash embedding. Each call gets its own
    collection, because ChromaDB's in-memory clients share their data within a process."""
    import uuid

    import chromadb

    from agent.hash_embeddings import embedding_function

    client = chromadb.EphemeralClient(settings=client_settings())
    return Library(client, embedding_function(), name=f'papers_{uuid.uuid4().hex[:12]}')


def open_library():
    import chromadb

    if settings.LIBRARY_IN_MEMORY:
        return memory_library()

    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    settings.LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(settings.LIBRARY_DIR), settings=client_settings())
    return Library(client, DefaultEmbeddingFunction())


def memory_corrections():
    """An empty in-memory corrections memory, like memory_library()."""
    import uuid

    import chromadb

    from agent.hash_embeddings import embedding_function

    client = chromadb.EphemeralClient(settings=client_settings())
    return CorrectionMemory(
        client, embedding_function(), name=f'corrections_{uuid.uuid4().hex[:12]}'
    )


def open_corrections():
    """The corrections memory, in the same ChromaDB folder as the library."""
    import chromadb

    if settings.LIBRARY_IN_MEMORY:
        return memory_corrections()

    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    settings.LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(settings.LIBRARY_DIR), settings=client_settings())
    return CorrectionMemory(client, DefaultEmbeddingFunction())
