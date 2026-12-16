"""
What ``pyfabricops cicd-init`` protects on GitHub with ``gh``, beside the
environments and secrets ``provision`` sets:

- on each environment main deploys to, **only its own branches deploy to
  it**, and **you are its required reviewer**, so that its deployment
  waits for your approval. On a private repository GitHub takes required
  reviewers only with GitHub Enterprise: without it, only the branch rule
  is set, and cicd-init says so;
- **branch protection** on each branch that deploys, other than the one of
  the workspace connected to Git: a pull request and the ``check`` of the
  CI before a merge, for administrators too. Fabric commits to that branch
  directly, so it takes no pull request.

A rule already there is kept as it is. GitHub refuses branch protection
on a private repository of the Free plan: cicd-init says so and goes on.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Sequence

from . import provision
from .config import Environment
from .credentials import hide
from .git_setup import production, protected_branches

# The job of the CI workflow a pull request waits for.
CHECK = "check"
# Only the branches given deploy to an environment.
OWN_BRANCHES = {
    "deployment_branch_policy": {
        "protected_branches": False,
        "custom_branch_policies": True,
    }
}
BRANCH_PROTECTION = {
    "required_status_checks": {"strict": False, "contexts": [CHECK]},
    "enforce_admins": True,
    "required_pull_request_reviews": {"required_approving_review_count": 0},
    "restrictions": None,
}


def gh(*args: str, body: object = None) -> tuple[int, str, str]:
    """Run gh; a JSON body goes through stdin."""
    done = provision.run(
        shutil.which("gh") or "gh",
        *args,
        stdin=None if body is None else json.dumps(body),
    )
    return done.returncode, done.stdout, done.stderr.strip()


def why(stderr: str) -> str:
    """What gh answered, in one line fit for a log."""
    return hide(stderr.splitlines()[-1] if stderr else "gh failed")


def lines(repository: str, environments: Sequence[Environment]) -> list[str]:
    """The plan, one action per line."""
    result: list[str] = []
    reviewed = [e.name for e in production(environments)]
    if reviewed:
        result.append(
            f"  protect GitHub environments {', '.join(reviewed)} of "
            f"{repository}: only their branches deploy to them, with you as "
            "a required reviewer, unless they have a rule already"
        )
    branches = protected_branches(environments)
    if branches:
        result.append(
            f"  protect branches {', '.join(branches)} of {repository}: a "
            f"pull request and the {CHECK} of the CI, for administrators "
            "too, unless protected already"
        )
    return result


def me() -> str | None:
    """Your GitHub user ID, as gh is signed in."""
    code, out, _ = gh("api", "user", "--jq", ".id")
    if code != 0:
        return None
    return out.strip() or None


def protect_environment(
    repository: str, environment: Environment, reviewer: str | None
) -> str:
    """
    Let only the branches of an environment with no rule deploy to it,
    and make you its required reviewer when GitHub allows it.
    """
    endpoint = f"repos/{repository}/environments/{environment.name}"
    code, out, _ = gh("api", endpoint)
    if code == 0:
        found = json.loads(out or "{}")
        if found.get("protection_rules") or found.get(
            "deployment_branch_policy"
        ):
            return "kept, as it has a protection rule already"
    refused = "gh does not tell who you are"
    reviewed = False
    if reviewer:
        body = OWN_BRANCHES | {
            "reviewers": [{"type": "User", "id": int(reviewer)}]
        }
        code, _, err = gh(
            "api", "-X", "PUT", endpoint, "--input", "-", body=body
        )
        reviewed = code == 0
        if not reviewed:
            refused = why(err)
    if not reviewed:
        code, _, err = gh(
            "api", "-X", "PUT", endpoint, "--input", "-", body=OWN_BRANCHES
        )
        if code != 0:
            return f"not protected: {why(err)}"
    branches = ", ".join(environment.branches)
    for branch in environment.branches:
        code, _, err = gh(
            "api",
            "-X",
            "POST",
            f"{endpoint}/deployment-branch-policies",
            "--input",
            "-",
            body={"name": branch, "type": "branch"},
        )
        if code != 0 and "already exists" not in err.lower():
            return f"not protected: {why(err)}"
    if reviewed:
        return (
            f"only {branches} deploys to it, and you are its required reviewer"
        )
    return (
        f"only {branches} deploys to it; you are not its required reviewer, "
        "as GitHub refused it: on a private repository required reviewers "
        f"take GitHub Enterprise ({refused})"
    )


def protect_branch(repository: str, branch: str) -> str:
    """Protect a branch that has no protection yet."""
    endpoint = f"repos/{repository}/branches/{branch}/protection"
    code, _, err = gh("api", endpoint)
    if code == 0:
        return "kept, as it is protected already"
    if "not protected" not in err.lower():
        return f"not protected: {why(err)}"
    code, _, err = gh(
        "api", "-X", "PUT", endpoint, "--input", "-", body=BRANCH_PROTECTION
    )
    if code != 0:
        return f"not protected: {why(err)}"
    return (
        f"a pull request and the {CHECK} of the CI before a merge, for "
        "administrators too"
    )


def protect(
    repository: str,
    environments: Sequence[Environment],
    pushed: Sequence[str],
    say: Callable[[str], None],
) -> None:
    """Protect the environments of main and the branches that deploy."""
    reviewed = production(environments)
    reviewer = me() if reviewed else None
    for environment in reviewed:
        said = protect_environment(repository, environment, reviewer)
        say(f"GitHub environment {environment.name}: {said}.")
    for branch in protected_branches(environments):
        said = (
            protect_branch(repository, branch)
            if branch in pushed
            else "not protected, as origin does not have it yet"
        )
        say(f"GitHub branch {branch}: {said}.")
