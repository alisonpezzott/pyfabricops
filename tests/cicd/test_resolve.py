"""Tests of resolve.py: what a run deploys to each environment."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyfabricops.cicd import config
from pyfabricops.cicd.config import Environment, parse
from pyfabricops.cicd.resolve import Changes, Target, plan

CONFIG = """
apps:
  sales: { item: Sales App }
  hr: { item: HR App }
environments:
  prod:
    workspace: ws-prod
    branch: main
    apps:
      sales: { semanticModels: { sales: Sales } }
      hr: {}
  prod-b:
    workspace: ws-b
    branch: main
"""


@pytest.fixture(autouse=True)
def apps_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """apps/ in a temporary folder, with the sales and hr apps in it."""
    monkeypatch.setattr(config, "apps_folder", lambda: tmp_path)
    for name in ("sales", "hr"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "package.json").write_text("{}")
    return tmp_path


def current() -> list[Environment]:
    return parse(CONFIG)


def run(
    paths: set[str] | None,
    before: list[Environment] | None = None,
    *,
    components: str = "all",
    items: bool = True,
) -> dict[str, Target]:
    found = Changes(None if paths is None else frozenset(paths), before)
    targets = plan(current(), found, components, "main", items)
    return {t.environment: t for t in targets}


def test_an_unknown_base_deploys_everything() -> None:
    targets = run(None)
    assert targets["prod"] == Target("prod", True, ("sales", "hr"))
    assert targets["prod-b"] == Target("prod-b", True, ())


def test_a_change_to_the_workspace_installs_no_app() -> None:
    targets = run({"fabric-workspace/Sales.Report/definition.pbir"})
    assert targets["prod"] == Target("prod", True, ())
    assert targets["prod-b"] == Target("prod-b", True, ())


def test_a_change_to_an_app_deploys_that_app_only() -> None:
    targets = run({"apps/sales/src/App.tsx"})
    assert targets == {"prod": Target("prod", False, ("sales",))}


def test_a_change_to_a_shared_script_deploys_everything() -> None:
    assert run({"uv.lock"}) == run(None)


def test_nothing_changed_deploys_nothing() -> None:
    assert run({"README.md"}) == {}


def test_a_repository_without_items_deploys_no_workspace() -> None:
    targets = run(None, items=False)
    assert targets == {"prod": Target("prod", False, ("sales", "hr"))}


def test_an_app_without_package_json_is_skipped(apps_folder: Path) -> None:
    (apps_folder / "hr" / "package.json").unlink()
    targets = run({"apps/hr/src/App.tsx", "apps/sales/x.ts"})
    assert targets == {"prod": Target("prod", False, ("sales",))}


def test_a_changed_entry_deploys_only_what_it_changed() -> None:
    before = parse(CONFIG.replace("sales: Sales }", "sales: Old }"))
    targets = run({"environments.yml"}, before)
    assert targets == {"prod": Target("prod", False, ("sales",))}


def test_a_changed_parameter_deploys_the_workspace_only() -> None:
    before = parse(CONFIG.replace("workspace: ws-b", "workspace: ws-old"))
    targets = run({"environments.yml"}, before)
    assert targets == {"prod-b": Target("prod-b", True, ())}


def test_a_new_environment_of_the_branch_deploys_everything() -> None:
    before = parse(CONFIG.replace("branch: main\n", "branch: other\n", 1))
    targets = run({"environments.yml"}, before)
    assert targets["prod"] == Target("prod", True, ("sales", "hr"))
    assert "prod-b" not in targets


def test_a_manual_run_deploys_the_components_asked_for() -> None:
    assert run(None, components="workspace") == {
        "prod": Target("prod", True, ()),
        "prod-b": Target("prod-b", True, ()),
    }
    assert run(None, components="apps") == {
        "prod": Target("prod", False, ("sales", "hr"))
    }
