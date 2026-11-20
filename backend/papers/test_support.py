from unittest import mock

from . import services
from .library import memory_library


class FreshLibrary:
    """Gives each test its own empty in-memory library (hash embedding), so tests cannot
    see each other's papers. Use before TestCase: class MyTests(FreshLibrary, TestCase)."""

    def setUp(self):
        super().setUp()
        self.library = memory_library()
        patcher = mock.patch.object(services, 'make_library', return_value=self.library)
        patcher.start()
        self.addCleanup(patcher.stop)
