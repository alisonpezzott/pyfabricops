"""Tests of export_apps.py: what it writes into the repository."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from pyfabricops.cicd.export_apps import app_folders, changes, files


def platform(name: str) -> str:
    return json.dumps(
        {"metadata": {"type": "AppBackend", "displayName": name}}
    )


def test_the_folder_of_an_app_is_found_by_its_platform(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "apps" / "Order Risk.AppBackend"
    folder.mkdir(parents=True)
    (folder / ".platform").write_text(platform("order-risk"), "utf-8")

    assert app_folders(tmp_path) == {"order-risk": folder}


def test_only_what_differs_is_written_and_the_platform_stays(
    tmp_path: Path,
) -> None:
    (tmp_path / ".platform").write_text("ours", "utf-8")
    (tmp_path / "rayfin.yml").write_bytes(b"same")
    (tmp_path / "old.txt").write_bytes(b"gone")
    wanted = {
        ".platform": b"theirs",
        "rayfin.yml": b"same",
        "frontend/static-app.zip": b"new",
    }

    write, stale = changes(tmp_path, wanted)

    assert write == {"frontend/static-app.zip": b"new"}
    assert stale == [tmp_path / "old.txt"]


def test_a_new_app_gets_its_platform(tmp_path: Path) -> None:
    write, stale = changes(tmp_path / "new.AppBackend", {".platform": b"p"})

    assert write == {".platform": b"p"} and stale == []


def test_the_files_of_a_definition_are_decoded() -> None:
    payload = base64.b64encode(b"services: {}").decode()
    definition = {"parts": [{"path": "rayfin.yml", "payload": payload}]}

    assert files(definition) == {"rayfin.yml": b"services: {}"}
