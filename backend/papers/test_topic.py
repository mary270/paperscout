"""Tests for the research topic in memory: the model, /api/v1/topic/, the judge using it,
and the get_topic tool."""

from unittest import TestCase as PlainTestCase
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from agent import topic as topic_tool
from agent.tests.test_judge import FakeArxiv, FakeModel

from . import services
from .models import Topic, Verdict
from .test_support import FreshLibrary, agent_turns

STARTING = 'Starting topic: brain tumor segmentation in MRI with deep learning.'
NEW = 'Meningioma detection in contrast-enhanced MRI, with explainable deep learning.'


@override_settings(RESEARCH_TOPIC=STARTING)
class TopicModelTests(TestCase):
    def test_uses_the_starting_topic_until_one_is_saved(self):
        self.assertIsNone(Topic.current())
        self.assertEqual(Topic.current_text(), STARTING)

    def test_the_newest_saved_topic_wins(self):
        Topic.objects.create(text='An older topic about something else entirely.')
        Topic.objects.create(text=NEW)

        self.assertEqual(Topic.current_text(), NEW)


@override_settings(RESEARCH_TOPIC=STARTING)
class TopicApiTests(TestCase):
    url = reverse('papers:topic')

    def put(self, text):
        return self.client.put(self.url, {'text': text}, content_type='application/json')

    def test_get_before_any_edit_returns_the_starting_topic(self):
        body = self.client.get(self.url).json()

        self.assertEqual(body, {'text': STARTING, 'updated_at': None, 'is_default': True})

    def test_put_saves_a_new_topic(self):
        response = self.put(f'  {NEW}  ')

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body['text'], body['is_default']), (NEW, False))
        self.assertIsNotNone(body['updated_at'])
        self.assertEqual(self.client.get(self.url).json()['text'], NEW)

    def test_each_edit_is_kept_in_the_history(self):
        self.put(NEW)
        self.put('A third topic: stroke lesion segmentation in diffusion MRI.')

        self.assertEqual(Topic.objects.count(), 2)

    def test_saving_the_same_text_adds_no_row(self):
        self.put(NEW)
        self.put(NEW)

        self.assertEqual(Topic.objects.count(), 1)

    def test_refuses_a_topic_too_short_or_too_long_or_missing(self):
        cases = {
            'short': ('brain', 'at least 20 characters'),
            'long': ('x' * 1001, 'under 1000 characters'),
            'blank': ('   ', 'Describe your research topic'),
        }
        for name, (text, message) in cases.items():
            with self.subTest(name):
                response = self.put(text)

                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['kind'], 'invalid_topic')
                self.assertIn(message, response.json()['error'])
        missing = self.client.put(self.url, {}, content_type='application/json')
        self.assertEqual(missing.status_code, 400)
        self.assertFalse(Topic.objects.exists())

    def test_other_methods_are_refused(self):
        self.assertEqual(self.client.post(self.url, {'text': NEW}).status_code, 405)


def topic_told(model):
    """What get_topic told the scripted model, from the last request it received."""
    import json

    messages = model.requests[-1]['messages']
    results = [json.loads(m['content']) for m in messages if m['role'] == 'tool']
    return next(r['topic'] for r in results if 'topic' in r)


@override_settings(RESEARCH_TOPIC=STARTING)
class JudgeUsesTheStoredTopicTests(FreshLibrary, TestCase):
    def paste(self, text):
        model = FakeModel(*agent_turns())
        with (
            mock.patch.object(services, 'make_model', return_value=model),
            mock.patch.object(services, 'make_arxiv_client', return_value=FakeArxiv()),
        ):
            self.client.post(
                reverse('papers:paper-list'), {'paper': text}, content_type='application/json'
            )
        return model

    def test_judges_against_the_starting_topic_then_the_saved_one(self):
        first = self.paste('2410.01234')
        Topic.objects.create(text=NEW)
        Verdict.objects.all().delete()
        from .models import Paper

        Paper.objects.all().delete()
        # Clear the library too: otherwise the agent rightly finds the paper is saved.
        self.library.remove('2410.01234')
        second = self.paste('2410.01234')

        # The model reads the topic with get_topic (the second tool it calls).
        self.assertEqual(topic_told(first), STARTING)
        self.assertEqual(topic_told(second), NEW)
        self.assertEqual(Verdict.objects.get().topic, NEW)

    def test_a_verdict_keeps_the_topic_it_was_judged_against(self):
        self.paste('2410.01234')
        Topic.objects.create(text=NEW)

        self.assertEqual(Verdict.objects.get().topic, STARTING)


class GetTopicToolTests(PlainTestCase):
    def test_returns_the_topic(self):
        self.assertEqual(topic_tool.run_tool(lambda: f'  {NEW} '), {'ok': True, 'topic': NEW})

    def test_an_empty_topic_is_an_error_for_the_model(self):
        result = topic_tool.run_tool(lambda: '')

        self.assertFalse(result['ok'])
        self.assertIn('No research topic is set', result['error'])

    def test_a_storage_failure_is_returned_not_raised(self):
        def broken():
            raise RuntimeError('database is locked')

        result = topic_tool.run_tool(broken)

        self.assertFalse(result['ok'])
        self.assertIn('database is locked', result['error'])

    def test_tool_takes_no_arguments(self):
        self.assertEqual(topic_tool.TOOL['name'], 'get_topic')
        self.assertEqual(topic_tool.TOOL['parameters']['properties'], {})
