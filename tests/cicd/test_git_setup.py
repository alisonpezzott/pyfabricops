"""Tests of git_setup.py: the repository, its first commit, its branches
and the push, with real Git and a bare repository as origin."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from pyfabricops.cicd import git_setup
from pyfabricops.cicd.config import parse
from pyfabricops.cicd.git_setup import GitPlan

ENVIRONMENTS = parse(
    "environments:\n"
    "  dev: { workspace: D, branch: develop, gitConnected: true }\n"
    "  prod: { workspace: P, branch: main }\n"
    "  client-b: { workspace: B, branch: main }\n"
    "  preview: { workspace: V, branch: 'release/*' }\n"
)
GITHUB = "https://github.com/contoso/sales"
AZURE = "https://dev.azure.com/contoso/Sales/_git/sales"


@pytest.fixture(autouse=True)
def no_gh(monkeypatch: pytest.MonkeyPatch) -> None:
    """gh is not signed in, unless a test says otherwise."""
    monkeypatch.setattr(git_setup, "github_login", lambda: None)


@pytest.fixture(autouse=True)
def identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Commits work with no Git identity configured."""
    for kind in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{kind}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{kind}_EMAIL", "test@example.com")


def git(folder: Path, *args: str) -> str:
    """Run git in a folder; its output."""
    return subprocess.run(
        ["git", *args], cwd=folder, check=True, capture_output=True, text=True
    ).stdout


class Replies:
    """Answers each question from a list, checking it as Prompter does."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def text(
        self, question: str, default: str | None = None, **kw: Any
    ) -> str:
        while True:
            answer = self.answers.pop(0)
            check = kw.get("check")
            problem = check(answer) if (check and answer) else None
            if problem is None:
                return answer
            self.said.append(problem)


def test_the_branches_of_environments_yml() -> None:
    assert git_setup.named_branches(ENVIRONMENTS) == ["main", "develop"]
    assert [e.name for e in git_setup.production(ENVIRONMENTS)] == [
        "client-b",
        "prod",
    ]
    # develop takes the commits of Fabric: no pull request there.
    assert git_setup.protected_branches(ENVIRONMENTS) == ["main"]


def test_an_empty_folder_gets_a_repository_its_branches_and_origin(
    tmp_path: Path,
) -> None:
    ask = Replies(AZURE, GITHUB)
    plan = git_setup.plan(ask, tmp_path, ENVIRONMENTS, platform="github")
    assert "A repository of GitHub, as the pipelines are." in ask.said
    assert (plan.initialize, plan.commit) == (True, True)
    assert plan.create == ["develop"]
    assert (plan.remote, plan.add_remote) == (GITHUB, True)
    lines = "\n".join(plan.lines())
    assert "create  a Git repository, on main" in lines
    assert "create  branch develop, from main" in lines
    assert f"add     remote origin {GITHUB}" in lines
    assert "push    main, develop to origin" in lines


def test_no_remote_given_skips_the_push(tmp_path: Path) -> None:
    plan = git_setup.plan(
        Replies(""), tmp_path, ENVIRONMENTS, platform="azure"
    )
    assert plan.remote is None
    assert "skip    the remote origin" in "\n".join(plan.lines())
    assert git_setup.push(plan, print) is False


def test_a_remote_of_another_platform_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="Azure Repos"):
        git_setup.plan(
            Replies(),
            tmp_path,
            ENVIRONMENTS,
            platform="azure",
            remote=GITHUB,
            interactive=False,
        )


def test_the_credentials_of_a_url_are_never_shown() -> None:
    url = "https://user:token@github.com/contoso/sales.git"
    assert git_setup.clean(url) == GITHUB


def test_the_first_commit_holds_only_the_files_of_cicd_init_and_is_pushed(
    tmp_path: Path,
) -> None:
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    root = tmp_path / "repo"
    root.mkdir()
    (root / "environments.yml").write_text("environments: {}\n", "utf-8")
    (root / ".gitignore").write_text(".env.*\n", "utf-8")
    (root / "clients.csv").write_text("data of a client\n", "utf-8")
    plan = GitPlan(
        root=root,
        initialize=True,
        commit=True,
        branches=["main", "develop"],
        create=["develop"],
        remote=str(origin),
        add_remote=True,
    )
    said: list[str] = []
    assert git_setup.prepare(
        plan, ["environments.yml", ".gitignore"], said.append
    )
    committed = git(root, "ls-tree", "-r", "--name-only", "main").split()
    assert committed == [".gitignore", "environments.yml"]
    assert any("clients.csv" in line for line in said)
    assert git_setup.push(plan, said.append) is True
    heads = git(origin, "branch", "--format=%(refname:short)").split()
    assert sorted(heads) == ["develop", "main"]

    # Run again: the repository has it all; nothing is committed or pushed.
    again = git_setup.plan(
        Replies(), root, ENVIRONMENTS, platform="github", interactive=False
    )
    assert (again.initialize, again.commit, again.create) == (False, False, [])
    assert (again.remote, again.add_remote) == (str(origin), False)
    said.clear()
    assert git_setup.push(again, said.append) is True
    assert said == []
    assert len(git(root, "log", "--oneline", "main").splitlines()) == 1


def test_a_push_refused_is_told_and_the_rest_goes_on(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    plan = GitPlan(
        root=tmp_path,
        initialize=False,
        commit=False,
        branches=["main"],
        create=[],
        remote=str(tmp_path / "missing.git"),
    )
    git(tmp_path, "remote", "add", "origin", str(tmp_path / "missing.git"))
    said: list[str] = []
    assert git_setup.push(plan, said.append) is False
    assert "origin cannot be read" in said[0]
    assert "git push -u origin main" in said[0]


def test_new_creates_the_repository_on_github_with_gh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_setup, "github_login", lambda: "someone")
    root = tmp_path / "Sales BI"
    root.mkdir()
    ask = Replies("new")
    plan = git_setup.plan(ask, root, ENVIRONMENTS, platform="github")
    assert any("new creates someone/Sales-BI" in s for s in ask.said)
    assert plan.create_repository == "someone/Sales-BI"
    assert plan.remote == "https://github.com/someone/Sales-BI"
    assert "create  the private repository someone/Sales-BI on GitHub" in (
        "\n".join(plan.lines())
    )
    ran: list[tuple[str, ...]] = []

    def run(*args: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        ran.append(args[1:])
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(git_setup.provision, "run", run)
    (root / "environments.yml").write_text("environments: {}\n", "utf-8")
    said: list[str] = []
    assert git_setup.prepare(plan, ["environments.yml"], said.append)
    assert ran == [("repo", "create", "someone/Sales-BI", "--private")]
    assert git(root, "remote", "get-url", "origin").strip() == plan.remote


def test_new_without_gh_stops(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="gh, installed and signed in"):
        git_setup.plan(
            Replies(),
            tmp_path,
            ENVIRONMENTS,
            platform="github",
            remote="new",
            interactive=False,
        )


def test_changed_lists_what_is_new_or_changed_since_the_last_commit(
    tmp_path: Path,
) -> None:
    assert git_setup.changed(tmp_path, ["ci.yml"]) == []  # not a repository
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "ci.yml").write_text("old\n", "utf-8")
    assert git_setup.changed(tmp_path, ["ci.yml"]) == []  # no commit yet
    (tmp_path / ".gitignore").write_text(".env.*\n", "utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "first")
    (tmp_path / "ci.yml").write_text("new\n", "utf-8")
    (tmp_path / "deploy.yml").write_text("new\n", "utf-8")
    (tmp_path / ".env.dev").write_text("SECRET=x\n", "utf-8")
    paths = [".gitignore", "ci.yml", "deploy.yml", ".env.dev"]
    assert git_setup.changed(tmp_path, paths) == ["ci.yml", "deploy.yml"]
