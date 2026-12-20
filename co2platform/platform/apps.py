"""App configuration of the platform module."""

from django.apps import AppConfig


class PlatformConfig(AppConfig):
    name = "co2platform.platform"
    label = "platform"

    def ready(self) -> None:
        import co2platform.platform.checks  # noqa: F401  registers the system checks (06 11.4)
