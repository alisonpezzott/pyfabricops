"""Tests of credentials.py: the tenant of a run, and logs without secrets."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pyfabricops.cicd import config
from pyfabricops.cicd import credentials as common
from pyfabricops.cicd.config import Environment, parse

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"

CONFIG = f"""
environments:
  dev: {{ workspace: d, gitConnected: true, tenant: {TENANT_A} }}
  prod: {{ workspace: p, branch: main, tenant: {TENANT_B.upper()} }}
  test: {{ workspace: t, branch: test }}
"""


def environments() -> dict[str, Environment]:
    return {e.name: e for e in parse(CONFIG)}


def test_credentials_of_another_tenant_stop_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_A)
    with pytest.raises(SystemExit) as error:
        common.check_tenant(environments()["prod"])
    assert "another tenant" in str(error.value)


def test_the_tenant_is_compared_without_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_B)
    common.check_tenant(environments()["prod"])


def test_an_environment_without_tenant_takes_any(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_A)
    common.check_tenant(environments()["test"])


def test_dev_connected_to_git_in_another_tenant_stops_the_run() -> None:
    found = environments()
    with pytest.raises(SystemExit) as error:
        common.check_same_tenant(found["dev"], found["prod"])
    assert "another tenant" in str(error.value)
    common.check_same_tenant(found["dev"], found["test"])


def test_hide_removes_secrets_and_ids() -> None:
    common._SECRETS.add("s3cret")
    text = common.hide(f"s3cret for {TENANT_A}")
    assert text == "*** for <id>"


def test_the_env_file_of_the_environment_comes_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in common.CREDENTIALS:
        # Set, then removed: monkeypatch takes away what load_dotenv sets.
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    (tmp_path / ".env").write_text(
        "FAB_TENANT_ID=from-env\nFAB_CLIENT_ID=c\nFAB_CLIENT_SECRET=s\n",
        encoding="utf-8",
    )
    (tmp_path / ".env.prod").write_text(
        "FAB_TENANT_ID=from-prod\n", encoding="utf-8"
    )
    monkeypatch.setattr(common, "_SECRETS", set())
    config.set_root(tmp_path)
    try:
        common.load_credentials("prod")
    finally:
        config.set_root(None)
    assert os.environ["FAB_TENANT_ID"] == "from-prod"
    assert os.environ["FAB_CLIENT_ID"] == "c"
