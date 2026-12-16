import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from django.db import OperationalError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse


class HealthTests(TestCase):
    def test_reports_ok_when_the_database_answers(self):
        response = self.client.get(reverse('papers:health'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok', 'database': 'ok'})

    def test_reports_503_when_the_database_fails(self):
        with mock.patch('papers.views.connection.cursor', side_effect=OperationalError):
            response = self.client.get(reverse('papers:health'))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'error', 'database': 'unavailable'})

    def test_refuses_post(self):
        response = self.client.post(reverse('papers:health'))

        self.assertEqual(response.status_code, 405)


class SettingsTests(SimpleTestCase):
    """Settings are loaded in a fresh Python process, so these tests cannot change the
    settings the other tests run with. A local `.env` cannot interfere: load_dotenv never
    overrides a variable that is already set, and every test sets the ones it checks."""

    def load_settings(self, **environment):
        backend = Path(__file__).resolve().parent.parent
        return subprocess.run(
            [sys.executable, '-c', 'import config.settings'],
            cwd=backend,
            env={**os.environ, **environment},
            capture_output=True,
            text=True,
        )

    def test_production_refuses_a_missing_secret_key(self):
        result = self.load_settings(DJANGO_DEBUG='false', DJANGO_SECRET_KEY=' ')

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Set DJANGO_SECRET_KEY', result.stderr)

    def test_production_accepts_a_long_secret_key(self):
        result = self.load_settings(DJANGO_DEBUG='false', DJANGO_SECRET_KEY='x' * 50)

        self.assertEqual(result.returncode, 0, result.stderr)
