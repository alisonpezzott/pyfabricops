"""
What a run of the deploy pipeline deploys: to which environments, and in
each one the workspace, its apps, or both.

The environments are those of the branch (see environments.py). In each
one, a component is deployed when it is in the repository (an item of
fabric-workspace, an app with apps/<name>/package.json) and when it
changed since the last run of the pipeline that succeeded on this branch,
so that a change to an app costs no comparison of the workspace and a
change to the workspace installs no Node.js. That run is the base: not the
previous commit, since a deployment that failed leaves its change to the
next run. A change to environments.yml deploys only the environments, and
the apps, whose entry it changed.

Whenever the base is unknown, cannot be fetched or the change cannot be
read, every component of the environments is deployed: both deployments
compare with the target before they send anything, so too much costs time,
never correctness.

::

    pyfabricops resolve --branch main --base auto
    pyfabricops resolve --branch main --components all

It prints the plan, and writes it for the pipeline: the output matrix in
GitHub Actions, the output variables <env>_workspace and <env>_apps in
Azure Pipelines.

The environments of a wave after the first (``wave`` in environments.yml)
go in a matrix of their own in GitHub Actions, matrix_<n> and any_<n>, which
the job of that wave reads once the jobs of the waves before it succeeded.
Azure Pipelines orders the stages itself, from the list of its deploy
pipeline.

An environment of another tenant than the one connected to Git translates
the IDs of dev from fabric-workspace.ids.json. When the repository holds
none, the run records it: resolve says so (record, and record on each row
or <env>_record), and a job with the credentials of the environment
connected to Git (source) writes it with pyfabricops snapshot, as an
artifact the jobs of those environments download.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import urllib.parse
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .config import (
    CONFIG_NAME,
    IDS_NAME,
    SOURCE_NAME,
    App,
    Environment,
    across_tenants,
    for_branch,
    ids_file,
    parse,
    read_all,
    root,
    source_folder,
    waves,
)

# A change to any of these may change what any deployment does, such as
# the version of pyfabricops that requirements.txt pins.
EVERYTHING = (
    "requirements.txt",
    "pyproject.toml",
    "uv.lock",
    ".python-version",
    ".github/workflows/deploy.yml",
    "azure-pipelines/deploy.yml",
    # A repository made from pyfabricops-template, before it moves to the
    # commands of pyfabricops.
    "scripts/environments.py",
    "scripts/common.py",
)
# The record of the IDs of dev changes what an environment of another tenant
# gets.
WORKSPACE_PATHS = (f"{SOURCE_NAME}/", "scripts/deploy.py", IDS_NAME)
APP_SCRIPT = "scripts/deploy_app.py"
COMPONENTS = ("all", "workspace", "apps")


@dataclass(frozen=True)
class Target:
    """What a run deploys to one environment."""

    environment: str
    workspace: bool
    apps: tuple[str, ...]
    # The wave of the environment, from 1.
    wave: int = 1
    # Whether its deployment reads the record of the IDs of dev that the
    # run makes, as it is of another tenant and the repository has none.
    record: bool = False

    def as_row(self) -> dict[str, Any]:
        """The row of the matrix of GitHub Actions."""
        return {
            "environment": self.environment,
            "workspace": self.workspace,
            "apps": ",".join(self.apps),
            "record": self.record,
        }


@dataclass(frozen=True)
class Changes:
    """What changed since the base, or None for unknown: everything."""

    paths: frozenset[str] | None
    # The environments of the base, to compare entries with.
    before: Sequence[Environment] | None


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run git in the repository."""
    return subprocess.run(
        ["git", *args],
        cwd=root(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _get(url: str, token: str, scheme: str) -> Any:
    """The JSON of a GET to a REST API, with a token."""
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"{scheme} {token}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def github_base(branch: str) -> str | None:
    """The commit of the last run of this workflow pushed to the branch
    that succeeded, in GitHub Actions."""
    token = os.environ.get("GITHUB_TOKEN")
    repository = os.environ.get("GITHUB_REPOSITORY")
    # owner/repo/.github/workflows/deploy.yml@refs/heads/main
    workflow = os.environ.get("GITHUB_WORKFLOW_REF", "").split("@")[0]
    if not (token and repository and workflow):
        return None
    query = urllib.parse.urlencode(
        {"branch": branch, "event": "push", "status": "success", "per_page": 1}
    )
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    url = (
        f"{api}/repos/{repository}/actions/workflows/"
        f"{workflow.rsplit('/', 1)[-1]}/runs?{query}"
    )
    runs = _get(url, token, "Bearer").get("workflow_runs") or []
    return str(runs[0]["head_sha"]) if runs else None


def azure_base(branch: str) -> str | None:
    """The commit of the last build of this pipeline triggered by a push to
    the branch that succeeded, in Azure Pipelines."""
    token = os.environ.get("SYSTEM_ACCESSTOKEN")
    collection = os.environ.get("SYSTEM_COLLECTIONURI")
    project = os.environ.get("SYSTEM_TEAMPROJECT")
    definition = os.environ.get("SYSTEM_DEFINITIONID")
    if not (token and collection and project and definition):
        return None
    query = urllib.parse.urlencode(
        {
            "definitions": definition,
            "branchName": f"refs/heads/{branch}",
            "statusFilter": "completed",
            "resultFilter": "succeeded",
            "reasonFilter": "individualCI,batchedCI",
            "queryOrder": "finishTimeDescending",
            "$top": 1,
            "api-version": "7.1",
        }
    )
    url = (
        f"{collection.rstrip('/')}/{urllib.parse.quote(project)}"
        f"/_apis/build/builds?{query}"
    )
    builds = _get(url, token, "Bearer").get("value") or []
    return str(builds[0]["sourceVersion"]) if builds else None


def find_base(branch: str) -> str | None:
    """The base of the run, from the API of the pipeline, or None."""
    try:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            return github_base(branch)
        if os.environ.get("TF_BUILD") == "True":
            return azure_base(branch)
    except (OSError, ValueError, KeyError) as error:
        print(f"Could not find the last successful run: {error}.")
    return None


def changes(base: str | None) -> Changes:
    """What changed between the base and HEAD, or unknown."""
    if not base:
        print("No successful run of this branch yet: everything is deployed.")
        return Changes(None, None)
    if git("cat-file", "-e", f"{base}^{{commit}}").returncode != 0:
        fetched = git("fetch", "--no-tags", "--depth=1", "origin", base)
        if fetched.returncode != 0:
            print(f"Could not fetch {base[:12]}: everything is deployed.")
            return Changes(None, None)
    diff = git("diff", "--name-only", base, "HEAD")
    if diff.returncode != 0:
        print(f"Could not compare with {base[:12]}: everything is deployed.")
        return Changes(None, None)
    paths = frozenset(line for line in diff.stdout.splitlines() if line)
    before: Sequence[Environment] | None = None
    if CONFIG_NAME in paths:
        shown = git("show", f"{base}:{CONFIG_NAME}")
        if shown.returncode == 0:
            try:
                before = parse(shown.stdout)
            except SystemExit:
                before = None
    print(f"{len(paths)} file(s) changed since {base[:12]}.")
    return Changes(paths, before)


def _workspace_entry(environment: Environment) -> tuple[Any, ...]:
    """What of an environment its workspace deployment depends on."""
    return (
        environment.workspace,
        environment.tenant,
        environment.git_connected,
        environment.value_set,
        {k: dict(v) for k, v in environment.parameters.items()},
        dict(environment.connections),
        tuple(p.pattern for p in environment.keep),
    )


def _app_entry(environment: Environment, app: App) -> tuple[Any, ...]:
    """What of an environment the deployment of an app depends on."""
    return (
        environment.tenant,
        app.item,
        app.workspace,
        dict(app.semantic_models),
    )


def has_items() -> bool:
    """Whether fabric-workspace holds an item to deploy."""
    return any(source_folder().rglob(".platform"))


def _under(paths: Iterable[str], prefixes: Sequence[str]) -> bool:
    """Whether a path is one of, or under one of, the prefixes."""
    return any(p == x or p.startswith(x) for p in paths for x in prefixes)


def plan(
    environments: Sequence[Environment],
    found: Changes,
    components: str,
    branch: str,
    items: bool,
) -> list[Target]:
    """What to deploy to each environment of the branch."""
    targets: list[Target] = []
    paths = found.paths
    everything = paths is None or _under(paths, EVERYTHING)
    before = {e.name: e for e in found.before or ()}
    config_changed = paths is not None and CONFIG_NAME in paths
    for environment in environments:
        previous = before.get(environment.name)
        # An entry that is new to this branch, or a file that cannot be
        # compared, deploys the whole environment.
        new = config_changed and (
            previous is None or not previous.deploys(branch)
        )
        workspace = items and components in ("all", "workspace")
        if workspace and not (everything or new):
            assert paths is not None
            workspace = _under(paths, WORKSPACE_PATHS) or (
                previous is not None
                and _workspace_entry(previous) != _workspace_entry(environment)
            )
        apps: list[str] = []
        for name, app in environment.apps.items():
            if components == "workspace" or not app.present:
                continue
            if everything or new or components != "all":
                apps.append(name)
                continue
            assert paths is not None
            old = previous.apps.get(name) if previous else None
            if (
                _under(paths, (f"apps/{name}/", APP_SCRIPT))
                or (config_changed and old is None)
                or (
                    old is not None
                    and previous is not None
                    and _app_entry(previous, old)
                    != _app_entry(environment, app)
                )
            ):
                apps.append(name)
        if workspace or apps:
            targets.append(
                Target(
                    environment.name, workspace, tuple(apps), environment.wave
                )
            )
    return targets


def with_record(
    targets: Sequence[Target], environments: Sequence[Environment]
) -> tuple[list[Target], str | None]:
    """
    The targets, those of another tenant marked when the run records the
    IDs of dev for them, and the environment connected to Git that the
    record is read from, when there is one to make.

    A record in the repository is used as it is: the run makes none.
    """
    across = {e.name for e in across_tenants(environments)}
    if not across or ids_file().is_file():
        return list(targets), None
    marked = [
        replace(t, record=True)
        if t.workspace and t.environment in across
        else t
        for t in targets
    ]
    if not any(t.record for t in marked):
        return marked, None
    source = next(e.name for e in environments if e.git_connected)
    return marked, source


def publish(
    targets: Sequence[Target],
    environments: Sequence[str],
    later_waves: Sequence[int] = (),
    source: str | None = None,
) -> None:
    """
    Write the plan where the pipeline reads it. In GitHub Actions, the
    targets of wave 1 are matrix and any, and those of each later wave of
    the file, matrix_<n> and any_<n>, written even when empty, as the job
    of every wave reads its own.
    """
    by_name = {t.environment: t for t in targets}
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as file:
            for wave in (1, *(w for w in later_waves if w > 1)):
                rows = [t.as_row() for t in targets if t.wave == wave]
                suffix = "" if wave == 1 else f"_{wave}"
                matrix = {"include": rows}
                file.write(f"matrix{suffix}={json.dumps(matrix)}\n")
                file.write(f"any{suffix}={'true' if rows else 'false'}\n")
            file.write(f"record={'true' if source else 'false'}\n")
            file.write(f"source={source or ''}\n")
    if os.environ.get("TF_BUILD") == "True":
        print(
            "##vso[task.setvariable variable=record;isOutput=true]"
            f"{'true' if source else 'false'}"
        )
        for name in environments:
            target = by_name.get(name)
            key = name.replace("-", "_")
            workspace = "true" if target and target.workspace else "false"
            apps = ",".join(target.apps) if target else ""
            record = "true" if target and target.record else "false"
            for variable, value in (
                (f"{key}_workspace", workspace),
                (f"{key}_apps", apps),
                (f"{key}_record", record),
            ):
                print(
                    f"##vso[task.setvariable variable={variable};"
                    f"isOutput=true]{value}"
                )


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Print and publish what a run deploys."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Tell what a run of the deploy pipeline deploys.",
    )
    parser.add_argument("--branch", required=True)
    parser.add_argument(
        "--base",
        default="auto",
        help="the commit of the last successful run; auto asks the API of "
        "the pipeline; none deploys everything",
    )
    parser.add_argument(
        "--components",
        choices=COMPONENTS,
        default="all",
        help="what a manual run deploys; all compares with the base",
    )
    parser.add_argument(
        "--manual",
        action="store_true",
        help="a manual run: every component asked for, with no base",
    )
    args = parser.parse_args(argv)
    branch = args.branch.removeprefix("refs/heads/")
    environments = for_branch(branch)
    later = [w for w in waves(read_all()) if w > 1]
    if not environments:
        print(f"Branch {branch} deploys to no environment.")
        publish([], [], later)
        return 0
    if args.manual:
        found = Changes(None, None)
    elif args.base == "auto":
        found = changes(find_base(branch))
    elif args.base == "none":
        found = Changes(None, None)
    else:
        found = changes(args.base)
    targets = plan(environments, found, args.components, branch, has_items())
    targets, source = with_record(targets, read_all())
    if source:
        print(
            f"The run records the IDs of {source} for the environments of "
            "another tenant, as the repository has no "
            "fabric-workspace.ids.json."
        )
    for environment in sorted(environments, key=lambda e: (e.wave, e.name)):
        name = environment.name
        if environment.wave > 1:
            name = f"{name} (wave {environment.wave})"
        target = next(
            (t for t in targets if t.environment == environment.name), None
        )
        if target is None:
            print(f"{name}: nothing changed.")
            continue
        parts = (["workspace"] if target.workspace else []) + [
            f"app {app}" for app in target.apps
        ]
        print(f"{name}: {', '.join(parts)}.")
    publish(targets, [e.name for e in environments], later, source)
    return 0
