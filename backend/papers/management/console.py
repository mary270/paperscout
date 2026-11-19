import sys


def tolerate_unprintable_characters():
    """Print "?" for characters the console cannot show, instead of crashing.

    The Windows console often uses cp1252, which has no non-breaking hyphen (U+2011) or many
    other characters that models and arXiv abstracts use.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='replace')
