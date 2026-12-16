"""Shared pytest configuration."""

from collections.abc import Iterator

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Register the markers used across the suite."""
    config.addinivalue_line(
        "markers",
        "live: calls the real Fabric API with credentials from the "
        "environment; CI runs these in a step that does not block the build",
    )


class _NoBrowser:
    """Stands in for InteractiveBrowserCredential: a test never signs in."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError(
            "A test tried to open the browser to sign in: patch "
            "InteractiveBrowserCredential or pyfabricops.cicd.provision."
            "sign_in, or pass --offline to cicd-init."
        )


@pytest.fixture(autouse=True)
def _no_browser_sign_in(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """No unit test opens a browser; a live one may."""
    if request.node.get_closest_marker("live") is None:
        monkeypatch.setattr(
            "pyfabricops.api.auth.InteractiveBrowserCredential", _NoBrowser
        )
    yield
