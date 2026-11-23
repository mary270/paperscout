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
        # The paper-at-a-glance step makes one more model call after the verdict. Tests that
        # script only the verdict skip it; the crux tests set make_crux_real = True.
        if not getattr(self, 'make_crux_real', False):
            patcher = mock.patch.object(services, 'add_crux', side_effect=lambda paper: paper)
            patcher.start()
            self.addCleanup(patcher.stop)


def agent_turns(verdict_arguments=None):
    """A scripted agent run for API tests: read the paper, the topic and the library, then
    give this verdict (by default the judge tests' GOOD keep)."""
    from agent.tests.test_judge import GOOD
    from agent.tests.test_loop import reading, turn, verdict

    return reading(turn(verdict(verdict_arguments or GOOD)))
