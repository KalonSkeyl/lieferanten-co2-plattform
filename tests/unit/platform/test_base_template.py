"""Page frame of 06 9.3: htmx from the vendor folder, its configuration, no inline script."""

from __future__ import annotations

import json
import re

from django.test import RequestFactory

from co2platform.platform.errors import NotFound
from co2platform.platform.rendering import render_error

EXPECTED_CONFIG = {
    "includeIndicatorStyles": False,
    "allowEval": False,
    "allowScriptTags": False,
    "selfRequestsOnly": True,
    "historyCacheSize": 0,
    "responseHandling": [
        {"code": "204", "swap": False},
        {"code": "[23]..", "swap": True},
        {"code": "422", "swap": True},
        {"code": "409", "swap": True},
        {"code": "429", "swap": True},
        {"code": "[45]..", "swap": False, "error": True},
        {"code": "...", "swap": True},
    ],
}


def test_page_frame_loads_htmx_with_the_configuration_of_06() -> None:
    html = render_error(RequestFactory().get("/"), NotFound()).content.decode()
    config = re.search(r"<meta name=\"htmx-config\" content='([^']*)'>", html)
    assert config is not None
    assert json.loads(config.group(1)) == EXPECTED_CONFIG
    assert '<script src="/static/vendor/htmx-2.0.11.min.js" defer></script>' in html
    assert '<script src="/static/platform/htmx-errors.js" defer></script>' in html
    assert re.search(r"<script>(?!</script>)", html) is None


def test_page_frame_has_the_colour_scheme_toggle_and_loads_theme_script_first() -> None:
    html = render_error(RequestFactory().get("/"), NotFound()).content.decode()
    theme = '<script src="/static/platform/theme.js"></script>'
    assert theme in html
    assert html.index(theme) < html.index('href="/static/platform/tokens.css"')
    assert html.index(theme) < html.index('href="/static/platform/app.css"')
    button = re.search(r"<button[^>]*id=\"theme-toggle\"[^>]*>", html)
    assert button is not None
    assert " hidden" in button.group(0)
    assert 'aria-pressed="false"' in button.group(0)
    assert "style=" not in html
