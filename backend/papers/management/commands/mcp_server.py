"""python manage.py mcp_server

Starts the PaperScout MCP server (papers/mcp_server.py) over stdio. An MCP client such as
Claude Desktop starts this command itself and talks to it over stdin and stdout; see the
README for the config. Logs go to stderr, so they never mix with the protocol.
"""

import logging
import sys

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Start the PaperScout MCP server over stdio (for Claude Desktop and other clients).'

    def handle(self, *args, **options):
        logging.basicConfig(
            level=logging.INFO, stream=sys.stderr, format='%(levelname)s %(name)s: %(message)s'
        )
        from papers.mcp_server import mcp

        logging.getLogger('paperscout.mcp').info('PaperScout MCP server on stdio')
        mcp.run()
