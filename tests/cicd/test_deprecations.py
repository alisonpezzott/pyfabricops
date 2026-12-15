"""Tests of what the pyfabricops command replaces."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyfabricops import create_support_files


def test_create_support_files_warns_that_it_goes_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.warns(DeprecationWarning, match="0.15.0"):
        create_support_files()
    assert (tmp_path / "branches.json").is_file()
