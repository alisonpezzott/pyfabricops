"""
What ``pyfabricops cicd-init`` protects on GitHub with ``gh``, beside the
environments and secrets ``provision`` sets:

- **required reviewers**, you, on each environment main deploys to, so
  that its deployment waits for your approval;
- **branch protection** on each branch that deploys, other than the one of
  the workspace connected to Git: a pull request and the ``check`` of the
  CI before a merge. Fabric commits to that branch directly, so it takes
  no pull request.

A rule already there is kept as it is. GitHub refuses both on a private
repository of the Free plan: cicd-init says so and goes on.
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
BRANCH_PROTECTION = {
    "required_status_checks": {"strict": False, "contexts": [CHECK]},
    "enforce_admins": False,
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
            f"{repository}: you as a required reviewer, unless they have a "
            "rule already"
        )
    branches = protected_branches(environments)
    if branches:
        result.append(
            f"  protect branches {', '.join(branches)} of {repository}: a "
            f"pull request and the {CHECK} of the CI, unless protected "
            "already"
        )
    return result


def me() -> str | None:
    """Your GitHub user ID, as gh is signed in."""
    code, out, _ = gh("api", "user", "--jq", ".id")
    if code != 0:
        return None
    return out.strip() or None


def review_environment(
    repository: str, environment: str, reviewer: str
) -> str:
    """Make you the required reviewer of an environment with no rule."""
    endpoint = f"repos/{repository}/environments/{environment}"
    code, out, _ = gh("api", endpoint)
    if code == 0 and json.loads(out or "{}").get("protection_rules"):
        return "kept, as it has a protection rule already"
    body = {"reviewers": [{"type": "User", "id": int(reviewer)}]}
    code, _, err = gh("api", "-X", "PUT", endpoint, "--input", "-", body=body)
    return (
        "you are its required reviewer"
        if code == 0
        else f"not set: {why(err)}"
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
    return f"a pull request and the {CHECK} of the CI before a merge"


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
        said = (
            review_environment(repository, environment.name, reviewer)
            if reviewer
            else "not set: gh does not tell who you are"
        )
        say(f"GitHub environment {environment.name}: {said}.")
    for branch in protected_branches(environments):
        said = (
            protect_branch(repository, branch)
            if branch in pushed
            else "not protected, as origin does not have it yet"
        )
        say(f"GitHub branch {branch}: {said}.")
