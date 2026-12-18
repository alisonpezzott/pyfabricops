"""Tests of snapshot.py, and of a deploy to another tenant than dev's."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import pyfabricops as pf
from pyfabricops.cicd import config, snapshot, workspace
from pyfabricops.cicd.check import check_repository

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"
DEV = "00000000-0000-4000-8000-0000000000a1"
CLIENT = "00000000-0000-4000-8000-0000000000b1"
LAKEHOUSE = "00000000-0000-4000-8000-0000000000a2"
LAKEHOUSE_LOGICAL = "00000000-0000-4000-8000-0000000000a3"

CONFIG = f"""
environments:
  dev: {{ workspace: Sales-DEV, branch: develop, gitConnected: true, tenant: {TENANT_A} }}
  prod: {{ workspace: Sales-PRD, branch: main, tenant: {TENANT_A} }}
  client-b: {{ workspace: Sales, branch: main, tenant: {TENANT_B}, wave: 2 }}
"""

RECORD = {
    "version": 1,
    "workspace": DEV,
    "items": [
        {
            "type": "Lakehouse",
            "displayName": "bronze",
            "id": LAKEHOUSE,
            "logicalId": LAKEHOUSE_LOGICAL,
        }
    ],
}


@pytest.fixture
def repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """A repository with dev connected to Git and a client in tenant B."""
    (tmp_path / "environments.yml").write_text(CONFIG, encoding="utf-8")
    lakehouse = tmp_path / "fabric-workspace" / "bronze.Lakehouse"
    lakehouse.mkdir(parents=True)
    (lakehouse / ".platform").write_text(
        json.dumps(
            {
                "metadata": {"type": "Lakehouse", "displayName": "bronze"},
                "config": {"logicalId": LAKEHOUSE_LOGICAL},
            }
        ),
        encoding="utf-8",
    )
    for name in ("FAB_TENANT_ID", "FAB_CLIENT_ID", "FAB_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    config.set_root(tmp_path)
    yield tmp_path
    config.set_root(None)


def write_record(folder: Path, record: Any = RECORD) -> None:
    (folder / config.IDS_NAME).write_text(json.dumps(record), encoding="utf-8")


def test_without_a_record_each_run_makes_it(repository: Path) -> None:
    assert snapshot.record_status() == (snapshot.IN_RUN, [])
    checks, _ = check_repository(repository)
    (record,) = [c for c in checks if c.name == config.IDS_NAME]
    assert record.status == "pass"
    assert "each run records the IDs of dev" in record.detail


def test_a_committed_record_that_does_not_fit_is_told_with_what_to_do(
    repository: Path,
) -> None:
    write_record(repository, {**RECORD, "items": []})
    problems = snapshot.record_problems()
    assert "client-b translate the IDs of dev" in problems[1]
    assert "pyfabricops snapshot" in problems[1]
    assert "or delete it" in problems[1]


def test_a_record_of_every_item_fits(repository: Path) -> None:
    write_record(repository)
    assert snapshot.record_problems() == []


def test_an_item_the_record_lacks_is_named(repository: Path) -> None:
    write_record(repository, {**RECORD, "items": []})
    problems = snapshot.record_problems()
    assert problems[0] == (
        f"{config.IDS_NAME}: bronze.Lakehouse: not in the record of the "
        "workspace."
    )


def test_no_record_is_needed_within_one_tenant(repository: Path) -> None:
    (repository / "environments.yml").write_text(
        CONFIG.replace(TENANT_B, TENANT_A), encoding="utf-8"
    )
    config._read_all.cache_clear()
    assert snapshot.record_problems() == []


def test_environments_check_stops_on_a_record_that_does_not_fit(
    repository: Path,
) -> None:
    assert config.main(["--check"]) == 0
    write_record(repository, {**RECORD, "items": []})
    with pytest.raises(SystemExit, match="not in the record"):
        config.main(["--check"])


def test_snapshot_check_exits_one_on_a_record_that_does_not_fit(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert snapshot.main(["--check"]) == 0
    assert "each run of the deploy pipeline records" in (
        capsys.readouterr().out
    )
    write_record(repository, {**RECORD, "items": []})
    assert snapshot.main(["--check"]) == 1
    write_record(repository)
    assert snapshot.main(["--check"]) == 0
    assert (
        "every item of fabric-workspace is recorded" in capsys.readouterr().out
    )


def test_snapshot_writes_the_record_of_dev_without_printing_ids(
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_A)
    monkeypatch.setenv("FAB_CLIENT_ID", "client")
    monkeypatch.setenv("FAB_CLIENT_SECRET", "secret")
    asked: list[tuple[str, str]] = []

    def snapshot_workspace(name: str, path: str) -> dict[str, Any]:
        asked.append((name, path))
        return RECORD

    monkeypatch.setattr(pf, "snapshot_workspace", snapshot_workspace)
    monkeypatch.setattr(pf, "set_auth_provider", lambda provider: None)

    assert snapshot.main([]) == 0
    assert asked == [("Sales-DEV", str(repository / "fabric-workspace"))]
    text = (repository / config.IDS_NAME).read_text(encoding="utf-8")
    assert json.loads(text) == RECORD
    assert text.endswith("\n")
    out = capsys.readouterr().out
    assert "1 item(s) of dev" in out and DEV not in out

    # Run again, the same record is left as it is.
    assert snapshot.main([]) == 0
    assert "as recorded" in capsys.readouterr().out


def test_snapshot_with_the_credentials_of_another_tenant_stops(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_B)
    monkeypatch.setenv("FAB_CLIENT_ID", "client")
    monkeypatch.setenv("FAB_CLIENT_SECRET", "secret")
    monkeypatch.setattr(
        pf, "snapshot_workspace", lambda *a: pytest.fail("called Fabric")
    )
    with pytest.raises(SystemExit, match="another tenant"):
        snapshot.main([])


def test_a_local_deploy_to_another_tenant_asks_for_the_credentials_of_dev(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("GITHUB_ACTIONS", "TF_BUILD"):
        monkeypatch.delenv(name, raising=False)
    # No credential is set: the record is made before they are read.
    with pytest.raises(SystemExit, match="credentials of dev in .env.dev"):
        workspace.main(["--environment", "client-b", "--plan"])


def test_a_pipeline_deploy_without_the_record_tells_of_the_record_job(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(SystemExit, match="record job"):
        workspace.main(["--environment", "client-b", "--plan"])


def test_a_local_deploy_records_dev_with_the_credentials_of_dev(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repository / ".env.dev").write_text(
        f"FAB_TENANT_ID={TENANT_A}\nFAB_CLIENT_ID=dev-client\n"
        "FAB_CLIENT_SECRET=dev-secret\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_B)
    monkeypatch.setenv("FAB_CLIENT_ID", "client")
    monkeypatch.setenv("FAB_CLIENT_SECRET", "secret")
    monkeypatch.setattr(pf, "set_auth_provider", lambda provider: None)
    seen: list[tuple[str, str]] = []

    def snapshot_workspace(name: str, path: str) -> dict[str, Any]:
        seen.append((name, os.environ["FAB_CLIENT_ID"]))
        return RECORD

    monkeypatch.setattr(pf, "snapshot_workspace", snapshot_workspace)
    record = snapshot.load_record(config.git_environment())
    assert record == RECORD
    assert seen == [("Sales-DEV", "dev-client")]
    # The credentials of the run are back, and no record is written.
    assert os.environ["FAB_CLIENT_ID"] == "client"
    assert not (repository / config.IDS_NAME).exists()


class Stop(Exception):
    """Ends the run once the map is made."""


def test_a_deploy_to_another_tenant_maps_from_the_record(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_record(repository)
    # The run leaves out the files Git ignores.
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_B)
    monkeypatch.setenv("FAB_CLIENT_ID", "client")
    monkeypatch.setenv("FAB_CLIENT_SECRET", "secret")
    monkeypatch.setattr(pf, "set_auth_provider", lambda provider: None)
    resolved: list[str] = []

    def resolve_workspace(name: str) -> str:
        resolved.append(name)
        return CLIENT

    monkeypatch.setattr(pf, "resolve_workspace", resolve_workspace)
    monkeypatch.setattr(pf, "list_items", lambda *a, **k: [])
    monkeypatch.setattr(
        pf, "get_workspace", lambda *a, **k: {"capacityId": "capacity"}
    )
    mapped: list[tuple[Any, str]] = []

    def from_snapshot(record: Any, target: str, path: Any) -> None:
        mapped.append((record, target))
        raise Stop

    monkeypatch.setattr(pf.WorkspaceIdMap, "from_snapshot", from_snapshot)
    monkeypatch.setattr(
        pf.WorkspaceIdMap, "load", lambda *a: pytest.fail("read dev")
    )

    with pytest.raises(Stop):
        workspace.main(["--environment", "client-b", "--plan"])

    # The workspace of dev, in tenant A, is never looked up.
    assert resolved == ["Sales"]
    assert mapped == [(RECORD, CLIENT)]


def test_without_items_the_check_says_there_is_nothing_to_record(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Before dev commits an item: no record is needed, and none is
    # claimed to hold every item.
    for platform in (repository / "fabric-workspace").rglob(".platform"):
        platform.unlink()
    checks, _ = check_repository(repository)
    (record,) = [c for c in checks if c.name == config.IDS_NAME]
    assert record.status == "pass"
    assert "nothing to record" in record.detail
    assert "every item recorded" not in record.detail

    assert snapshot.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "nothing to record" in out
    assert "every item of fabric-workspace is recorded" not in out


def test_with_a_complete_record_the_check_says_every_item(
    repository: Path,
) -> None:
    write_record(repository)
    checks, _ = check_repository(repository)
    (record,) = [c for c in checks if c.name == config.IDS_NAME]
    assert (record.status, record.detail) == ("pass", "every item recorded")
