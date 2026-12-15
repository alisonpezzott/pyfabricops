"""
Write the Fabric Apps of the workspace connected to Git into the repository.

Fabric Git integration does not see a Fabric App deployed again with
rayfin up: its definition changes, but Source control shows nothing to
commit. This command reads the definition of each app of the workspace and
writes it where Git integration keeps it, in fabric-workspace/::

    pyfabricops export-apps
    pyfabricops export-apps --apps order-risk
    pyfabricops export-apps --check

Commit what it wrote, and bring it to the branch of the environment as any
change. The .platform of an app already in the repository is kept, so its
logical ID stays. With --check, it writes nothing, and exits 1 when an app
of the workspace differs from the repository.
"""

from __future__ import annotations

import argparse
import base64
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyfabricops as pf

from .config import (
    Environment,
    git_environment,
    read_environment,
    source_folder,
)
from .credentials import check_tenant, hide, load_credentials


def app_folders(source: Path) -> dict[str, Path]:
    """The folder of each Fabric App of the repository, by display name."""
    found: dict[str, Path] = {}
    for platform in sorted(source.rglob(".platform")):
        metadata = json.loads(platform.read_text(encoding="utf-8-sig")).get(
            "metadata", {}
        )
        if metadata.get("type") == "AppBackend":
            found[str(metadata.get("displayName"))] = platform.parent
    return found


def files(definition: Mapping[str, Any]) -> dict[str, bytes]:
    """The files of a definition, by path, as Git integration writes them."""
    return {
        str(part["path"]): base64.b64decode(part["payload"])
        for part in definition.get("parts", [])
    }


def changes(
    folder: Path, wanted: Mapping[str, bytes]
) -> tuple[dict[str, bytes], list[Path]]:
    """
    What to write in an app folder, and what to delete from it.

    The .platform of an app already in the repository stays as it is.
    """
    keep = (folder / ".platform").is_file()
    write = {
        path: data
        for path, data in wanted.items()
        if not (keep and path == ".platform")
        and (
            not (folder / path).is_file()
            or (folder / path).read_bytes() != data
        )
    }
    stale = [
        file
        for file in sorted(folder.rglob("*"))
        if file.is_file()
        and file.name != ".platform"
        and file.relative_to(folder).as_posix() not in wanted
    ]
    return write, stale


def environment_of(name: str | None) -> Environment:
    """The environment connected to Git: the one given, or the only one."""
    environment = read_environment(name) if name else git_environment()
    if environment is None or not environment.git_connected:
        raise SystemExit(
            "No environment of environments.yml connected to Git"
            + (f" named {name}." if name else ".")
        )
    return environment


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Export the Fabric Apps; 0 when the repository has them as they are."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Write the Fabric Apps of the workspace connected to Git "
        "into the repository.",
    )
    parser.add_argument(
        "--environment",
        help="the environment connected to Git; default: the one of "
        "environments.yml",
    )
    parser.add_argument(
        "--apps", help="the apps to export, by name, comma separated"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 when an app differs from the repository",
    )
    args = parser.parse_args(argv)
    environment = environment_of(args.environment)
    load_credentials(environment.name)
    check_tenant(environment)
    pf.set_auth_provider("env")
    workspace_id = pf.resolve_workspace(environment.workspace)
    if workspace_id is None:
        raise SystemExit(f"Workspace {environment.workspace} not found.")
    listed = pf.api_request(
        f"/workspaces/{workspace_id}/items",
        params={"type": "AppBackend"},
        return_result=True,
    )
    if not listed.success:
        raise SystemExit(f"Could not list the apps: {hide(str(listed.error))}")
    apps = list((listed.data or {}).get("value", []))
    if args.apps:
        names = {name.strip() for name in args.apps.split(",")}
        missing = names - {str(app["displayName"]) for app in apps}
        if missing:
            raise SystemExit(
                f"{environment.name} has no app {', '.join(sorted(missing))}."
            )
        apps = [app for app in apps if app["displayName"] in names]
    if not apps:
        print(f"{environment.name} has no Fabric App.")
        return 0

    source = source_folder()
    folders = app_folders(source)
    differ = False
    for app in apps:
        name = str(app["displayName"])
        read = pf.api_request(
            f"/workspaces/{workspace_id}/items/{app['id']}/getDefinition",
            method="post",
            support_lro=True,
            return_result=True,
        )
        if not read.success or not read.data:
            raise SystemExit(f"{name}: {hide(str(read.error))}")
        folder = folders.get(name, source / f"{name}.AppBackend")
        write, stale = changes(folder, files(read.data["definition"]))
        if not write and not stale:
            print(f"{name}.AppBackend: as in the repository.")
            continue
        differ = True
        for path in write:
            print(f"{name}.AppBackend: {path}")
        for file in stale:
            print(f"{name}.AppBackend: {file.relative_to(folder)} (deleted)")
        if args.check:
            continue
        for path, data in write.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(data)
        for file in stale:
            file.unlink()
    if args.check:
        return 1 if differ else 0
    if differ:
        print(
            f"Commit {source.name}/ and bring it to the branch of "
            f"{environment.name}."
        )
    return 0
