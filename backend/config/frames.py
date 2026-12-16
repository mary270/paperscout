"""The frame rule for the React page, which WhiteNoise serves before Django's middleware.

The API gets it from Django: X-Frame-Options DENY, or, when DJANGO_FRAME_ANCESTORS is set
(Hugging Face shows a Space in a frame on huggingface.co), a Content-Security-Policy that
allows only those sites.
"""

from django.conf import settings


def add_frame_header(headers, path, url):
    if not path.endswith('.html'):
        return
    if settings.FRAME_ANCESTORS:
        sites = ' '.join(["'self'", *settings.FRAME_ANCESTORS])
        headers['Content-Security-Policy'] = f'frame-ancestors {sites}'
    else:
        headers['X-Frame-Options'] = 'DENY'
