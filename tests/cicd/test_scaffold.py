"""Tests of scaffold.py: the files pyfabricops cicd-init writes."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from pyfabricops import __version__
from pyfabricops.cicd import config, provision
from pyfabricops.cicd.check import check_repository
from pyfabricops.cicd.config import parse
from pyfabricops.cicd.scaffold import (
    MARKED,
    Answers,
    Prompter,
    ask_answers,
    main,
    next_steps,
    render,
    requirements,
)

ANSWERS = """
init:
  platform: {platform}
  apps: {apps}
environments:
  dev: {{ workspace: Sales-DEV, branch: develop, gitConnected: true }}
  prod: {{ workspace: Sales-PRD, branch: main }}
  client-b: {{ workspace: Sales-B, branch: main, tenant: {tenant} }}
"""
TENANT = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """An empty folder, the current one, as the repository."""
    monkeypatch.chdir(tmp_path)
    config.set_root(None)
    yield tmp_path
    config.set_root(None)


def init(folder: Path, platform: str, apps: bool) -> int:
    """Run cicd-init with answers from a file."""
    answers = folder.parent / f"answers-{folder.name}.yml"
    answers.write_text(
        ANSWERS.format(
            platform=platform, apps=str(apps).lower(), tenant=TENANT
        ),
        encoding="utf-8",
    )
    return main(["--answers", str(answers), "--yes", "--offline"])


def files(folder: Path) -> dict[str, str]:
    """Every file of the folder, by path, with its text."""
    return {
        p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


@pytest.mark.parametrize("platform", ["github", "azure"])
@pytest.mark.parametrize("apps", [True, False])
def test_an_empty_folder_gets_a_whole_repository(
    folder: Path, platform: str, apps: bool
) -> None:
    assert init(folder, platform, apps) == 0
    written = files(folder)
    pipelines = (
        [".github/workflows/ci.yml", ".github/workflows/deploy.yml"]
        if platform == "github"
        else ["azure-pipelines/ci.yml", "azure-pipelines/deploy.yml"]
    )
    expected = {
        "environments.yml",
        "requirements.txt",
        "README.md",
        ".gitignore",
        ".env.example",
        ".python-version",
        "pytest.ini",
        "tests/README.md",
        "fabric-workspace/README.md",
        *pipelines,
    } | ({"apps/README.md"} if apps else set())
    assert set(written) == expected
    for path in pipelines:
        first = written[path].partition("\n")[0]
        match = MARKED.match(first)
        assert match is not None and match.group(1) == __version__
        assert "scripts/" not in written[path]
        yaml.safe_load(written[path])
    assert f"pyfabricops=={__version__}" in written["requirements.txt"]
    environments = config.parse(written["environments.yml"])
    assert [e.name for e in environments] == ["client-b", "dev", "prod"]
    assert next(e for e in environments if e.name == "dev").git_connected
    checks, _ = check_repository(folder)
    assert [c for c in checks if c.status != "pass"] == []


def test_azure_lists_the_environments_a_branch_deploys_to(
    folder: Path,
) -> None:
    init(folder, "azure", False)
    deploy = yaml.safe_load(
        (folder / "azure-pipelines" / "deploy.yml").read_text("utf-8")
    )
    listed = next(
        p["default"]
        for p in deploy["parameters"]
        if p["name"] == "environments"
    )
    assert listed == [
        {"name": "client-b", "after": []},
        {"name": "dev", "after": []},
        {"name": "prod", "after": []},
    ]


def test_a_second_run_writes_nothing(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init(folder, "github", True)
    before = files(folder)
    capsys.readouterr()
    assert main(["--yes"]) == 0
    assert "Nothing to write." in capsys.readouterr().out
    assert files(folder) == before


def test_a_repository_keeps_its_files_and_requirements(
    folder: Path,
) -> None:
    init(folder, "azure", False)
    (folder / "README.md").write_text("# Ours\n", encoding="utf-8")
    (folder / "environments.yml").write_text(
        (folder / "environments.yml").read_text("utf-8") + "# ours\n",
        encoding="utf-8",
    )
    (folder / "requirements.txt").write_text(
        "pyfabricops==0.0.1\npytest-xdist\n", encoding="utf-8"
    )
    deploy = folder / "azure-pipelines" / "deploy.yml"
    deploy.write_text("# old\n", encoding="utf-8")
    assert main(["--yes"]) == 0
    assert (folder / "README.md").read_text("utf-8") == "# Ours\n"
    assert (
        (folder / "environments.yml").read_text("utf-8").endswith("# ours\n")
    )
    assert (folder / "requirements.txt").read_text("utf-8").splitlines() == [
        f"pyfabricops=={__version__}",
        "pytest-xdist",
    ]
    assert MARKED.match(deploy.read_text("utf-8"))


def test_a_repository_of_the_template_is_told_what_to_delete(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init(folder, "github", False)
    (folder / "scripts").mkdir()
    (folder / "uv.lock").write_text("", encoding="utf-8")
    capsys.readouterr()
    main(["--yes"])
    out = capsys.readouterr().out
    assert "scripts, uv.lock" in out
    assert (folder / "scripts").is_dir()


def test_answers_are_refused_when_environments_yml_exists(
    folder: Path,
) -> None:
    init(folder, "github", False)
    with pytest.raises(SystemExit):
        init(folder, "github", False)


def test_the_platform_is_asked_for_when_the_repository_has_none(
    folder: Path,
) -> None:
    (folder / "environments.yml").write_text(
        "environments:\n  prod: { workspace: p, branch: main }\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="--platform"):
        main(["--yes"])
    assert main(["--yes", "--platform", "azure"]) == 0
    assert (folder / "azure-pipelines" / "deploy.yml").is_file()


def test_a_dry_run_writes_nothing(folder: Path) -> None:
    answers = folder.parent / "answers.yml"
    answers.write_text(
        ANSWERS.format(platform="github", apps="false", tenant=TENANT),
        encoding="utf-8",
    )
    assert main(["--answers", str(answers), "--dry-run", "--offline"]) == 0
    assert files(folder) == {}


def test_the_requirement_can_name_a_branch(folder: Path) -> None:
    answers = folder.parent / "answers.yml"
    answers.write_text(
        ANSWERS.format(platform="github", apps="false", tenant=TENANT),
        encoding="utf-8",
    )
    spec = "pyfabricops @ git+https://github.com/o/r@branch"
    main(
        [
            "--answers",
            str(answers),
            "--yes",
            "--offline",
            "--requirement",
            spec,
        ]
    )
    assert spec in (folder / "requirements.txt").read_text("utf-8")


def test_requirements_add_pyfabricops_when_missing() -> None:
    assert requirements("pytest\n", "pyfabricops==1.0") == (
        "pytest\npyfabricops==1.0\n"
    )


def test_the_questions_give_the_answers() -> None:
    replies = iter(
        [
            "azure",  # platform
            "Sales-DEV",  # dev workspace
            "",  # dev branch: develop
            "",  # dev tenant: none
            "Sales-PRD",  # prod workspace
            "",  # prod branch: main
            TENANT.upper(),  # prod tenant
            "",  # add an environment: no
            "",  # connected to Git: yes
            "",  # which one: dev
            "y",  # Fabric Apps
        ]
    )
    answers = ask_answers(Prompter(read=lambda _: next(replies), say=print))
    assert answers == Answers(
        "azure",
        True,
        {
            "environments": {
                "dev": {
                    "workspace": "Sales-DEV",
                    "branch": "develop",
                    "gitConnected": True,
                },
                "prod": {
                    "workspace": "Sales-PRD",
                    "branch": "main",
                    "tenant": TENANT,
                },
            }
        },
    )
    config.parse(render(answers.config))


@pytest.mark.parametrize("platform", ["github", "azure"])
def test_the_next_steps_push_before_git_connect(platform: str) -> None:
    environments = parse(
        "environments:\n"
        "  dev: { workspace: D, branch: develop, gitConnected: true }\n"
        "  prod: { workspace: P, branch: main }\n"
    )
    steps = next_steps(Answers(platform, False), environments)
    push = next(i for i, s in enumerate(steps) if s.startswith("Push"))
    connect = next(i for i, s in enumerate(steps) if "git-connect" in s)
    assert push < connect
    assert "main and develop" in steps[push]
    assert ("fine-grained token" in steps[connect]) == (platform == "github")


def test_without_git_the_next_steps_only_push() -> None:
    environments = parse(
        "environments:\n  prod: { workspace: P, branch: main }\n"
    )
    steps = next_steps(Answers("github", False), environments)
    assert "Push the repository." in steps
    assert not any("git-connect" in s for s in steps)


def test_signed_in_the_tenant_is_taken_and_fabric_set_up(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    person = provision.Person(TENANT, "me", "me@contoso.com")
    monkeypatch.setattr(
        provision, "sign_in", lambda tenant=None, fresh=False: person
    )
    planned: list[dict[str, object]] = []

    def plan(ask, who, root, environments, **kwargs):  # type: ignore[no-untyped-def]
        planned.append(kwargs)
        return provision.Plan(who, root, [], provision.Principal("spn"))

    applied: list[provision.Plan] = []
    monkeypatch.setattr(provision, "plan", plan)
    monkeypatch.setattr(
        provision, "apply", lambda p, say: applied.append(p) or 0
    )
    answers = folder.parent / "answers.yml"
    answers.write_text(
        "init: { platform: github, capacity: Sales, servicePrincipal: new }\n"
        "environments:\n"
        "  dev: { workspace: D, branch: develop, gitConnected: true }\n"
        "  prod: { workspace: P, branch: main }\n",
        encoding="utf-8",
    )
    assert main(["--answers", str(answers), "--yes"]) == 0
    environments = config.parse(
        (folder / "environments.yml").read_text("utf-8")
    )
    assert {e.tenant for e in environments} == {TENANT}
    assert planned == [
        {
            "capacity": "Sales",
            "principal": "new",
            "interactive": False,
            "platform": "github",
            "remote": None,
        }
    ]
    assert len(applied) == 1
    out = capsys.readouterr().out
    assert "Signed in as me@contoso.com" in out
    assert "In Fabric and Entra, as me@contoso.com:" in out


def test_an_existing_repository_signs_in_only_when_asked(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init(folder, "github", False)
    signed: list[str | None] = []
    monkeypatch.setattr(
        provision,
        "sign_in",
        lambda tenant=None, fresh=False: (
            signed.append(tenant) or provision.Person(TENANT, "me", "me")
        ),
    )
    monkeypatch.setattr(
        provision,
        "plan",
        lambda ask, who, root, environments, **kwargs: provision.Plan(
            who, root, [], provision.Principal("spn")
        ),
    )
    monkeypatch.setattr(provision, "apply", lambda p, say: 0)
    assert main(["--yes"]) == 0
    assert signed == []
    assert main(["--yes", "--sign-in"]) == 0
    assert signed == [None]


def test_signed_in_the_tenant_of_dev_and_prod_is_not_asked() -> None:
    replies = iter(
        [
            "",  # platform: github
            "Sales-DEV",  # dev workspace
            "",  # dev branch
            "Sales-PRD",  # prod workspace
            "",  # prod branch
            "",  # add an environment: no
            "",  # connected to Git: yes
            "",  # which one: dev
            "",  # Fabric Apps: no
        ]
    )
    answers = ask_answers(
        Prompter(read=lambda _: next(replies), say=lambda _: None), TENANT
    )
    assert {e["tenant"] for e in answers.environments.values()} == {TENANT}


def test_signed_in_the_next_steps_leave_out_what_is_done() -> None:
    environments = parse(
        "environments:\n  prod: { workspace: P, branch: main }\n"
    )
    steps = next_steps(
        Answers("github", False),
        environments,
        signed_in=True,
        secrets_set=True,
    )
    assert not any("GitHub environment per environment" in s for s in steps)
    assert "tenant settings" in steps[0]


def test_the_capacity_and_client_id_can_be_given_on_the_command_line(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init(folder, "github", False)
    monkeypatch.setattr(
        provision,
        "sign_in",
        lambda tenant=None, fresh=False: provision.Person(TENANT, "me", "me"),
    )
    given: list[dict[str, object]] = []

    def plan(ask, who, root, environments, **kwargs):  # type: ignore[no-untyped-def]
        given.append(kwargs)
        return provision.Plan(who, root, [], provision.Principal("spn"))

    monkeypatch.setattr(provision, "plan", plan)
    monkeypatch.setattr(provision, "apply", lambda p, say: 0)
    args = ["--sign-in", "--yes", "--capacity", "Sales", "--client-id", "new"]
    assert main(args) == 0
    assert given[0]["capacity"] == "Sales"
    assert given[0]["principal"] == "new"


def test_pushed_and_set_up_the_next_steps_leave_them_out() -> None:
    environments = parse(
        "environments:\n"
        "  dev: { workspace: D, branch: develop, gitConnected: true }\n"
        "  prod: { workspace: P, branch: main }\n"
    )
    steps = next_steps(
        Answers("azure", False),
        environments,
        signed_in=True,
        pushed=True,
        ci_set=True,
    )
    assert not any(s.startswith("Push") for s in steps)
    assert not any("variable group" in s for s in steps)
    assert any("git-connect" in s for s in steps)


def test_azure_needs_a_remote_on_azure_repos_to_be_set_up(
    tmp_path: Path,
) -> None:
    from pyfabricops.cicd import git_setup
    from pyfabricops.cicd.scaffold import ci_lines

    environments = parse(
        "environments:\n  prod: { workspace: P, branch: main }\n"
    )
    setup = provision.Plan(
        provision.Person(TENANT, "me", "me"),
        tmp_path,
        [],
        provision.Principal("spn"),
    )
    repository = git_setup.GitPlan(tmp_path, False, False, ["main"], [])
    assert ci_lines("azure", setup, repository, environments) == [
        "  skip    Azure DevOps: it takes a remote origin on Azure Repos"
    ]
    repository.remote = "https://dev.azure.com/contoso/Sales/_git/sales"
    lines = "\n".join(ci_lines("azure", setup, repository, environments))
    assert "Azure DevOps contoso/Sales/sales" in lines
    assert "Build Validation with sales-ci on main" in lines
    assert "spn as a member of contoso, with Basic access" in lines


def test_azure_set_up_in_part_the_next_steps_say_to_run_again() -> None:
    environments = parse(
        "environments:\n"
        "  dev: { workspace: D, branch: develop, gitConnected: true }\n"
        "  prod: { workspace: P, branch: main }\n"
    )
    steps = next_steps(
        Answers("azure", False),
        environments,
        signed_in=True,
        pushed=True,
        ci_set=False,
    )
    assert not any("variable group per environment" in s for s in steps)
    assert any("cicd-init --sign-in again" in s for s in steps)


def test_files_written_in_a_repository_with_commits_are_to_commit() -> None:
    environments = parse(
        "environments:\n  prod: { workspace: P, branch: main }\n"
    )
    steps = next_steps(
        Answers("azure", False),
        environments,
        signed_in=True,
        pushed=True,
        ci_set=True,
        uncommitted=["azure-pipelines/ci.yml", "requirements.txt"],
    )
    commit = [s for s in steps if s.startswith("Commit and push")]
    assert len(commit) == 1
    assert "azure-pipelines/ci.yml, requirements.txt" in commit[0]
    assert not any(
        s.startswith("Commit and push")
        for s in next_steps(Answers("azure", False), environments)
    )
