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
    record_from,
    waves,
)
from pyfabricops.cicd.resolve import Target, publish
from pyfabricops.cicd.scaffold import (
    azure_list,
    azure_record,
    github_waves,
    main,
    template,
)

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
    azure.write_text(
        azure_record(
            azure_list(template("azure/deploy.yml"), entries),
            record_from(environments),
        )
    )


def test_the_github_workflow_has_a_job_per_later_wave(folder: Path) -> None:
    write_pipelines(folder, CONFIG)
    workflow = yaml.safe_load(
        (folder / ".github" / "workflows" / "deploy.yml").read_text()
    )
    jobs = workflow["jobs"]
    assert list(jobs) == [
        "resolve",
        "record",
        "deploy",
        "deploy-wave-2",
        "deploy-wave-3",
    ]
    outputs = jobs["resolve"]["outputs"]
    assert outputs["matrix_3"] == "${{ steps.plan.outputs.matrix_3 }}"
    assert outputs["any_2"] == "${{ steps.plan.outputs.any_2 }}"
    third = jobs["deploy-wave-3"]
    assert third["needs"] == ["resolve", "record", "deploy", "deploy-wave-2"]
    assert third["name"] == "Deploy ${{ matrix.environment }} (wave 3)"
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
        "record": False,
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


# The record of the IDs of dev, made in the run ------------------------------

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"

ACROSS = f"""
environments:
  dev: {{ workspace: d, branch: develop, gitConnected: true, tenant: {TENANT_A} }}
  prod: {{ workspace: p, branch: main, tenant: {TENANT_A} }}
  client-b: {{ workspace: b, branch: main, tenant: {TENANT_B}, wave: 2 }}
"""


def test_a_run_records_the_ids_for_the_workspace_of_another_tenant(
    folder: Path,
) -> None:
    environments = parse(ACROSS)
    targets, source = resolve.with_record(
        [
            Target("prod", True, (), 1),
            Target("client-b", True, (), 2),
        ],
        environments,
    )
    assert source == "dev"
    assert {t.environment: t.record for t in targets} == {
        "prod": False,
        "client-b": True,
    }


def test_a_run_of_the_apps_alone_records_nothing(folder: Path) -> None:
    targets, source = resolve.with_record(
        [Target("client-b", False, ("sales",), 2)], parse(ACROSS)
    )
    assert source is None
    assert not targets[0].record


def test_a_committed_record_is_used_instead(folder: Path) -> None:
    (folder / config.IDS_NAME).write_text("{}")
    targets, source = resolve.with_record(
        [Target("client-b", True, (), 2)], parse(ACROSS)
    )
    assert source is None
    assert not targets[0].record


def test_within_one_tenant_no_run_records(folder: Path) -> None:
    targets, source = resolve.with_record(
        [Target("prod", True, (), 1)], parse(CONFIG)
    )
    assert source is None and not targets[0].record


def test_the_plan_tells_the_pipeline_to_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("TF_BUILD", "True")
    publish(
        [Target("client-b", True, (), 2, record=True)],
        ["prod", "client-b"],
        [2],
        "dev",
    )
    written = dict(
        line.split("=", 1) for line in output.read_text().splitlines()
    )
    assert (written["record"], written["source"]) == ("true", "dev")
    (row,) = json.loads(written["matrix_2"])["include"]
    assert row["record"] is True
    out = capsys.readouterr().out
    assert "variable=record;isOutput=true]true" in out
    assert "variable=client_b_record;isOutput=true]true" in out
    assert "variable=prod_record;isOutput=true]false" in out


def test_the_github_record_job_hands_the_record_over() -> None:
    jobs = yaml.safe_load(template("github/deploy.yml"))["jobs"]
    record = jobs["record"]
    assert record["if"] == "needs.resolve.outputs.record == 'true'"
    assert record["environment"] == "${{ needs.resolve.outputs.source }}"
    runs = [s.get("run", "") for s in record["steps"]]
    assert "pyfabricops snapshot" in runs
    upload = next(
        s for s in record["steps"] if "upload-artifact" in s.get("uses", "")
    )
    assert upload["with"]["path"] == config.IDS_NAME
    deploy = jobs["deploy"]
    assert deploy["name"] == "Deploy ${{ matrix.environment }}"
    assert deploy["needs"] == ["resolve", "record"]
    assert "!contains(needs.*.result, 'failure')" in deploy["if"]
    names = [s.get("uses", s.get("name", "")) for s in deploy["steps"]]
    download = next(
        i
        for i, s in enumerate(deploy["steps"])
        if "download-artifact" in s.get("uses", "")
    )
    assert deploy["steps"][download]["if"] == "matrix.record"
    assert download < names.index("Deploy the workspace")


def test_the_azure_record_stage_is_for_the_environment_connected_to_git(
    folder: Path,
) -> None:
    write_pipelines(folder, ACROSS)
    text = (folder / "azure-pipelines" / "deploy.yml").read_text()
    recorded = next(
        p["default"]
        for p in yaml.safe_load(text)["parameters"]
        if p["name"] == "recordFrom"
    )
    assert recorded == "dev"
    assert "Plan.Plan.record" in text
    assert "group: fabric-${{ parameters.recordFrom }}" in text
    assert "artifact: fabric-workspace-ids" in text
    assert "_record'] ]" in text
    assert azure_pipelines_mismatch(parse(ACROSS)) is None


def test_within_one_tenant_the_azure_pipeline_records_from_nothing(
    folder: Path,
) -> None:
    write_pipelines(folder, CONFIG)
    parameters = yaml.safe_load(
        (folder / "azure-pipelines" / "deploy.yml").read_text()
    )["parameters"]
    assert (
        next(p["default"] for p in parameters if p["name"] == "recordFrom")
        == ""
    )


def test_a_tenant_added_after_cicd_init_is_told(folder: Path) -> None:
    write_pipelines(folder, ACROSS.replace(TENANT_B, TENANT_A))
    problem = azure_pipelines_mismatch(parse(ACROSS))
    assert problem is not None
    assert "recordFrom" in problem and "cicd-init" in problem
