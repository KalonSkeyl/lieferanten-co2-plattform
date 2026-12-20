"""Probe app of 06 13.6 Nr. 8: installed only in test and ci (P01 D6)."""

from __future__ import annotations

from django.apps import AppConfig


class ProbeConfig(AppConfig):
    name = "tests.probe"
    label = "probe"
