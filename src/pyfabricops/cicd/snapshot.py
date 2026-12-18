"""
Record the IDs of the workspace connected to Git, for the environments of
another tenant.

The items Fabric Git integration writes hold the IDs of dev, such as the
default lakehouse of a notebook. A run translates them into those of the
workspace it deploys to by reading dev, which the service principal of
another tenant cannot do. So such a run translates them from a record of
the IDs of dev, ``fabric-workspace.ids.json``, and reads only its own
workspace.

The deploy pipeline makes the record in each run that needs it: a job with
the credentials of dev runs ``pyfabricops snapshot`` and hands the record
to the jobs of the other tenants, so nothing is to do by hand. A record
committed beside ``environments.yml`` is used instead, so that what
reaches a client comes from the commit alone; it must then be written
again, and committed, when an item is made, renamed or made again in dev:
``pyfabricops environments --check``, which the CI runs on every pull
request, and the deploy of another tenant stop while it misses an item of
``fabric-workspace``.

On your machine, ``pyfabricops deploy`` and ``cicd-check --plan`` for an
environment of another tenant make the record themselves from
``.env.<environment connected to Git>`` when the repository has none.

The record holds no secret, but the IDs of the workspace of dev, which are
the data of the client, as the rest of the repository is.

::

    pyfabricops snapshot           # write the record, with the credentials
                                   # of the environment connected to Git
    pyfabricops snapshot --check   # whether a committed record fits the
                                   # repository; calls nothing
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyfabricops as pf

from .config import (
    IDS_NAME,
    SOURCE_NAME,
    Environment,
    across_tenants,
    git_environment,
    ids_file,
    read_all,
    root,
    source_folder,
)
from .credentials import (
    CREDENTIALS,
    check_tenant,
    env_values,
    hide,
    load_credentials,
    using,
)

# What record_status() says of the record.
UNNEEDED = "unneeded"  # no environment of another tenant reads it
EMPTY = "empty"  # fabric-workspace holds no item yet
IN_RUN = "in-run"  # none committed: each run that needs it makes it
COMMITTED = "committed"  # committed, and read as it is


def has_items(folder: Path | None = None) -> bool:
    """Whether fabric-workspace holds an item."""
    items = (folder or root()) / SOURCE_NAME
    return items.is_dir() and any(items.rglob(".platform"))


def in_ci() -> bool:
    """Whether the command runs in a pipeline."""
    return (
        os.environ.get("GITHUB_ACTIONS") == "true"
        or os.environ.get("TF_BUILD") == "True"
    )


def read_record(folder: Path | None = None) -> tuple[Any, list[str]]:
    """The record, as JSON reads it, and what keeps it from being read."""
    file = (folder or root()) / IDS_NAME
    if not file.is_file():
        return None, [f"{IDS_NAME}: missing."]
    try:
        return json.loads(file.read_text(encoding="utf-8-sig")), []
    except ValueError as error:
        return None, [f"{IDS_NAME}: not JSON ({error})."]


def _hint(needing: Sequence[Environment], source: str) -> str:
    """What to do about a committed record that does not fit, and why."""
    names = ", ".join(e.name for e in needing)
    return (
        f"{names} translate the IDs of {source} from it, as they are in "
        f"another tenant: run pyfabricops snapshot, with the credentials of "
        f"{source}, and commit {IDS_NAME}; or delete it, and each run "
        "records the IDs of dev itself."
    )


def record_status(
    environments: Sequence[Environment] | None = None,
    folder: Path | None = None,
) -> tuple[str, list[str]]:
    """
    How the record stands, and what keeps a committed one from translating
    the IDs of dev: none when no environment needs it, when fabric-workspace
    holds no item, when none is committed (each run makes it), or when the
    committed one fits every item. folder is the repository, by default the
    one the commands work on.
    """
    folder = folder or root()
    if environments is None:
        environments = read_all()
    needing = across_tenants(environments)
    if not needing:
        return UNNEEDED, []
    if not (folder / IDS_NAME).is_file():
        return (IN_RUN if has_items(folder) else EMPTY), []
    source = next(e.name for e in environments if e.git_connected)
    record, problems = read_record(folder)
    if not problems:
        problems = [
            f"{IDS_NAME}: {p}"
            for p in pf.snapshot_problems(record, folder / SOURCE_NAME)
        ]
    if problems:
        problems.append(_hint(needing, source))
    return COMMITTED, problems


def record_problems(
    environments: Sequence[Environment] | None = None,
    folder: Path | None = None,
) -> list[str]:
    """What keeps a committed record from translating the IDs of dev."""
    return record_status(environments, folder)[1]


def record_from_dev(connected: Environment) -> Mapping[str, Any]:
    """
    Record the workspace connected to Git with its own credentials, those
    of .env.<environment>, for a local run of an environment of another
    tenant when the repository has no record. In a pipeline the record job
    hands the record over instead; exits when neither is there.
    """
    values = env_values(connected.name)
    if not all(values.get(name) for name in CREDENTIALS):
        where = (
            "the record job of the deploy pipeline should have handed it "
            "over: check that it ran"
            if in_ci()
            else f"give the credentials of {connected.name} in "
            f".env.{connected.name}, or run pyfabricops snapshot"
        )
        raise SystemExit(
            f"No {IDS_NAME}, from which the environments of another tenant "
            f"translate the IDs of {connected.name}: {where}."
        )
    print(
        f"Recording the IDs of {connected.name}, with the credentials of "
        f".env.{connected.name}..."
    )
    with using(values):
        check_tenant(connected)
        pf.set_auth_provider("env")
        try:
            record = pf.snapshot_workspace(
                connected.workspace, str(source_folder())
            )
        except (pf.ResourceNotFoundError, pf.RequestError) as error:
            raise SystemExit(hide(f"{connected.where}: {error}")) from None
    problems = pf.snapshot_problems(record, source_folder())
    if problems:
        raise SystemExit(
            "\n".join(
                [f"{connected.name}: {p}" for p in problems]
                + [
                    f"Those items of fabric-workspace are not in "
                    f"{connected.name}: update its workspace from Git first."
                ]
            )
        )
    return record


def load_record(connected: Environment) -> Mapping[str, Any]:
    """
    The record, for a run of an environment of another tenant: the one of
    the repository, or of the pipeline's record job, when there is one, and
    exits when it does not fit; otherwise made now from the credentials of
    dev on this machine.
    """
    if not ids_file().is_file():
        return record_from_dev(connected)
    problems = record_problems()
    if problems:
        raise SystemExit("\n".join(problems))
    record, _ = read_record()
    return record


def write_record(environment: Environment) -> int:
    """Record the workspace connected to Git; 0 when written."""
    load_credentials(environment.name)
    check_tenant(environment)
    pf.set_auth_provider("env")
    try:
        record = pf.snapshot_workspace(
            environment.workspace, str(source_folder())
        )
    except (pf.ResourceNotFoundError, pf.RequestError) as error:
        raise SystemExit(hide(f"{environment.where}: {error}")) from None
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    file = ids_file()
    before = file.read_text(encoding="utf-8") if file.is_file() else None
    if before == text:
        print(f"{IDS_NAME}: the items of {environment.name} are as recorded.")
        return 0
    # LF, as Git keeps it.
    with open(file, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    verb = "written" if before is None else "written again"
    after = (
        "for the environments of another tenant"
        if in_ci()
        else "Commit it, or leave it out and each run records it"
    )
    print(
        f"{IDS_NAME}: {verb}, {len(record['items'])} item(s) of "
        f"{environment.name}. {after}."
    )
    problems = pf.snapshot_problems(record, source_folder())
    for problem in problems:
        print(f"{IDS_NAME}: {problem}")
    if problems:
        print(
            f"Those items of fabric-workspace are not in {environment.name}: "
            "update the workspace from Git, then run pyfabricops snapshot "
            "again."
        )
        return 1
    return 0


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Write the record, or check it; 0 when it fits."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description=f"Write {IDS_NAME}, the IDs of the workspace connected "
        "to Git, from which the runs of the environments of another tenant "
        "translate them.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Tell whether the record fits the items of fabric-workspace, "
        "and call nothing.",
    )
    args = parser.parse_args(argv)
    connected = git_environment()
    if connected is None:
        raise SystemExit(
            "No environment is connected to Git: the items hold no ID of a "
            "workspace, and need no record."
        )
    if args.check:
        environments = read_all()
        if not across_tenants(environments):
            print(
                f"No environment is in another tenant than {connected.name}: "
                "no run reads the record."
            )
            return 0
        status, problems = record_status(environments)
        for problem in problems:
            print(problem)
        if status == EMPTY:
            print("No item in fabric-workspace yet: nothing to record.")
        elif status == IN_RUN:
            print(
                f"No {IDS_NAME} committed: each run of the deploy pipeline "
                f"records the IDs of {connected.name} for the environments of "
                "another tenant."
            )
        elif not problems:
            print(f"{IDS_NAME}: every item of fabric-workspace is recorded.")
        return 1 if problems else 0
    return write_record(connected)
