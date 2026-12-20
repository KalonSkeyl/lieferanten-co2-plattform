"""Hypothesis profile of the calc tests: derandomized for the normal run (Plan P04 D10)."""

import os

from hypothesis import settings

settings.register_profile("p04", derandomize=True)
settings.register_profile("p04-explore", derandomize=False, max_examples=2000)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "p04"))
