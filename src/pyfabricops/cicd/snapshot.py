"""
Record the IDs of the workspace connected to Git, for the environments of
another tenant.

The items Fabric Git integration writes hold the IDs of dev, such as the
default lakehouse of a notebook. A run translates them into those of the
workspace it deploys to by reading dev, which the service principal of
another tenant cannot do. So the IDs of dev are recorded in the repository,
in ``fabric-workspace.ids.json``, beside ``environments.yml``, and the runs
of another tenant translate from that record, reading only their own
workspace: what reaches a client comes from the commit alone.

The record holds no secret, but the IDs of the workspace of dev, which are
the data of the client, as the rest of the repository is. Write it again,
and commit it, when an item is made, renamed or made again in dev:
``pyfabricops environments --check``, which the CI runs on every pull
request, and the deploy of another tenant stop while it misses an item of
``fabric-workspace``.

::

    pyfabricops snapshot           # write the record, with the credentials
                                   # of the environment connected to Git
    pyfabricops snapshot --check   # whether it fits the repository; calls
                                   # nothing
"""

from __future__ import annotations

import argparse
import json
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
from .credentials import check_tenant, hide, load_credentials


def has_items(folder: Path | None = None) -> bool:
    """Whether fabric-workspace holds an item."""
    items = (folder or root()) / SOURCE_NAME
    return items.is_dir() and any(items.rglob(".platform"))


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
    """What to do about a record that does not fit, and why."""
    names = ", ".join(e.name for e in needing)
    return (
        f"{names} translate the IDs of {source} from it, as they are in "
        f"another tenant: run pyfabricops snapshot, with the credentials of "
        f"{source}, and commit {IDS_NAME}."
    )


def record_problems(
    environments: Sequence[Environment] | None = None,
    folder: Path | None = None,
) -> list[str]:
    """
    What keeps the record from translating the IDs of dev, when an
    environment needs it; empty when none does, or the record fits every
    item of fabric-workspace. folder is the repository, by default the one
    the commands work on.
    """
    folder = folder or root()
    if environments is None:
        environments = read_all()
    needing = across_tenants(environments)
    if not needing or not has_items(folder):
        return []
    source = next(e.name for e in environments if e.git_connected)
    record, problems = read_record(folder)
    if not problems:
        problems = [
            f"{IDS_NAME}: {p}"
            for p in pf.snapshot_problems(record, folder / SOURCE_NAME)
        ]
    if problems:
        problems.append(_hint(needing, source))
    return problems


def load_record() -> Mapping[str, Any]:
    """The record, for a run of an environment of another tenant; exits
    when it does not fit the repository."""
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
    print(
        f"{IDS_NAME}: {verb}, {len(record['items'])} item(s) of "
        f"{environment.name}. Commit it."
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
        problems = record_problems(environments)
        for problem in problems:
            print(problem)
        if not problems and not has_items():
            print(
                f"No item in fabric-workspace yet: nothing to record. Run "
                f"pyfabricops snapshot once {connected.name} commits one."
            )
        elif not problems:
            print(f"{IDS_NAME}: every item of fabric-workspace is recorded.")
        return 1 if problems else 0
    return write_record(connected)
