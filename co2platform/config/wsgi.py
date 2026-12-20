"""WSGI entry point (06 11.10): runserver and later gunicorn load `application` from here.

Every new connection of the web process checks its role (06 8.2, ML-15 i).
Mail goes out through the delivery threads of platform.mail (06 7.5).
"""

from __future__ import annotations

import os

from django.core.wsgi import get_wsgi_application
from django.db.backends.signals import connection_created

from co2platform.platform.db_guard import check_new_connection
from co2platform.platform.mail import use_pool

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "co2platform.config.settings")
application = get_wsgi_application()
connection_created.connect(check_new_connection)
use_pool()
