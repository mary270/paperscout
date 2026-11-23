"""Live check of the supervisor: python manage.py ask "which of these first? 2611.17712 ..."

Runs the same supervisor as the page: judges (and saves) the papers in the request, then
ranks them or writes the digest. Prints the plan, each worker's result and the ranking.
"""

from django.core.management.base import BaseCommand, CommandError

from agent.supervisor import RouterError
from papers.ask import ask
from papers.management.console import tolerate_unprintable_characters


class Command(BaseCommand):
    help = 'Ask PaperScout something in plain words, as on the page.'

    def add_arguments(self, parser):
        parser.add_argument('request', help='The request, in quotes.')

    def handle(self, *args, **options):
        tolerate_unprintable_characters()
        try:
            body = ask(options['request'])
        except RouterError as error:
            raise CommandError(str(error)) from error
        plan = body['plan']
        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f'Plan: {plan["intent"]} (decided by {plan["decided_by"]}), '
                f'workers: {", ".join(plan["workers"]) or "none"}'
            )
        )
        if plan['understood']:
            self.stdout.write(f'  understood: {plan["understood"]}')
        for event in body['events'][1:]:
            self.stdout.write(f'  {event}')
        ranking = body['ranking']
        if ranking:
            self.stdout.write(
                self.style.MIGRATE_HEADING(
                    'Reading order' + ('' if ranking['by_model'] else ' (by score)')
                )
            )
            for item in ranking['order']:
                paper = item['paper'] or {}
                verdict = paper.get('verdict') or {}
                mark = 'READ FIRST' if item['read_first'] else '          '
                self.stdout.write(
                    f'  {item["rank"]:>2}. {mark} {verdict.get("decision", "?")} '
                    f'{verdict.get("score", 0):.2f}  {paper.get("title", "?")[:70]}'
                )
                self.stdout.write(f'      why: {item["why"]}')
            self.stdout.write(f'  Summary: {ranking["summary"]}')
        self.stdout.write(
            f'  Supervisor and digest tokens: {body["input_tokens"]} in + '
            f'{body["output_tokens"]} out (judging tokens are on each paper)'
        )
