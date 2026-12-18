"""Tests of the pyfabricops command and of how it finds the repository."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from pyfabricops.cicd import config
from pyfabricops.cicd.cli import COMMANDS, main

CONFIG = """
environments:
  dev: { workspace: d, branch: develop, gitConnected: true }
  prod: { workspace: p, branch: main }
"""


@pytest.fixture
def repository(tmp_path: Path) -> Iterator[Path]:
    """A repository with an environments.yml, and the root found again."""
    (tmp_path / "environments.yml").write_text(CONFIG, encoding="utf-8")
    yield tmp_path
    config.set_root(None)


def test_the_root_is_the_nearest_folder_with_environments_yml(
    repository: Path,
) -> None:
    deep = repository / "fabric-workspace" / "Sales.SemanticModel"
    deep.mkdir(parents=True)
    assert config.find_root(deep) == repository.resolve()


def test_without_environments_yml_the_root_is_where_it_starts(
    tmp_path: Path,
) -> None:
    assert config.find_root(tmp_path) == tmp_path.resolve()


def test_the_root_follows_the_current_folder(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(repository)
    assert config.root() == repository.resolve()
    assert config.source_folder() == repository.resolve() / "fabric-workspace"


def test_a_missing_environments_yml_names_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="--root"):
        config.read_all()


def test_root_option_reads_that_repository(
    repository: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
    code = main(["--root", str(repository), "environments", "--names"])
    assert code == 0
    assert capsys.readouterr().out.split() == ["dev", "prod"]


def test_environments_of_a_branch(
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(repository)
    assert main(["environments", "--branch", "refs/heads/main"]) == 0
    assert capsys.readouterr().out.split() == ["prod"]


def test_each_command_names_itself_in_its_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for command in COMMANDS:
        with pytest.raises(SystemExit) as raised:
            main([command, "--help"])
        assert raised.value.code == 0
        assert f"usage: pyfabricops {command}" in capsys.readouterr().out


def test_an_unknown_command_is_refused() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["publish"])
    assert raised.value.code == 2


def test_a_refused_token_ends_the_command_in_a_line(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pyfabricops as pf
    from pyfabricops.cicd import resolve

    app = "33333333-3333-3333-3333-333333333333"

    def refuse(*args: object, **kwargs: object) -> int:
        raise pf.AuthenticationError(
            'Token request failed: 401 - {"error_description":"AADSTS7000215:'
            f" Invalid client secret for app '{app}'. Trace ID: x\"}}"
        )

    monkeypatch.setattr(resolve, "main", refuse)
    with pytest.raises(SystemExit) as stop:
        main(["--root", str(repository), "resolve"])
    message = str(stop.value.code)
    assert "AADSTS7000215" in message and app not in message
    assert stop.value.__cause__ is None and stop.value.__suppress_context__
