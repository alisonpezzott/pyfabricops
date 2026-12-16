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

    def __init__(self, answers: dict[tuple[str, ...], Any]):
        # An answer, or a list of answers given one after the other.
        self.answers = answers
        self.ran: list[tuple[tuple[str, ...], str | None]] = []

    def run(
        self, *args: str, stdin: str | None = None, cwd: Any = None
    ) -> subprocess.CompletedProcess[str]:
        self.ran.append((args[1:], stdin))
        answer = self.answers.get(args[1:], (0, "", ""))
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        code, out, err = answer
        return subprocess.CompletedProcess(args, code, out, err)

    def puts(self) -> dict[str, Any]:
        """The body of the last PUT, by endpoint."""
        return {
            args[3]: json.loads(stdin or "null")
            for args, stdin in self.ran
            if args[:3] == ("api", "-X", "PUT")
        }

    def sent(self, method: str) -> list[tuple[str, Any]]:
        """Each endpoint called with a method, and its body."""
        return [
            (args[3], json.loads(stdin or "null"))
            for args, stdin in self.ran
            if args[:3] == ("api", "-X", method)
        ]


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


OWN_BRANCHES = {
    "deployment_branch_policy": {
        "protected_branches": False,
        "custom_branch_policies": True,
    }
}


def test_prod_waits_for_you_and_main_for_a_pull_request(gh: Gh) -> None:
    said: list[str] = []
    github.protect(REPOSITORY, ENVIRONMENTS, ["main", "develop"], said.append)
    puts = gh.puts()
    assert puts[ENVIRONMENT] == OWN_BRANCHES | {
        "reviewers": [{"type": "User", "id": 42}]
    }
    assert gh.sent("POST") == [
        (
            f"{ENVIRONMENT}/deployment-branch-policies",
            {"name": "main", "type": "branch"},
        )
    ]
    assert puts[BRANCH]["required_status_checks"]["contexts"] == ["check"]
    assert puts[BRANCH]["required_pull_request_reviews"] is not None
    assert puts[BRANCH]["enforce_admins"] is True
    assert said == [
        "GitHub environment prod: only main deploys to it, and you are its "
        "required reviewer.",
        "GitHub branch main: a pull request and the check of the CI before "
        "a merge, for administrators too.",
    ]


def test_without_enterprise_prod_still_takes_main_only(gh: Gh) -> None:
    put = ("api", "-X", "PUT", ENVIRONMENT, "--input", "-")
    gh.answers[put] = [
        (
            1,
            "",
            "gh: Failed to create the environment protection rule. Please "
            "ensure the billing plan supports the required reviewers "
            "protection rule. (HTTP 422)",
        ),
        (0, "{}", ""),
    ]
    said: list[str] = []
    github.protect(REPOSITORY, ENVIRONMENTS, ["main"], said.append)
    bodies = [
        body for endpoint, body in gh.sent("PUT") if endpoint == ENVIRONMENT
    ]
    assert bodies[-1] == OWN_BRANCHES
    assert said[0].startswith(
        "GitHub environment prod: only main deploys to it; you are not its "
        "required reviewer"
    )
    assert "take GitHub Enterprise" in said[0]


def test_rules_already_there_are_kept(gh: Gh) -> None:
    gh.answers[("api", ENVIRONMENT)] = (
        0,
        json.dumps(
            {
                "protection_rules": [],
                "deployment_branch_policy": {"protected_branches": True},
            }
        ),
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
