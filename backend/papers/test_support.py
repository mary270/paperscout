from unittest import mock

from . import services
from .library import memory_corrections, memory_library


class FreshLibrary:
    """Gives each test its own empty in-memory library and corrections memory (hash
    embedding), so tests cannot see each other's papers. Use before TestCase:
    class MyTests(FreshLibrary, TestCase)."""

    def setUp(self):
        super().setUp()
        self.library = memory_library()
        self.corrections = memory_corrections()
        for name, value in (('make_library', self.library), ('make_corrections', self.corrections)):
            patcher = mock.patch.object(services, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
