"""Django settings for the PaperScout API.

Every value that changes between machines comes from the environment (or `backend/.env`,
which is not committed). `.env.example` lists them.
"""

import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def env(name, default):
    """A setting from the environment. An empty value counts as not set."""
    return os.environ.get(name, '').strip() or default


DEBUG = env('DJANGO_DEBUG', 'false').lower() == 'true'
TESTING = sys.argv[1:2] == ['test']

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
MAKE_A_KEY = 'One way to make one: python -c "import secrets; print(secrets.token_urlsafe(50))"'
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured(
        f'Set DJANGO_SECRET_KEY to a random value of at least 50 characters, or set '
        f'DJANGO_DEBUG=true for local development. {MAKE_A_KEY}'
    )
if not SECRET_KEY:
    SECRET_KEY = 'django-insecure-local-development-only'

ALLOWED_HOSTS = [
    host.strip()
    for host in env('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')
    if host.strip()
]

# Deployment (Dockerfile, Render). The app's address, for example
# https://paperscout.onrender.com, so form posts such as the admin login pass Django's
# CSRF origin check.
CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in env('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',') if origin.strip()
]
# Render serves the app over HTTPS through a proxy, which tells Django with this header.
if env('DJANGO_BEHIND_HTTPS_PROXY', 'false').lower() == 'true':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
# Sites allowed to show the page in a frame, for a host that shows apps inside a frame (as
# Hugging Face Spaces do), which Django's default (X-Frame-Options: DENY) would block.
# Not needed on Render.
FRAME_ANCESTORS = [
    site.strip() for site in env('DJANGO_FRAME_ANCESTORS', '').split(',') if site.strip()
]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'papers',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # Serves the built React page and Django's own static files (STATIC_ROOT, FRONTEND_DIR).
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
if FRAME_ANCESTORS:
    MIDDLEWARE.remove('django.middleware.clickjacking.XFrameOptionsMiddleware')
    MIDDLEWARE.append('django.middleware.csp.ContentSecurityPolicyMiddleware')
    SECURE_CSP = {'frame-ancestors': ["'self'", *FRAME_ANCESTORS]}

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': env('DJANGO_DB_PATH', str(BASE_DIR / 'db.sqlite3')),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
# Where `collectstatic` puts Django's own static files (the admin's) for WhiteNoise.
STATIC_ROOT = Path(env('DJANGO_STATIC_ROOT', str(BASE_DIR / '.cache' / 'static')))

# The built React page (`npm run build` in frontend/). When it exists, Django serves it at
# /, so the page and the API are one site, as with Vite's proxy in development.
FRONTEND_DIR = Path(env('FRONTEND_DIR', str(BASE_DIR.parent / 'frontend' / 'dist')))
if FRONTEND_DIR.is_dir():
    WHITENOISE_ROOT = FRONTEND_DIR
    WHITENOISE_INDEX_FILE = True
    # WhiteNoise answers before Django's middleware runs, so the page gets the same frame
    # rule here: only these sites (or none) may show it in a frame.
    from config.frames import add_frame_header

    WHITENOISE_ADD_HEADERS_FUNCTION = add_frame_header
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# The API is single-user and local (the proposal leaves out multiple users), so it returns
# JSON only and has no login. With no authentication classes, DRF does not apply its
# session CSRF check, which only matters for logged-in sessions. Pagination matches
# RunBoard's /api/v1/.
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.AllowAny'],
    'UNAUTHENTICATED_USER': None,
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
}

# Where fetched arXiv papers are cached (one JSON file each). Not committed.
ARXIV_CACHE_DIR = Path(env('ARXIV_CACHE_DIR', str(BASE_DIR / '.cache' / 'arxiv')))

# Sections read from arXiv's HTML version of each paper, for the paper at a glance.
FULLTEXT_CACHE_DIR = Path(env('FULLTEXT_CACHE_DIR', str(BASE_DIR / '.cache' / 'fulltext')))

# The ChromaDB library of saved papers. Not committed; `manage.py library sync` rebuilds it
# from the database.
LIBRARY_DIR = Path(env('LIBRARY_DIR', str(BASE_DIR / '.cache' / 'chroma')))

# The starting research topic. Once it is edited on the page, the newest saved Topic is
# used instead (papers.models.Topic), and the get_topic tool reads that.
DEFAULT_RESEARCH_TOPIC = (
    'Brain tumor detection and segmentation in MRI with deep learning, including '
    'explainability methods such as Grad-CAM used to help label brain tumor datasets.'
)
RESEARCH_TOPIC = env('RESEARCH_TOPIC', DEFAULT_RESEARCH_TOPIC)

# End-to-end tests only: judge with the fixed stand-ins in papers/e2e.py instead of arXiv and
# a real model. Refused outside debug mode, so a real deployment can never use them.
E2E_FAKES = env('PAPERSCOUT_E2E', 'false').lower() == 'true'
if E2E_FAKES and not DEBUG:
    raise ImproperlyConfigured('PAPERSCOUT_E2E=true is only allowed with DJANGO_DEBUG=true.')

# The agent's step log, one JSON line per step (papers/agent_log.py). Off in tests.
AGENT_LOG = None if TESTING else Path(env('AGENT_LOG', str(BASE_DIR / 'logs' / 'agent.jsonl')))

# The fallback model, on Groq: it continues a run after the main model gives two invalid
# verdicts. A different model family from the main one, so it fails differently.
LLM_FALLBACK_MODEL = env('LLM_FALLBACK_MODEL', 'qwen/qwen3.8-27b')

# Tests and the Playwright run keep the library in memory with the hash embedding, so they
# never open the real library or download the embedding model.
LIBRARY_IN_MEMORY = TESTING or E2E_FAKES
