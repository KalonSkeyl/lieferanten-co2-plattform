"""WSGI entry point (06 11.10): runserver and later gunicorn load `application` from here."""

from __future__ import annotations

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "co2platform.config.settings")
application = get_wsgi_application()
