"""Tests of apps.py: the secret never reaches the Rayfin CLI."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pyfabricops.cicd import apps as deploy_app
from pyfabricops.cicd import config
from pyfabricops.cicd import credentials as common
from pyfabricops.cicd.config import App

SECRET = "the-client-secret"
TOKEN = "eyJ.the-access-token"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> App:
    """An app in a temporary apps/, with a service principal set."""
    monkeypatch.setattr(config, "apps_folder", lambda: tmp_path)
    folder = tmp_path / "sales" / "rayfin"
    folder.mkdir(parents=True)
    (folder / "rayfin.yml").write_text("id: sales\n")
    monkeypatch.setenv("FAB_TENANT_ID", "tenant")
    monkeypatch.setenv("FAB_CLIENT_ID", "client")
    monkeypatch.setenv("FAB_CLIENT_SECRET", SECRET)
    monkeypatch.setattr(
        deploy_app, "fabric_token", lambda: common.Token(TOKEN, 3600)
    )
    monkeypatch.setattr(shutil, "which", lambda _: "npx")
    return App("sales", "Sales App", "ws", {})


def test_rayfin_up_gets_a_token_and_never_the_secret(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        calls.append({"args": args, **kwargs})
        # rayfin up rewrites rayfin.yml; the script puts it back.
        (app.folder / "rayfin" / "rayfin.yml").write_text("changed\n")
        return subprocess.CompletedProcess(
            args, 0, stdout='{"status": "success"}\n', stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    deploy_app.up(app, "workspace-id", force=False)

    (call,) = calls
    assert SECRET not in " ".join(call["args"])
    assert "login" not in call["args"]
    environment = call["env"]
    assert not {"FAB_CLIENT_SECRET", "FAB_CLIENT_ID"} & set(environment)
    assert environment["RAYFIN_TOKEN"] == TOKEN
    assert environment["RAYFIN_WORKSPACE_ID"] == "workspace-id"
    assert environment["RAYFIN_TENANT_ID"] == "tenant"
    assert call["cwd"] == app.folder
    assert (app.folder / "rayfin" / "rayfin.yml").read_text() == "id: sales\n"


def test_a_failed_deployment_exits_with_no_secret(
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    common._SECRETS.update({SECRET, TOKEN})

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        message = (
            f"failed with {TOKEN} for 11111111-1111-1111-1111-111111111111"
        )
        return subprocess.CompletedProcess(args, 1, stdout="", stderr=message)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(SystemExit):
        deploy_app.up(app, "workspace-id", force=False)
    printed = capsys.readouterr().err
    assert TOKEN not in printed and "11111111" not in printed
