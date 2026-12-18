"""Check a repository that deploys with pyfabricops, and its environments.

``pyfabricops cicd-check`` changes nothing. It checks the files of the
repository: that ``environments.yml`` is valid and holds no placeholder,
that the Azure DevOps pipeline lists its environments, that ``.gitignore``
keeps the credentials out of Git, and that the pipelines and
``requirements.txt`` are those of the pyfabricops that runs it. Then, for
each environment a branch deploys to, with the credentials of
``.env.<environment>`` or ``.env``: that they sign in, in the tenant the
environment names, that its workspace is found, and that the environment
connected to Git is on its branch and folder, with Git credentials of the
service principal::

    pyfabricops cicd-check
    pyfabricops cicd-check --offline           # the files only
    pyfabricops cicd-check --environment prod --plan

An environment without credentials is skipped with a warning, not a
failure, so the files can be checked anywhere.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
import yaml
from dotenv import dotenv_values

from .._version import __version__
from .config import (
    CONFIG_NAME,
    GITHUB_DEPLOY,
    IDS_NAME,
    SOURCE_NAME,
    Environment,
    across_tenants,
    azure_pipelines_mismatch,
    github_pipeline_mismatch,
    parse,
    root,
)
from .credentials import CREDENTIALS, fabric_token, hide, keep_secret
from .scaffold import LEGACY, MARKED, PIPELINES, REQUIREMENTS
from .snapshot import has_items, record_problems

API = "https://api.fabric.microsoft.com/v1"
# The value environments.yml of pyfabricops-template held for a workspace.
PLACEHOLDER = "workspace-name-or-id"
PINNED = re.compile(r"^\s*pyfabricops\s*==\s*(\S+)", re.IGNORECASE)


@dataclass(frozen=True)
class Check:
    """The outcome of one check."""

    where: str
    name: str
    status: str  # pass, warn or fail
    detail: str


# The files ------------------------------------------------------------------


def placeholders(text: str) -> bool:
    """Whether a workspace of environments.yml is still a placeholder."""
    try:
        loaded = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return False
    environments = (
        loaded.get("environments") if isinstance(loaded, dict) else None
    )
    return isinstance(environments, dict) and any(
        isinstance(raw, dict)
        and str(raw.get("workspace", "")).startswith(PLACEHOLDER)
        for raw in environments.values()
    )


def check_versions(folder: Path) -> list[Check]:
    """Whether the pipelines and requirements.txt are of this pyfabricops."""
    checks: list[Check] = []
    for platform in PIPELINES.values():
        for path in platform:
            file = folder / path
            if not file.is_file():
                continue
            first = file.read_text(encoding="utf-8").partition("\n")[0]
            found = MARKED.match(first)
            if found is None:
                checks.append(
                    Check(
                        "repository",
                        path,
                        "warn",
                        "not written by pyfabricops cicd-init: run it to "
                        "write the pipelines of this version",
                    )
                )
            elif found.group(1) != __version__:
                checks.append(
                    Check(
                        "repository",
                        path,
                        "warn",
                        f"written by pyfabricops {found.group(1)}, this is "
                        f"{__version__}: run pyfabricops cicd-init to update",
                    )
                )
            else:
                checks.append(
                    Check("repository", path, "pass", f"of {__version__}")
                )
    file = folder / REQUIREMENTS
    if not file.is_file():
        checks.append(
            Check(
                "repository",
                REQUIREMENTS,
                "fail",
                "missing: the pipelines install pyfabricops from it; run "
                "pyfabricops cicd-init",
            )
        )
        return checks
    lines = file.read_text(encoding="utf-8").splitlines()
    pinned = next((m for m in map(PINNED.match, lines) if m), None)
    if any(re.match(r"^\s*pyfabricops\b", line) for line in lines):
        if pinned is not None and pinned.group(1) != __version__:
            checks.append(
                Check(
                    "repository",
                    REQUIREMENTS,
                    "warn",
                    f"the pipelines install pyfabricops {pinned.group(1)}, "
                    f"and {__version__} runs this check",
                )
            )
        else:
            checks.append(Check("repository", REQUIREMENTS, "pass", "ok"))
    else:
        checks.append(
            Check(
                "repository",
                REQUIREMENTS,
                "fail",
                "does not install pyfabricops: run pyfabricops cicd-init",
            )
        )
    return checks


def check_repository(
    folder: Path,
) -> tuple[list[Check], list[Environment]]:
    """The checks of the files, and the environments they give."""
    config_file = folder / CONFIG_NAME
    if not config_file.is_file():
        return [
            Check(
                "repository",
                CONFIG_NAME,
                "fail",
                f"none in {folder}: run pyfabricops cicd-init",
            )
        ], []
    text = config_file.read_text(encoding="utf-8-sig")
    try:
        environments = parse(text)
    except SystemExit as error:
        return [Check("repository", CONFIG_NAME, "fail", str(error))], []
    checks: list[Check] = []
    if placeholders(text):
        checks.append(
            Check(
                "repository",
                CONFIG_NAME,
                "fail",
                f"a workspace is still {PLACEHOLDER}: put the real ones",
            )
        )
    else:
        checks.append(Check("repository", CONFIG_NAME, "pass", "valid"))
    mismatch = azure_pipelines_mismatch(
        environments, folder / "azure-pipelines" / "deploy.yml"
    )
    if mismatch:
        checks.append(Check("repository", "azure-pipelines", "fail", mismatch))
    mismatch = github_pipeline_mismatch(environments, folder / GITHUB_DEPLOY)
    if mismatch:
        checks.append(
            Check("repository", "github-workflows", "fail", mismatch)
        )
    if across_tenants(environments):
        problems = record_problems(environments, folder)
        if problems:
            checks.append(
                Check("repository", IDS_NAME, "fail", " ".join(problems))
            )
        elif not has_items(folder):
            # Nothing to record yet: needed once dev commits an item.
            checks.append(
                Check(
                    "repository",
                    IDS_NAME,
                    "pass",
                    "no item in fabric-workspace yet: nothing to record; "
                    "run pyfabricops snapshot once dev commits one",
                )
            )
        else:
            checks.append(
                Check("repository", IDS_NAME, "pass", "every item recorded")
            )
    ignore = folder / ".gitignore"
    ignored = (
        ignore.read_text(encoding="utf-8").splitlines()
        if ignore.is_file()
        else []
    )
    if ".env" not in ignored or ".env.*" not in ignored:
        checks.append(
            Check(
                "repository",
                ".gitignore",
                "fail",
                "does not ignore .env and .env.*, which hold credentials",
            )
        )
    checks += check_versions(folder)
    legacy = [path for path in LEGACY if (folder / path).exists()]
    if legacy:
        checks.append(
            Check(
                "repository",
                "pyfabricops-template",
                "warn",
                f"{', '.join(legacy)} replaced by the pyfabricops command: "
                "delete them with git rm -r",
            )
        )
    return checks, environments


# The environments -----------------------------------------------------------


def credentials(name: str, folder: Path) -> tuple[dict[str, str], str]:
    """The credentials of an environment, and the file they come from."""
    for file in (folder / f".env.{name}", folder / ".env"):
        if file.is_file():
            values = {
                k: v
                for k, v in dotenv_values(file).items()
                if k in CREDENTIALS and v
            }
            if values:
                return values, file.name
    return {}, ""


@contextmanager
def using(values: Mapping[str, str]) -> Iterator[None]:
    """The process environment with these credentials, for a while."""
    saved = {k: os.environ.get(k) for k in CREDENTIALS}
    for key in CREDENTIALS:
        os.environ.pop(key, None)
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def fabric(path: str, token: str) -> requests.Response:
    """A GET of the Fabric API."""
    url = path if path.startswith("https://") else f"{API}{path}"
    return requests.get(
        url, headers={"Authorization": f"Bearer {token}"}, timeout=60
    )


def find_workspace(workspace: str, token: str) -> dict[str, Any] | None:
    """The workspace of a name or ID the service principal sees, if any."""
    url: str | None = "/workspaces"
    while url:
        response = fabric(url, token)
        if response.status_code != 200:
            raise RuntimeError(f"listing workspaces: {response.status_code}")
        content = response.json()
        for found in content.get("value") or []:
            if str(found.get("id", "")).lower() == workspace.lower() or (
                found.get("displayName") == workspace
            ):
                return dict(found)
        url = content.get("continuationUri")
    return None


def check_git(
    environment: Environment, workspace_id: str, token: str
) -> list[Check]:
    """The Git connection of the environment connected to Git."""
    where = environment.name
    response = fabric(f"/workspaces/{workspace_id}/git/connection", token)
    if response.status_code != 200:
        return [
            Check(where, "git", "fail", f"connection: {response.status_code}")
        ]
    content = response.json()
    if content.get("gitConnectionState") == "NotConnected":
        return [
            Check(
                where,
                "git",
                "fail",
                "the workspace is not connected: run pyfabricops git-connect",
            )
        ]
    details = content.get("gitProviderDetails") or {}
    checks: list[Check] = []
    branch = details.get("branchName")
    folder = str(details.get("directoryName") or "").strip("/")
    if environment.branches and branch not in environment.branches:
        checks.append(
            Check(
                where,
                "git",
                "fail",
                f"on branch {branch}, not {environment.branches[0]}",
            )
        )
    elif folder != SOURCE_NAME:
        checks.append(
            Check(
                where,
                "git",
                "fail",
                f"on folder {folder or '/'}, not {SOURCE_NAME}",
            )
        )
    else:
        checks.append(
            Check(where, "git", "pass", f"{branch}, folder {SOURCE_NAME}")
        )
    mine = fabric(f"/workspaces/{workspace_id}/git/myGitCredentials", token)
    source = mine.json().get("source") if mine.status_code == 200 else None
    if source == "ConfiguredConnection":
        checks.append(Check(where, "git credentials", "pass", "set"))
    else:
        checks.append(
            Check(
                where,
                "git credentials",
                "fail",
                f"{source or mine.status_code}: run pyfabricops git-connect",
            )
        )
    return checks


def run_plan(
    environment: Environment, values: Mapping[str, str], folder: Path
) -> Check:
    """pyfabricops deploy --plan for an environment deployed by the API."""
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "pyfabricops",
            "--root",
            str(folder),
            "deploy",
            "--environment",
            environment.name,
            "--plan",
        ],
        env={**os.environ, **values},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = (process.stdout + process.stderr).strip().splitlines()
    last = hide(output[-1]) if output else ""
    return Check(
        environment.name,
        "plan",
        "pass" if process.returncode == 0 else "fail",
        last,
    )


def check_environment(
    environment: Environment, plan: bool, folder: Path
) -> list[Check]:
    """The checks of one environment, with its own credentials."""
    where = environment.name
    values, source = credentials(where, folder)
    if len(values) < len(CREDENTIALS):
        return [
            Check(
                where,
                "credentials",
                "warn",
                f"none in .env.{where} or .env: its online checks skipped",
            )
        ]
    keep_secret(values["FAB_CLIENT_SECRET"])
    checks = [Check(where, "credentials", "pass", f"from {source}")]
    tenant = values["FAB_TENANT_ID"].strip().lower()
    if environment.tenant and tenant != environment.tenant:
        checks.append(
            Check(
                where,
                "tenant",
                "fail",
                f"the credentials of {source} are of another tenant",
            )
        )
        return checks
    checks.append(
        Check(
            where,
            "tenant",
            "pass" if environment.tenant else "warn",
            "matches" if environment.tenant else "not given: not checked",
        )
    )
    with using(values):
        try:
            token = fabric_token().value
        except SystemExit as error:
            checks.append(Check(where, "sign-in", "fail", str(error)))
            return checks
        checks.append(Check(where, "sign-in", "pass", "token issued"))
        try:
            workspace = find_workspace(environment.workspace, token)
        except (RuntimeError, requests.RequestException) as error:
            checks.append(Check(where, "workspace", "fail", hide(str(error))))
            return checks
        if workspace is None:
            checks.append(
                Check(
                    where,
                    "workspace",
                    "fail",
                    "not found, or the service principal has no role in it",
                )
            )
            return checks
        kind = "on a capacity" if workspace.get("capacityId") else "Pro"
        checks.append(Check(where, "workspace", "pass", f"found, {kind}"))
        if environment.git_connected:
            checks += check_git(environment, str(workspace["id"]), token)
        elif plan:
            checks.append(run_plan(environment, values, folder))
    return checks


def report(checks: Sequence[Check], say: Callable[[str], None]) -> int:
    """Print the checks; 1 when one failed."""
    marks = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}
    width = max((len(c.where) for c in checks), default=0)
    for check in checks:
        say(
            f"{marks[check.status]}  {check.where:<{width}}  "
            f"{check.name}: {hide(check.detail)}"
        )
    failed = sum(c.status == "fail" for c in checks)
    say(f"\n{failed} failed." if failed else "\nAll good.")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Check the repository and its environments; 1 when one fails."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Check a repository that deploys with pyfabricops, and "
        "its environments. Changes nothing.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="check the files only, and call nothing",
    )
    parser.add_argument("--environment", help="only this environment")
    parser.add_argument(
        "--plan",
        action="store_true",
        help="also run pyfabricops deploy --plan for each environment "
        "deployed through the API",
    )
    args = parser.parse_args(argv)
    if args.offline and args.plan:
        parser.error("--plan calls Fabric: not with --offline.")
    folder = root()
    checks, environments = check_repository(folder)
    if args.environment and args.environment not in {
        e.name for e in environments
    }:
        parser.error(f"no environment {args.environment} in {CONFIG_NAME}.")
    if not args.offline:
        for environment in environments:
            if args.environment and environment.name != args.environment:
                continue
            if not environment.branches and not args.environment:
                continue
            checks += check_environment(environment, args.plan, folder)
    return report(checks, print)
