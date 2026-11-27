"""Deployment settings: the frame rule for the React page and the production settings."""

import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from config.frames import add_frame_header

BACKEND = Path(__file__).resolve().parent.parent


class FrameHeaderTests(SimpleTestCase):
    def headers_for(self, path):
        headers = {}
        add_frame_header(headers, path, '/')
        return headers

    @override_settings(FRAME_ANCESTORS=[])
    def test_the_page_may_not_be_framed_by_default(self):
        self.assertEqual(self.headers_for('/dist/index.html'), {'X-Frame-Options': 'DENY'})

    @override_settings(FRAME_ANCESTORS=['https://huggingface.co'])
    def test_the_listed_sites_may_frame_the_page(self):
        self.assertEqual(
            self.headers_for('/dist/index.html'),
            {'Content-Security-Policy': "frame-ancestors 'self' https://huggingface.co"},
        )

    @override_settings(FRAME_ANCESTORS=[])
    def test_scripts_and_styles_get_no_frame_header(self):
        self.assertEqual(self.headers_for('/dist/assets/index.js'), {})


class ProductionSettingsTests(SimpleTestCase):
    """Loads the settings the Dockerfile uses in a fresh Python, as the Space does."""

    def settings_with(self, **env):
        code = (
            'import django; from django.conf import settings; django.setup(); '
            'print(settings.DEBUG, settings.ALLOWED_HOSTS, settings.CSRF_TRUSTED_ORIGINS, '
            "getattr(settings, 'SECURE_PROXY_SSL_HEADER', None), "
            "'django.middleware.clickjacking.XFrameOptionsMiddleware' in settings.MIDDLEWARE, "
            "getattr(settings, 'SECURE_CSP', None))"
        )
        clean = {k: v for k, v in os.environ.items() if not k.startswith('DJANGO_')}
        # Set but empty counts as not set, and keeps backend/.env from filling them in.
        unset = dict.fromkeys(
            [
                'DJANGO_DEBUG',
                'DJANGO_SECRET_KEY',
                'DJANGO_ALLOWED_HOSTS',
                'DJANGO_CSRF_TRUSTED_ORIGINS',
                'DJANGO_BEHIND_HTTPS_PROXY',
                'DJANGO_FRAME_ANCESTORS',
            ],
            '',
        )
        result = subprocess.run(
            [sys.executable, '-c', code],
            cwd=BACKEND,
            env={**clean, **unset, 'DJANGO_SETTINGS_MODULE': 'config.settings', **env},
            capture_output=True,
            text=True,
            timeout=60,
        )
        return result

    def test_the_space_settings(self):
        result = self.settings_with(
            DJANGO_DEBUG='false',
            DJANGO_SECRET_KEY='x' * 50,
            DJANGO_ALLOWED_HOSTS='.hf.space,localhost',
            DJANGO_CSRF_TRUSTED_ORIGINS='https://me-paperscout.hf.space',
            DJANGO_BEHIND_HTTPS_PROXY='true',
            DJANGO_FRAME_ANCESTORS='https://huggingface.co',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.strip(),
            "False ['.hf.space', 'localhost'] ['https://me-paperscout.hf.space'] "
            "('HTTP_X_FORWARDED_PROTO', 'https') False "
            "{'frame-ancestors': [\"'self'\", 'https://huggingface.co']}",
        )

    def test_without_the_deployment_settings_nothing_changes(self):
        result = self.settings_with(DJANGO_DEBUG='true')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "True ['localhost', '127.0.0.1'] [] None True {}")

    def test_production_refuses_a_missing_secret_key(self):
        result = self.settings_with(DJANGO_DEBUG='false')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DJANGO_SECRET_KEY', result.stderr)
