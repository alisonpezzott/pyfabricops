"""Tests of check.py: what pyfabricops cicd-check finds."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pyfabricops.cicd import check, config
from pyfabricops.cicd import scaffold as init
from pyfabricops.cicd.check import Check, check_environment, check_repository
from pyfabricops.cicd.config import parse

TENANT = "11111111-2222-3333-4444-555555555555"
ANSWERS = f"""
init: {{ platform: github }}
environments:
  dev: {{ workspace: Sales-DEV, branch: develop, gitConnected: true }}
  prod: {{ workspace: Sales-PRD, branch: main, tenant: {TENANT} }}
"""


@pytest.fixture
def repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """A repository written by cicd-init, the current folder."""
    folder = tmp_path / "repo"
    folder.mkdir()
    answers = tmp_path / "answers.yml"
    answers.write_text(ANSWERS, encoding="utf-8")
    monkeypatch.chdir(folder)
    config.set_root(None)
    init.main(["--answers", str(answers), "--yes", "--offline"])
    yield folder
    config.set_root(None)


def statuses(checks: list[Check]) -> dict[str, str]:
    """The status of each check, by name."""
    return {c.name: c.status for c in checks}


def test_a_fresh_repository_passes_offline(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check.main(["--offline"]) == 0
    assert "All good." in capsys.readouterr().out


def test_placeholders_fail(repository: Path) -> None:
    file = repository / "environments.yml"
    file.write_text(
        file.read_text("utf-8").replace("Sales-PRD", "workspace-name-or-id"),
        encoding="utf-8",
    )
    checks, _ = check_repository(repository)
    assert statuses(checks)["environments.yml"] == "fail"


def test_pipelines_of_another_version_warn(repository: Path) -> None:
    deploy = repository / ".github" / "workflows" / "deploy.yml"
    text = deploy.read_text("utf-8").split("\n", 1)[1]
    deploy.write_text(
        "# Written by pyfabricops cicd-init 0.0.1: run it again.\n" + text,
        encoding="utf-8",
    )
    checks, _ = check_repository(repository)
    found = next(c for c in checks if c.name == ".github/workflows/deploy.yml")
    assert found.status == "warn"
    assert "0.0.1" in found.detail


def test_requirements_without_pyfabricops_fail(repository: Path) -> None:
    (repository / "requirements.txt").write_text("pytest\n", "utf-8")
    checks, _ = check_repository(repository)
    assert statuses(checks)["requirements.txt"] == "fail"


def test_a_gitignore_that_lets_credentials_in_fails(repository: Path) -> None:
    (repository / ".gitignore").write_text("node_modules/\n", "utf-8")
    assert check.main(["--offline"]) == 1


def test_an_azure_pipeline_that_lacks_an_environment_fails(
    repository: Path,
) -> None:
    pipeline = repository / "azure-pipelines" / "deploy.yml"
    pipeline.parent.mkdir()
    pipeline.write_text(
        "parameters:\n  - name: environments\n    default: [dev]\n", "utf-8"
    )
    checks, _ = check_repository(repository)
    assert statuses(checks)["azure-pipelines"] == "fail"


def test_without_credentials_an_environment_is_skipped(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("FAB_TENANT_ID", "FAB_CLIENT_ID", "FAB_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    _, environments = check_repository(repository)
    prod = next(e for e in environments if e.name == "prod")
    assert statuses(check_environment(prod, False, repository)) == {
        "credentials": "warn"
    }


def test_credentials_of_another_tenant_fail_before_any_call(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repository / ".env.prod").write_text(
        "FAB_TENANT_ID=99999999-2222-3333-4444-555555555555\n"
        "FAB_CLIENT_ID=client\nFAB_CLIENT_SECRET=secret\n",
        encoding="utf-8",
    )

    def no_call(*_: Any, **__: Any) -> Any:
        raise AssertionError("called Fabric")

    monkeypatch.setattr(check, "fabric_token", no_call)
    _, environments = check_repository(repository)
    prod = next(e for e in environments if e.name == "prod")
    found = statuses(check_environment(prod, False, repository))
    assert found == {"credentials": "pass", "tenant": "fail"}


class Response:
    """A response of the Fabric API."""

    def __init__(self, status_code: int, content: dict[str, Any]) -> None:
        self.status_code = status_code
        self.content = content

    def json(self) -> dict[str, Any]:
        return self.content


def test_git_on_another_folder_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: dict[str, Response] = {
        "/workspaces/w/git/connection": Response(
            200,
            {
                "gitConnectionState": "ConnectedAndInitialized",
                "gitProviderDetails": {
                    "branchName": "develop",
                    "directoryName": "/items",
                },
            },
        ),
        "/workspaces/w/git/myGitCredentials": Response(
            200, {"source": "ConfiguredConnection"}
        ),
    }
    monkeypatch.setattr(check, "fabric", lambda path, _: answers[path])
    dev = parse(ANSWERS.replace("init: { platform: github }", ""))[0]
    found = check.check_git(dev, "w", "token")
    assert [(c.name, c.status) for c in found] == [
        ("git", "fail"),
        ("git credentials", "pass"),
    ]
    assert "items" in found[0].detail
