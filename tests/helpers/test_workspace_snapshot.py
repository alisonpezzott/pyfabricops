"""Tests for the record of a source workspace, and the map made from it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from pyfabricops.helpers.workspace_ids import (
    SNAPSHOT_VERSION,
    WorkspaceIdMap,
    snapshot_problems,
    snapshot_workspace,
)
from pyfabricops.utils.exceptions import ConfigurationError

_MODULE = "pyfabricops.helpers.workspace_ids"

SOURCE = "00000000-0000-4000-8000-0000000000a1"
TARGET = "00000000-0000-4000-8000-0000000000b1"
LAKEHOUSE = "00000000-0000-4000-8000-0000000000a2"
LAKEHOUSE_LOGICAL = "00000000-0000-4000-8000-0000000000a3"
NOTEBOOK = "00000000-0000-4000-8000-0000000000a4"
TARGET_LAKEHOUSE = "00000000-0000-4000-8000-0000000000b2"
DEV_SQL = "dev-host.datawarehouse.fabric.microsoft.com"
PRD_SQL = "prd-host.datawarehouse.fabric.microsoft.com"


def write(path: Path, text: str) -> Path:
    """Write a file, with its folders."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def platform(folder: Path, name: str, logical_id: str) -> None:
    """The .platform of an item folder such as bronze.Lakehouse."""
    write(
        folder / ".platform",
        json.dumps(
            {
                "metadata": {"type": folder.suffix[1:], "displayName": name},
                "config": {"logicalId": logical_id},
            }
        ),
    )


def record(**changes: Any) -> dict[str, Any]:
    """A record of the source: a lakehouse and a notebook."""
    snapshot: dict[str, Any] = {
        "version": SNAPSHOT_VERSION,
        "workspace": SOURCE,
        "items": [
            {
                "type": "Lakehouse",
                "displayName": "bronze",
                "id": LAKEHOUSE,
                "logicalId": LAKEHOUSE_LOGICAL,
                "endpoints": [DEV_SQL],
            },
            {"type": "Notebook", "displayName": "load", "id": NOTEBOOK},
        ],
    }
    snapshot.update(changes)
    return snapshot


class TestSnapshotWorkspace:
    def test_it_records_items_logical_ids_and_endpoints(
        self, tmp_path: Path
    ) -> None:
        platform(tmp_path / "bronze.Lakehouse", "bronze", LAKEHOUSE_LOGICAL)
        listed = [
            {"type": "Notebook", "displayName": "load", "id": NOTEBOOK},
            {
                "type": "Lakehouse",
                "displayName": "bronze",
                "id": LAKEHOUSE.upper(),
            },
        ]
        with (
            patch(
                f"{_MODULE}._require_workspace", return_value=SOURCE.upper()
            ),
            patch(f"{_MODULE}._list_workspace", return_value=listed),
            patch(
                f"{_MODULE}._fetch_endpoints", return_value=(DEV_SQL,)
            ) as fetch,
        ):
            snapshot = snapshot_workspace("Sales-DEV", tmp_path)

        assert snapshot == record()
        # Only the items whose endpoints others hold are read.
        assert fetch.call_count == 1

    def test_it_reads_no_logical_id_without_a_folder(self) -> None:
        with (
            patch(f"{_MODULE}._require_workspace", return_value=SOURCE),
            patch(
                f"{_MODULE}._list_workspace",
                return_value=[
                    {"type": "Notebook", "displayName": "load", "id": NOTEBOOK}
                ],
            ),
        ):
            snapshot = snapshot_workspace("Sales-DEV")
        assert snapshot["items"] == [
            {"type": "Notebook", "displayName": "load", "id": NOTEBOOK}
        ]


class TestFromSnapshot:
    def test_it_translates_without_reading_the_source(
        self, tmp_path: Path
    ) -> None:
        notebook = write(
            tmp_path / "load.Notebook" / "notebook-content.py",
            f'# META "default_lakehouse": "{LAKEHOUSE}",\n'
            f'# META "default_lakehouse_workspace_id": "{SOURCE}"\n'
            f'# server = "{DEV_SQL}"\n',
        )
        target_items = [
            {
                "type": "Lakehouse",
                "displayName": "bronze",
                "id": TARGET_LAKEHOUSE,
            }
        ]
        with (
            patch(f"{_MODULE}._require_workspace", return_value=TARGET) as req,
            patch(
                f"{_MODULE}._list_workspace", return_value=target_items
            ) as listed,
            patch(
                f"{_MODULE}._fetch_endpoints", return_value=(PRD_SQL,)
            ) as fetch,
        ):
            ids = WorkspaceIdMap.from_snapshot(record(), "Sales-CLIENT")
            ids.translate(tmp_path)

        # The target alone is resolved, listed and read.
        req.assert_called_once_with("Sales-CLIENT")
        listed.assert_called_once_with(TARGET)
        assert [c.args[0] for c in fetch.call_args_list] == [TARGET]
        text = notebook.read_text(encoding="utf-8")
        assert TARGET_LAKEHOUSE in text and TARGET in text and PRD_SQL in text
        assert LAKEHOUSE not in text and SOURCE not in text
        assert DEV_SQL not in text

    def test_the_notebook_the_target_lacks_is_missing(self) -> None:
        with (
            patch(f"{_MODULE}._require_workspace", return_value=TARGET),
            patch(f"{_MODULE}._list_workspace", return_value=[]),
        ):
            ids = WorkspaceIdMap.from_snapshot(record(), "Sales-CLIENT")
        assert ids.missing[NOTEBOOK] == ("Notebook", "load")

    @pytest.mark.parametrize(
        "snapshot",
        [
            [],
            record(version=99),
            record(workspace="Sales-DEV"),
            record(items=[{"type": "Notebook"}]),
        ],
    )
    def test_a_record_of_another_shape_is_refused(self, snapshot: Any) -> None:
        with (
            patch(f"{_MODULE}._require_workspace") as req,
            pytest.raises(ConfigurationError),
        ):
            WorkspaceIdMap.from_snapshot(snapshot, "Sales-CLIENT")
        req.assert_not_called()


class TestSnapshotProblems:
    def test_a_record_that_has_every_item_fits(self, tmp_path: Path) -> None:
        platform(tmp_path / "bronze.Lakehouse", "bronze", LAKEHOUSE_LOGICAL)
        platform(tmp_path / "load.Notebook", "load", NOTEBOOK)
        assert snapshot_problems(record(), tmp_path) == []

    def test_an_item_made_since_the_record_is_named(
        self, tmp_path: Path
    ) -> None:
        platform(tmp_path / "gold.Lakehouse", "gold", LAKEHOUSE_LOGICAL)
        assert snapshot_problems(record(), tmp_path) == [
            "gold.Lakehouse: not in the record of the workspace."
        ]

    def test_an_item_made_again_since_the_record_is_named(
        self, tmp_path: Path
    ) -> None:
        platform(tmp_path / "bronze.Lakehouse", "bronze", NOTEBOOK)
        assert snapshot_problems(record(), tmp_path) == [
            "bronze.Lakehouse: made again in the workspace since the record."
        ]

    def test_a_record_of_another_shape_is_one_problem(
        self, tmp_path: Path
    ) -> None:
        (problem,) = snapshot_problems({"version": 1}, tmp_path)
        assert "workspace ID" in problem
