"""Tests of workspace.py: the items of the repository it leaves alone."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path

import pytest

import pyfabricops as pf
from pyfabricops.cicd import credentials
from pyfabricops.cicd.credentials import hide
from pyfabricops.cicd.workspace import (
    SourceItem,
    app_definition,
    by_hand,
    fabric_apps,
    require_workspace,
    unsupported,
)

DEV_MODEL = "3c1b17f2-9ee9-4c03-bcbb-bf2e47c5fdb1"
PROD_MODEL = "0b9a7e52-1f3c-4d2e-9a8b-7c6d5e4f3a21"


def item(item_type: str, name: str) -> SourceItem:
    return SourceItem(item_type, name, None, Path(f"{name}.{item_type}"))


ITEMS = [
    item("SemanticModel", "Sales"),
    item("AppBackend", "order-risk"),
    item("Dashboard", "Board"),
]


def test_a_fabric_app_written_by_git_is_not_made_by_hand() -> None:
    assert [i.name for i in by_hand(ITEMS)] == ["Board"]
    assert [i.name for i in fabric_apps(ITEMS)] == ["order-risk"]


def test_a_fabric_app_missing_from_the_target_does_not_stop_the_run() -> None:
    problems = unsupported(
        ITEMS, translated=True, target={}, environment="prod"
    )
    assert not any("AppBackend" in problem for problem in problems)
    assert any("Dashboard" in problem for problem in problems)


class Ids:
    """Translates as pf.WorkspaceIdMap does: in place, under a folder."""

    def translate(self, folder: str | Path) -> None:
        for file in Path(folder).rglob("*.js"):
            text = file.read_text(encoding="utf-8")
            file.write_text(text.replace(DEV_MODEL, PROD_MODEL), "utf-8")


def test_the_frontend_of_a_fabric_app_gets_the_ids_of_the_target(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "order-risk.AppBackend"
    (folder / "frontend").mkdir(parents=True)
    (folder / "rayfin.yml").write_text("services: {}\n", encoding="utf-8")
    with zipfile.ZipFile(folder / "frontend" / "static-app.zip", "w") as z:
        z.writestr("index.html", "<html></html>")
        z.writestr("assets/index.js", f"model:`{DEV_MODEL}`")
    app = SourceItem("AppBackend", "order-risk", None, folder)

    parts = {
        p["path"]: base64.b64decode(p["payload"])
        for p in app_definition(app, Ids())["parts"]
    }

    assert set(parts) == {"rayfin.yml", "frontend/static-app.zip"}
    with zipfile.ZipFile(io.BytesIO(parts["frontend/static-app.zip"])) as z:
        assert z.read("assets/index.js").decode() == f"model:`{PROD_MODEL}`"
        assert z.read("index.html") == b"<html></html>"


def test_without_ids_the_frontend_goes_as_it_is(tmp_path: Path) -> None:
    folder = tmp_path / "order-risk.AppBackend"
    folder.mkdir()
    (folder / "static-app.zip").write_bytes(b"PK as it is")
    app = SourceItem("AppBackend", "order-risk", None, folder)

    (part,) = app_definition(app, None)["parts"]

    assert base64.b64decode(part["payload"]) == b"PK as it is"


def test_the_log_names_the_workspace_of_a_run_by_its_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(credentials, "_NAMES", {})
    monkeypatch.setattr(pf, "resolve_workspace", lambda name: PROD_MODEL)
    assert require_workspace("Sales - Prod", "prod") == PROD_MODEL
    assert hide(f"workspace '{PROD_MODEL}'") == "workspace 'prod'"
