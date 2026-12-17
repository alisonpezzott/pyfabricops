"""Tests of the check that the Azure DevOps pipeline fits environments.yml."""

from __future__ import annotations

from pathlib import Path

from pyfabricops.cicd.config import (
    azure_pipelines_mismatch,
    parse,
    read_all,
    set_root,
)

CONFIG = """
environments:
  dev: { workspace: d, branch: develop, gitConnected: true }
  prod: { workspace: p, branch: main }
  sandbox: { workspace: s }
"""

PIPELINE = """
parameters:
  - name: environments
    type: object
    default: [{listed}]
"""


def pipeline(folder: Path, listed: str) -> Path:
    """A deploy.yml of Azure DevOps that lists these environments."""
    file = folder / "azure-pipelines" / "deploy.yml"
    file.parent.mkdir()
    file.write_text(PIPELINE.format(listed=listed), encoding="utf-8")
    return file


def test_the_pipeline_of_the_repository_is_found_from_its_root(
    tmp_path: Path,
) -> None:
    (tmp_path / "environments.yml").write_text(CONFIG, encoding="utf-8")
    pipeline(tmp_path, "dev, prod")
    set_root(tmp_path)
    try:
        assert azure_pipelines_mismatch(read_all()) is None
    finally:
        set_root(None)


def test_an_environment_with_a_branch_must_be_listed(tmp_path: Path) -> None:
    file = pipeline(tmp_path, "dev")
    problem = azure_pipelines_mismatch(parse(CONFIG), file)
    assert problem is not None
    assert "dev, prod" in problem


def test_an_environment_without_a_branch_needs_no_entry(
    tmp_path: Path,
) -> None:
    file = pipeline(tmp_path, "dev, prod")
    assert azure_pipelines_mismatch(parse(CONFIG), file) is None


def test_a_repository_without_azure_pipelines_has_nothing_to_match(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "azure-pipelines" / "deploy.yml"
    assert azure_pipelines_mismatch(parse(CONFIG), missing) is None


def test_the_npm_cache_key_finds_the_lock_file_of_each_app() -> None:
    # Cache@2 lists the files of a pattern recursively only when it holds
    # **: with apps/*/package-lock.json it reads apps/ alone and finds no
    # lock file, which fails the step of every repository with an app.
    import pyfabricops.cicd

    templates = Path(pyfabricops.cicd.__file__).parent / "templates" / "azure"
    for name in ("ci.yml", "deploy.yml"):
        text = (templates / name).read_text(encoding="utf-8")
        assert "apps/**/package-lock.json" in text
        assert "apps/*/package-lock.json" not in text
