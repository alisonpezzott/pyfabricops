"""Tests of waves: environments of a branch deployed one wave after another."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from pyfabricops.cicd import config, resolve
from pyfabricops.cicd.config import (
    after,
    azure_pipelines_mismatch,
    github_pipeline_mismatch,
    parse,
    waves,
)
from pyfabricops.cicd.resolve import Target, publish
from pyfabricops.cicd.scaffold import azure_list, github_waves, main, template

CONFIG = """
environments:
  dev: { workspace: d, branch: develop, gitConnected: true }
  prod: { workspace: p, branch: main }
  client-a: { workspace: a, branch: main, wave: 2 }
  client-b: { workspace: b, branch: main, wave: 3 }
  sandbox: { workspace: s, wave: 5 }
"""


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """An empty folder, the current one, as the repository."""
    monkeypatch.chdir(tmp_path)
    config.set_root(None)
    yield tmp_path
    config.set_root(None)


def test_an_environment_without_a_wave_is_of_the_first() -> None:
    found = {e.name: e for e in parse(CONFIG)}
    assert found["prod"].wave == 1
    assert found["client-b"].wave == 3


@pytest.mark.parametrize("wave", ["0", "-1", "two", "true", "1.5"])
def test_a_wave_is_a_whole_number_from_one(wave: str) -> None:
    text = f"environments:\n  prod: {{ workspace: p, wave: {wave} }}\n"
    with pytest.raises(SystemExit, match="wave is not a whole number"):
        parse(text)


def test_an_environment_waits_for_those_of_a_lower_wave() -> None:
    environments = parse(CONFIG)
    found = {e.name: e for e in environments}
    # sandbox has no branch: no pipeline deploys it, so no one waits for it
    # and it has no wave of the pipelines.
    assert waves(environments) == [1, 2, 3]
    assert after(found["prod"], environments) == []
    assert after(found["client-a"], environments) == ["dev", "prod"]
    assert after(found["client-b"], environments) == [
        "client-a",
        "dev",
        "prod",
    ]


def write_pipelines(folder: Path, text: str) -> None:
    """The deploy pipelines cicd-init writes for environments.yml."""
    environments = parse(text)
    later = [w for w in waves(environments) if w > 1]
    entries = [
        (e.name, after(e, environments)) for e in environments if e.branches
    ]
    github = folder / ".github" / "workflows" / "deploy.yml"
    github.parent.mkdir(parents=True)
    github.write_text(github_waves(template("github/deploy.yml"), later))
    azure = folder / "azure-pipelines" / "deploy.yml"
    azure.parent.mkdir()
    azure.write_text(azure_list(template("azure/deploy.yml"), entries))


def test_the_github_workflow_has_a_job_per_later_wave(folder: Path) -> None:
    write_pipelines(folder, CONFIG)
    workflow = yaml.safe_load(
        (folder / ".github" / "workflows" / "deploy.yml").read_text()
    )
    jobs = workflow["jobs"]
    assert list(jobs) == [
        "resolve",
        "deploy",
        "deploy-wave-2",
        "deploy-wave-3",
    ]
    outputs = jobs["resolve"]["outputs"]
    assert outputs["matrix_3"] == "${{ steps.plan.outputs.matrix_3 }}"
    assert outputs["any_2"] == "${{ steps.plan.outputs.any_2 }}"
    third = jobs["deploy-wave-3"]
    assert third["needs"] == ["resolve", "deploy", "deploy-wave-2"]
    assert "!cancelled()" in third["if"]
    assert "!contains(needs.*.result, 'failure')" in third["if"]
    assert "any_3 == 'true'" in third["if"]
    assert "outputs.matrix_3" in third["strategy"]["matrix"]
    # Every wave deploys the same way, in the GitHub environment of a row.
    assert third["steps"] == jobs["deploy"]["steps"]
    assert third["environment"] == "${{ matrix.environment }}"
    assert github_pipeline_mismatch(parse(CONFIG)) is None


def test_without_waves_the_github_workflow_is_the_template() -> None:
    text = template("github/deploy.yml")
    assert github_waves(text, []) == text


def test_the_azure_stages_wait_for_the_earlier_waves(folder: Path) -> None:
    write_pipelines(folder, CONFIG)
    text = (folder / "azure-pipelines" / "deploy.yml").read_text()
    listed = next(
        p["default"]
        for p in yaml.safe_load(text)["parameters"]
        if p["name"] == "environments"
    )
    assert listed == [
        {"name": "client-a", "after": ["dev", "prod"]},
        {"name": "client-b", "after": ["client-a", "dev", "prod"]},
        {"name": "dev", "after": []},
        {"name": "prod", "after": []},
    ]
    assert "${{ each before in environment.after }}" in text
    assert "not(failed())" in text
    assert azure_pipelines_mismatch(parse(CONFIG)) is None


def test_a_pipeline_of_other_waves_is_told(folder: Path) -> None:
    write_pipelines(folder, CONFIG.replace("wave: 3", "wave: 2"))
    environments = parse(CONFIG)
    github = github_pipeline_mismatch(environments)
    azure = azure_pipelines_mismatch(environments)
    assert github is not None and "cicd-init" in github
    assert azure is not None and "waves" in azure


def test_an_azure_list_of_names_is_still_read(folder: Path) -> None:
    # As cicd-init wrote it before waves.
    pipeline = folder / "azure-pipelines" / "deploy.yml"
    pipeline.parent.mkdir()
    pipeline.write_text(
        "parameters:\n  - name: environments\n    default: [dev, prod]\n"
    )
    text = CONFIG.split("  client-a")[0]
    assert azure_pipelines_mismatch(parse(text)) is None


def test_cicd_init_writes_the_waves(folder: Path) -> None:
    answers = folder.parent / "answers-waves.yml"
    answers.write_text(
        "init: { platform: github, apps: false }\n" + CONFIG.strip() + "\n"
    )
    assert main(["--answers", str(answers), "--yes", "--offline"]) == 0
    assert config.main(["--check"]) == 0
    jobs = yaml.safe_load(
        (folder / ".github" / "workflows" / "deploy.yml").read_text()
    )["jobs"]
    assert "deploy-wave-3" in jobs


def test_each_wave_gets_a_matrix_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("TF_BUILD", raising=False)
    publish(
        [
            Target("prod", True, (), 1),
            Target("client-b", True, ("sales",), 3),
        ],
        ["prod", "client-a", "client-b"],
        [2, 3],
    )
    written = dict(
        line.split("=", 1) for line in output.read_text().splitlines()
    )
    assert json.loads(written["matrix"])["include"][0]["environment"] == "prod"
    assert written["any"] == "true"
    assert json.loads(written["matrix_2"]) == {"include": []}
    assert written["any_2"] == "false"
    (row,) = json.loads(written["matrix_3"])["include"]
    assert row == {
        "environment": "client-b",
        "workspace": True,
        "apps": "sales",
    }


def test_the_plan_gives_each_target_its_wave() -> None:
    found = parse(CONFIG)
    main_branch = [e for e in found if e.deploys("main")]
    targets = resolve.plan(
        main_branch, resolve.Changes(None, None), "all", "main", True
    )
    assert {t.environment: t.wave for t in targets} == {
        "client-a": 2,
        "client-b": 3,
        "prod": 1,
    }


def test_the_record_of_ids_deploys_the_workspace() -> None:
    assert config.IDS_NAME in resolve.WORKSPACE_PATHS
