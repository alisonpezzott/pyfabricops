"""Tests of workspace.py: the items of the repository it leaves alone."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import pyfabricops as pf
from pyfabricops.cicd import config, credentials
from pyfabricops.cicd.config import App, Environment
from pyfabricops.cicd.credentials import hide
from pyfabricops.cicd.workspace import (
    SourceItem,
    app_definition,
    by_hand,
    delete_orphans,
    deploy_app_items,
    fabric_apps,
    list_workspace,
    require_workspace,
    unsupported,
    update_from_git,
    without_capacity,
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


def test_a_workspace_that_cannot_be_read_is_named_by_its_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(credentials, "_NAMES", {PROD_MODEL: "prod"})
    monkeypatch.setattr(pf, "list_items", lambda *args, **kwargs: None)
    monkeypatch.setattr(pf, "get_workspace", lambda *args, **kwargs: None)
    with pytest.raises(SystemExit, match="workspace prod") as listed:
        list_workspace(PROD_MODEL)
    with pytest.raises(SystemExit, match="workspace prod") as read:
        without_capacity(PROD_MODEL, [item("Lakehouse", "Sales")])
    assert PROD_MODEL not in str(listed.value) + str(read.value)


def test_an_error_of_fabric_is_printed_without_ids(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(credentials, "_NAMES", {})
    item_id = DEV_MODEL
    monkeypatch.setattr(
        pf,
        "list_items",
        lambda *args, **kwargs: [
            {"type": "Report", "displayName": "Sales", "id": item_id}
        ],
    )
    monkeypatch.setattr(
        pf,
        "api_request",
        lambda *args, **kwargs: SimpleNamespace(
            success=False, error=f"Item {item_id} is locked."
        ),
    )
    assert not delete_orphans(PROD_MODEL, [("Report", "Sales")])
    out = capsys.readouterr().out
    assert "could not delete it: Item <id> is locked." in out
    assert item_id not in out


def test_an_app_of_apps_is_left_out_of_the_fabric_apps_to_deploy() -> None:
    assert fabric_apps(ITEMS, {"order-risk"}) == []
    assert [i.name for i in fabric_apps(ITEMS, {"another"})] == ["order-risk"]


def test_the_apps_deploy_app_makes_are_those_of_apps_in_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "apps_folder", lambda: tmp_path)
    for name in ("sales", "elsewhere", "empty"):
        (tmp_path / name).mkdir()
    for name in ("sales", "elsewhere"):
        (tmp_path / name / "package.json").write_text("{}")
    environment = Environment(
        name="prod",
        workspace="Sales-PRD",
        branches=("main",),
        tenant=None,
        git_connected=False,
        value_set=None,
        parameters={},
        apps={
            "sales": App("sales", "Sales App", "Sales-PRD", {}),
            "elsewhere": App("elsewhere", "Other App", "Apps-PRD", {}),
            # Its folder holds no app yet: deploy-app skips it.
            "empty": App("empty", "Empty App", "Sales-PRD", {}),
        },
    )
    assert deploy_app_items(environment) == {"Sales App"}


HEAD = "a" * 40
BRANCH = "b" * 40


def change(
    name: str, item_type: str, local: str | None, remote: str | None
) -> dict[str, Any]:
    return {
        "workspaceChange": local,
        "remoteChange": remote,
        "itemMetadata": {"displayName": name, "itemType": item_type},
    }


def git(
    monkeypatch: pytest.MonkeyPatch, head: str, changes: list[dict[str, Any]]
) -> list[str]:
    """A workspace whose Git status says this; the calls made, by path."""
    calls: list[str] = []

    def api_request(path: str, **kwargs: Any) -> Any:
        calls.append(path)
        data = {
            "workspaceHead": head,
            "remoteCommitHash": BRANCH,
            "changes": changes,
        }
        return SimpleNamespace(success=True, data=data, error=None)

    monkeypatch.setattr(pf, "api_request", api_request)
    return calls


def test_a_change_not_committed_does_not_fail_a_workspace_up_to_date(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = git(
        monkeypatch, BRANCH, [change("Sales", "Report", "Modified", None)]
    )
    assert update_from_git("ws", "dev", apply=True, strict=True) == 0
    out = capsys.readouterr().out
    assert "Sales.Report (Modified)" in out
    assert "up to date" in out
    assert not any("updateFromGit" in call for call in calls)


def test_an_update_leaves_the_changes_of_other_items_as_they_are(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = git(
        monkeypatch,
        HEAD,
        [
            change("Draft", "Notebook", "Added", None),
            change("Sales", "SemanticModel", None, "Modified"),
        ],
    )
    assert update_from_git("ws", "dev", apply=True, strict=True) == 0
    out = capsys.readouterr().out
    assert "Draft.Notebook (Added)" in out
    assert "Sales.SemanticModel (Modified)" in out
    assert calls[-1].endswith("/git/updateFromGit")


def test_an_item_changed_on_both_sides_stops_the_update(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = git(
        monkeypatch,
        HEAD,
        [change("Sales", "SemanticModel", "Modified", "Modified")],
    )
    assert update_from_git("ws", "dev", apply=True, strict=True) == 1
    assert "in Git Modified" in capsys.readouterr().out
    assert not any("updateFromGit" in call for call in calls)


def test_an_app_deploy_app_made_is_no_change(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    git(
        monkeypatch, BRANCH, [change("App Teste", "AppBackend", "Added", None)]
    )
    assert (
        update_from_git(
            "ws",
            "dev",
            apply=True,
            strict=True,
            deployed_apps={"App Teste"},
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "pyfabricops deploy-app made, not committed: not counted" in out
    assert "changes not committed" not in out


def test_reconcile_still_fails_on_a_change_not_committed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    git(monkeypatch, BRANCH, [change("Sales", "Report", "Modified", None)])
    assert update_from_git("ws", "dev", apply=False, strict=True) == 1
    # --plan only tells.
    assert update_from_git("ws", "dev", apply=False, strict=False) == 0


def test_commits_outside_the_workspace_bring_no_item(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A commit of apps/ or the pipelines only: the workspace is behind its
    # branch, but no item differs.
    calls = git(monkeypatch, HEAD, [])
    assert update_from_git("ws", "dev", apply=False, strict=True) == 0
    assert "brings no item" in capsys.readouterr().out
    assert update_from_git("ws", "dev", apply=True, strict=True) == 0
    assert calls[-1].endswith("/git/updateFromGit")
