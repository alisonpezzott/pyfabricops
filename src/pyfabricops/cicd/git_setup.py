"""
What ``pyfabricops cicd-init`` does in Git once signed in, so that the CI
platform and ``pyfabricops git-connect`` find the repository pushed:

- ``git init`` on ``main``, when the folder is not a repository yet;
- the first commit, only while the repository has none, and only of the
  files cicd-init writes: any other file is left out, so that no data of a
  client lands in a commit by mistake;
- each branch environments.yml names, such as ``develop``, created from
  ``main`` when missing;
- the remote ``origin``, when missing, from the URL you give;
- the push of those branches, those origin does not have yet.

Run again, what is done already is left as it is.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .config import Environment
from .credentials import hide
from .git_connect import Repository, parse_remote
from .provision import Asker

# The branch of the first commit, from which the others are created.
BASE = "main"
COMMIT_MESSAGE = "chore: set up CI/CD with pyfabricops cicd-init"
# The provider each CI platform needs the repository on.
PROVIDERS = {"github": "GitHub", "azure": "AzureDevOps"}
WHERE = {"github": "GitHub", "azure": "Azure Repos"}


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """
    Run git in the repository; its output kept, never printed. Git never
    asks in the terminal, which nobody may watch: a credential manager
    still opens its own window.
    """
    return subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


# The branches of environments.yml -------------------------------------------


def named_branches(environments: Iterable[Environment]) -> list[str]:
    """The branches environments.yml names (no pattern), main first."""
    found: list[str] = []
    for environment in environments:
        for branch in environment.branches:
            if not set(branch) & set("*?[") and branch not in found:
                found.append(branch)
    return sorted(found, key=lambda b: b != BASE)


def production(environments: Iterable[Environment]) -> list[Environment]:
    """The environments main deploys to, whose deployment waits for you."""
    return [e for e in environments if BASE in e.branches]


def protected_branches(environments: Sequence[Environment]) -> list[str]:
    """
    The branches that take a pull request only: those that deploy, but
    not the branch of the workspace connected to Git, to which Fabric
    commits directly.
    """
    connected = {
        b for e in environments if e.git_connected for b in e.branches
    }
    return [b for b in named_branches(environments) if b not in connected]


# The plan -------------------------------------------------------------------


def repository_of(url: str, platform: str) -> Repository | str:
    """The repository of a remote URL, or why the platform cannot use it."""
    try:
        repository = parse_remote(url)
    except SystemExit:
        return "The URL of a repository of GitHub or Azure Repos."
    if repository.provider != PROVIDERS[platform]:
        return f"A repository of {WHERE[platform]}, as the pipelines are."
    return repository


def clean(url: str) -> str:
    """A remote URL fit to show: without the credentials it may hold."""
    try:
        return parse_remote(url).url
    except SystemExit:
        return hide(url)


@dataclass
class GitPlan:
    """What cicd-init does in Git, shown before it is done."""

    root: Path
    # git init: the folder is not a repository yet.
    initialize: bool
    # The first commit: the repository has none yet.
    commit: bool
    # The branches environments.yml names, main first, and those of them
    # to create from main.
    branches: list[str]
    create: list[str]
    # The URL of origin, and whether to add it; None: no remote yet.
    remote: str | None = None
    add_remote: bool = False
    # What went right after apply: the branches origin has.
    pushed: list[str] = field(default_factory=list)

    @property
    def all_pushed(self) -> bool:
        """Whether origin has every branch environments.yml names."""
        return bool(self.branches) and set(self.branches) <= set(self.pushed)

    def lines(self) -> list[str]:
        """The plan, one action per line."""
        lines: list[str] = []
        if self.initialize:
            lines.append(f"  create  a Git repository, on {BASE}")
        if self.commit:
            lines.append(
                "  commit  the files above, as the first commit; any other "
                "file is left out"
            )
        for branch in self.create:
            lines.append(f"  create  branch {branch}, from {BASE}")
        if self.remote is None:
            lines.append(
                "  skip    the remote origin and the push: no URL given"
            )
            return lines
        verb = "add    " if self.add_remote else "keep   "
        lines.append(f"  {verb} remote origin {clean(self.remote)}")
        if self.branches:
            lines.append(
                f"  push    {', '.join(self.branches)} to origin, those it "
                "does not have yet"
            )
        return lines


def origin(root: Path) -> str | None:
    """The URL of origin, if the repository has one."""
    found = git(root, "remote", "get-url", "origin")
    if found.returncode != 0:
        return None
    return found.stdout.strip() or None


def is_repository(root: Path) -> bool:
    """Whether the folder is the top of a Git repository."""
    found = git(root, "rev-parse", "--show-toplevel")
    if found.returncode != 0:
        return False
    return Path(found.stdout.strip()).resolve() == root.resolve()


def has_commits(root: Path) -> bool:
    """Whether the repository has a commit."""
    return git(root, "rev-parse", "--verify", "-q", "HEAD").returncode == 0


def local_branches(root: Path) -> list[str]:
    """The branches of the repository."""
    found = git(root, "branch", "--format=%(refname:short)")
    return found.stdout.split() if found.returncode == 0 else []


def ask_remote(ask: Asker, platform: str) -> str | None:
    """The URL of the repository to push to, asked; None when blank."""
    where = WHERE[platform]
    ask.say(
        f"\nThe repository has no remote origin. The repository on {where} "
        "must exist already, empty or not."
    )

    def check(answer: str) -> str | None:
        found = repository_of(answer, platform)
        return found if isinstance(found, str) else None

    answer = ask.text(
        f"URL of the repository on {where} (blank: none yet)",
        required=False,
        check=check,
    )
    return answer.strip() or None


def plan(
    ask: Asker,
    root: Path,
    environments: Sequence[Environment],
    *,
    platform: str,
    remote: str | None = None,
    interactive: bool = True,
) -> GitPlan:
    """
    What to do in Git: what the repository lacks. The URL of origin is
    taken from the repository, then ``remote``, then asked.
    """
    repository = is_repository(root)
    commits = repository and has_commits(root)
    branches = named_branches(environments)
    have = local_branches(root) if commits else []
    base_there = not commits or BASE in have
    create = [
        b for b in branches if b != BASE and b not in have and base_there
    ]
    found = origin(root) if repository else None
    if found is None and remote:
        problem = repository_of(remote, platform)
        if isinstance(problem, str):
            raise SystemExit(f"--remote {clean(remote)}: {problem}")
    elif found is None and interactive:
        remote = ask_remote(ask, platform)
    return GitPlan(
        root=root,
        initialize=not repository,
        commit=not commits,
        branches=branches,
        create=create,
        remote=found or remote,
        add_remote=found is None and bool(remote),
    )


# Doing it -------------------------------------------------------------------


def prepare(
    plan: GitPlan, paths: Sequence[str], say: Callable[[str], None]
) -> bool:
    """
    The repository, its first commit of ``paths``, its branches and its
    remote; True when all went well.
    """
    root = plan.root
    if plan.initialize:
        made = git(root, "init", "-q", "-b", BASE)
        if made.returncode != 0:
            say(f"Git: git init failed: {hide(made.stderr.strip())}")
            return False
        say(f"Git: repository created, on {BASE}.")
    if plan.commit:
        # A repository with no commit may start on master: main, then.
        git(root, "symbolic-ref", "HEAD", f"refs/heads/{BASE}")
        there = [p for p in paths if (root / p).exists()]
        added = git(root, "add", "--", *there)
        done = (
            git(root, "commit", "-q", "-m", COMMIT_MESSAGE)
            if added.returncode == 0
            else added
        )
        if done.returncode != 0:
            say(
                "Git: the first commit failed: "
                f"{hide(done.stderr.strip() or done.stdout.strip())}. Set "
                "git config user.name and user.email, commit, and run "
                "pyfabricops cicd-init --sign-in again."
            )
            return False
        say(f"Git: first commit on {BASE}, of {len(there)} files.")
        left = [
            line[3:]
            for line in git(root, "status", "--porcelain").stdout.splitlines()
            if line.startswith("??")
        ]
        if left:
            say(
                "Git: left out of the commit, to add if they belong in it: "
                + ", ".join(left)
            )
    for branch in plan.create:
        made = git(root, "branch", branch, BASE)
        if made.returncode != 0:
            say(f"Git: branch {branch} not created: {made.stderr.strip()}")
            return False
        say(f"Git: branch {branch} created, from {BASE}.")
    if plan.add_remote and plan.remote:
        added = git(root, "remote", "add", "origin", plan.remote)
        if added.returncode != 0:
            say(f"Git: remote origin not added: {hide(added.stderr.strip())}")
            return False
        say(f"Git: remote origin {clean(plan.remote)} added.")
    return True


def push(plan: GitPlan, say: Callable[[str], None]) -> bool:
    """
    Push each branch origin does not have yet, main first, so that it
    becomes the default branch of an empty repository; True when origin
    has them all.
    """
    if plan.remote is None:
        return False
    root = plan.root
    remote = git(root, "ls-remote", "--heads", "origin")
    if remote.returncode != 0:
        say(
            f"Git: origin cannot be read: {hide(remote.stderr.strip())}. "
            "Create the repository, or check your access to it, and push: "
            f"git push -u origin {' '.join(plan.branches)}."
        )
        return False
    there = {
        line.rpartition("refs/heads/")[2]
        for line in remote.stdout.splitlines()
    }
    local = set(local_branches(root))
    for branch in plan.branches:
        if branch in there:
            plan.pushed.append(branch)
            continue
        if branch not in local:
            say(f"Git: {branch} is not pushed, as the repository lacks it.")
            continue
        done = git(root, "push", "-q", "-u", "origin", branch)
        if done.returncode != 0:
            say(
                f"Git: push of {branch} failed: {hide(done.stderr.strip())}. "
                f"Push it: git push -u origin {branch}."
            )
            continue
        plan.pushed.append(branch)
        say(f"Git: {branch} pushed.")
    return plan.all_pushed
