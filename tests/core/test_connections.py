"""Tests of core/connections.py: binding a semantic model to a connection."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from pyfabricops.api.api import ApiResult
from pyfabricops.core import connections

ARGS = {
    "workspace": "Sales",
    "semantic_model": "Sales Model",
    "connection_type": "SQL",
    "connection_path": "server.database.windows.net;sales",
    "connection": "sales-sql",
}


@pytest.fixture
def ids(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every name resolves to an ID."""
    monkeypatch.setattr(connections, "resolve_workspace", lambda w: "w-id")
    monkeypatch.setattr(
        connections, "resolve_semantic_model", lambda w, m: "m-id"
    )
    monkeypatch.setattr(connections, "resolve_connection", lambda c: "c-id")


def test_a_refused_binding_logs_an_error_and_no_success(
    ids: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = MagicMock(
        return_value=ApiResult(success=False, status_code=400, error="Bad")
    )
    logger = MagicMock()
    monkeypatch.setattr(connections, "api_request", api)
    monkeypatch.setattr(connections, "logger", logger)

    assert connections.bind_semantic_model_connection(**ARGS) is None

    logger.error.assert_called_once()
    assert "Bad" in logger.error.call_args.args[0]
    logger.success.assert_not_called()


def test_a_binding_sends_the_ids_and_logs_success(
    ids: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = MagicMock(return_value=ApiResult(success=True, status_code=200))
    logger = MagicMock()
    monkeypatch.setattr(connections, "api_request", api)
    monkeypatch.setattr(connections, "logger", logger)

    connections.bind_semantic_model_connection(**ARGS)

    kwargs = api.call_args.kwargs
    assert kwargs["endpoint"] == (
        "/workspaces/w-id/semanticModels/m-id/bindConnection"
    )
    assert kwargs["payload"]["connectionBinding"]["id"] == "c-id"
    logger.success.assert_called_once()


def test_a_connection_not_found_binds_nothing(
    ids: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = MagicMock()
    monkeypatch.setattr(connections, "api_request", api)
    monkeypatch.setattr(connections, "resolve_connection", lambda c: None)

    assert connections.bind_semantic_model_connection(**ARGS) is None
    api.assert_not_called()
