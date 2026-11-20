"""A tiny, fixed embedding for tests and the Playwright run: no model, no download.

Each word is hashed into one of DIMENSIONS buckets, and the vector is the normalised word
count. Texts that share most of their words get a similarity near 1, and texts with no
words in common get 0. It knows nothing about meaning (so "glioma" and "brain tumour" are
unrelated to it), which is why the app always uses the real embedding model; this is only
for checking our own code with exact, repeatable numbers.
"""

import hashlib
import math
import re

DIMENSIONS = 256
WORD = re.compile(r'[a-z0-9]+')


def embed(text):
    vector = [0.0] * DIMENSIONS
    for word in WORD.findall(text.lower()):
        bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % DIMENSIONS
        vector[bucket] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        vector[0] = 1.0  # an empty text still needs a valid vector
        return vector
    return [value / norm for value in vector]


def embedding_function():
    """The hash embedding in the form ChromaDB expects. Imported only when used, so the
    agent package does not need ChromaDB for anything else."""
    from chromadb.api.types import EmbeddingFunction

    class HashEmbeddingFunction(EmbeddingFunction):
        def __init__(self):
            pass

        def __call__(self, input):
            return [embed(text) for text in input]

        @staticmethod
        def name():
            return 'paperscout-hash'

        def get_config(self):
            return {}

        @staticmethod
        def build_from_config(config):
            return HashEmbeddingFunction()

    return HashEmbeddingFunction()
