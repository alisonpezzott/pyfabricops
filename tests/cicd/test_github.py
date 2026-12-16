"""Tests of github.py: the reviewers and the branch protection set with gh,
without GitHub."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from pyfabricops.cicd import github, provision
from pyfabricops.cicd.config import parse

ENVIRONMENTS = parse(
    "environments:\n"
    "  dev: { workspace: D, branch: develop, gitConnected: true }\n"
    "  prod: { workspace: P, branch: main }\n"
)
REPOSITORY = "contoso/sales"


class Gh:
    """gh, as provision.run calls it: answers by endpoint."""

    def __init__(self, answers: dict[tuple[str, ...], tuple[int, str, str]]):
        self.answers = answers
        self.ran: list[tuple[tuple[str, ...], str | None]] = []

    def run(
        self, *args: str, stdin: str | None = None, cwd: Any = None
    ) -> subprocess.CompletedProcess[str]:
        self.ran.append((args[1:], stdin))
        code, out, err = self.answers.get(args[1:], (0, "", ""))
        return subprocess.CompletedProcess(args, code, out, err)

    def puts(self) -> dict[str, Any]:
        """The body of each PUT, by endpoint."""
        return {
            args[3]: json.loads(stdin or "null")
            for args, stdin in self.ran
            if args[:3] == ("api", "-X", "PUT")
        }


ENVIRONMENT = f"repos/{REPOSITORY}/environments/prod"
BRANCH = f"repos/{REPOSITORY}/branches/main/protection"
NOT_PROTECTED = (1, "", "gh: Branch not protected (HTTP 404)")


@pytest.fixture
def gh(monkeypatch: pytest.MonkeyPatch) -> Gh:
    fake = Gh(
        {
            ("api", "user", "--jq", ".id"): (0, "42\n", ""),
            ("api", ENVIRONMENT): (
                0,
                json.dumps({"protection_rules": []}),
                "",
            ),
            ("api", BRANCH): NOT_PROTECTED,
        }
    )
    monkeypatch.setattr(provision, "run", fake.run)
    return fake


def test_the_plan_protects_prod_and_main_but_not_develop() -> None:
    lines = "\n".join(github.lines(REPOSITORY, ENVIRONMENTS))
    assert "GitHub environments prod of contoso/sales" in lines
    assert "protect branches main of contoso/sales" in lines
    assert "develop" not in lines


def test_prod_waits_for_you_and_main_for_a_pull_request(gh: Gh) -> None:
    said: list[str] = []
    github.protect(REPOSITORY, ENVIRONMENTS, ["main", "develop"], said.append)
    puts = gh.puts()
    assert puts[ENVIRONMENT] == {"reviewers": [{"type": "User", "id": 42}]}
    assert puts[BRANCH]["required_status_checks"]["contexts"] == ["check"]
    assert puts[BRANCH]["required_pull_request_reviews"] is not None
    assert said == [
        "GitHub environment prod: you are its required reviewer.",
        "GitHub branch main: a pull request and the check of the CI before "
        "a merge.",
    ]


def test_rules_already_there_are_kept(gh: Gh) -> None:
    gh.answers[("api", ENVIRONMENT)] = (
        0,
        json.dumps({"protection_rules": [{"type": "wait_timer"}]}),
        "",
    )
    gh.answers[("api", BRANCH)] = (0, "{}", "")
    said: list[str] = []
    github.protect(REPOSITORY, ENVIRONMENTS, ["main"], said.append)
    assert gh.puts() == {}
    assert all("kept" in line for line in said)


def test_a_plan_that_refuses_it_is_told(gh: Gh) -> None:
    gh.answers[("api", BRANCH)] = (
        1,
        "",
        "gh: Upgrade to GitHub Pro or make this repository public to enable "
        "this feature. (HTTP 403)",
    )
    said: list[str] = []
    github.protect(REPOSITORY, ENVIRONMENTS, ["main"], said.append)
    assert "GitHub branch main: not protected: gh: Upgrade" in said[-1]


def test_a_branch_not_pushed_is_not_protected(gh: Gh) -> None:
    said: list[str] = []
    github.protect(REPOSITORY, ENVIRONMENTS, [], said.append)
    assert said[-1] == (
        "GitHub branch main: not protected, as origin does not have it yet."
    )
    assert BRANCH not in gh.puts()
