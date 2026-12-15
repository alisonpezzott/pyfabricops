"""
Give the service principal Git credentials of its own on the workspace
connected to Git, once, so that a run of its branch can update it.

Fabric keeps Git credentials per identity and per workspace: the
connection of the workspace to Git, made by whoever connected it, is not
the service principal's. Until it has its own, a run of the branch of the
environment connected to Git fails reading the Git status with
GitCredentialsNotConfigured. This command points the credentials of the
service principal of .env at a source control connection of the
repository of the workspace, and reads the Git status back with them::

    pyfabricops git-credentials
    pyfabricops git-credentials --connection <name or ID>
    pyfabricops git-credentials --check

Without --connection, it takes the source control connection, among those
the service principal is a user of, that points at the repository the
workspace is connected to. Run it with the .env of the service principal
of the pipeline of that environment, such as the one of the dev variable
group. Run it again when the pipeline uses another service principal, when
the workspace is connected to Git again, or when the connection is
deleted. When the token of the connection expires, renew it in the
connection: the credentials of the service principal stay as they are.
"""

from __future__ import annotations

import argparse
import urllib.parse
from collections.abc import Mapping, Sequence
from typing import Any

import pyfabricops as pf

from .config import Environment, git_environment, read_environment
from .credentials import check_tenant, hide, load_credentials

SOURCE_CONTROL = ("AzureDevOpsSourceControl", "GitHubSourceControl")
# What Fabric answers, and what to do about it.
KNOWN_ERRORS = {
    "GitCredentialsNotConfigured": (
        "the service principal has no Git credentials on the workspace yet."
    ),
    "DMTS_UserIsNotAllowedToAccessAzureKeyVaultConnectionErrorCode": (
        "the connection takes its credentials from Azure Key Vault, which "
        "the service principal may not read: give it access to the Azure "
        "Key Vault reference of the connection and to the secrets of the "
        "key vault (such as Key Vault Secrets User), or use a connection "
        "whose credentials it holds itself."
    ),
    "ConnectionNotFound": (
        "the service principal cannot use the connection: make it a user "
        "of it in Manage connections and gateways."
    ),
    "InsufficientPrivileges": (
        "the service principal may not change the Git settings of the "
        "workspace: make it a Contributor of it, at least."
    ),
}


def repository_url(details: Mapping[str, Any]) -> str | None:
    """The URL of the repository a workspace is connected to, if known."""
    provider = details.get("gitProviderType")
    if provider == "AzureDevOps":
        parts = [
            details.get("organizationName"),
            details.get("projectName"),
            details.get("repositoryName"),
        ]
        if all(parts):
            organization, project, repository = map(str, parts)
            return (
                f"https://dev.azure.com/{organization}/{project}"
                f"/_git/{repository}"
            )
    if provider == "GitHub":
        owner = details.get("ownerName")
        name = details.get("repositoryName")
        if owner and name:
            return f"https://github.com/{owner}/{name}"
    return None


def _normal(url: str) -> str:
    """A URL as two spellings of one repository compare equal."""
    url = urllib.parse.unquote(url).strip().lower().rstrip("/")
    return url.removesuffix(".git")


def matching(
    connections: Sequence[Mapping[str, Any]], url: str
) -> list[Mapping[str, Any]]:
    """The source control connections that point at a repository."""
    return [
        c
        for c in connections
        if (c.get("connectionDetails") or {}).get("type") in SOURCE_CONTROL
        and _normal(str((c.get("connectionDetails") or {}).get("path", "")))
        == _normal(url)
    ]


def explain(error: Any) -> str:
    """What went wrong, from an error of Fabric, fit for a public log."""
    text = str(error)
    for code, advice in KNOWN_ERRORS.items():
        if code in text:
            return f"{code}: {advice}"
    return hide(text)


def choose(
    connection: str | None,
    connections: Sequence[Mapping[str, Any]],
    url: str | None,
) -> Mapping[str, Any]:
    """The connection to point the credentials at; exits when unclear."""
    if connection:
        found = [
            c
            for c in connections
            if c.get("displayName") == connection
            or str(c.get("id", "")).lower() == connection.lower()
        ]
        if not found:
            raise SystemExit(
                f"No connection {connection} that the service principal "
                "may use: make it a user of it in Manage connections and "
                "gateways."
            )
        return found[0]
    if url is None:
        raise SystemExit(
            "Cannot tell the repository of the workspace: give the "
            "connection with --connection."
        )
    found = matching(connections, url)
    if len(found) == 1:
        return found[0]
    names = ", ".join(str(c.get("displayName")) for c in found)
    raise SystemExit(
        (
            f"{len(found)} source control connections point at {url}"
            f" ({names}): give one with --connection."
        )
        if found
        else (
            f"No source control connection the service principal may use "
            f"points at {url}. Create one in Manage connections and "
            "gateways (Azure DevOps source control or GitHub source "
            "control), make the service principal a user of it, and run "
            "this again."
        )
    )


def git_status(workspace_id: str) -> tuple[bool, str]:
    """Whether the Git status reads with the credentials, and what it says."""
    result = pf.api_request(
        f"/workspaces/{workspace_id}/git/status",
        support_lro=True,
        return_result=True,
    )
    if not result.success:
        return False, explain(result.error)
    status = result.data or {}
    local = [
        change
        for change in status.get("changes") or []
        if change.get("workspaceChange")
    ]
    behind = status.get("workspaceHead") != status.get("remoteCommitHash")
    return True, (
        f"{len(local)} change(s) not committed in the workspace; "
        + ("behind its branch." if behind else "on the commit of its branch.")
    )


def target(name: str | None) -> Environment:
    """The environment connected to Git: the one given, or the only one."""
    environment = read_environment(name) if name else git_environment()
    if environment is None:
        raise SystemExit(
            "No environment of environments.yml is connected to Git."
        )
    if not environment.git_connected:
        raise SystemExit(
            f"{environment.where}: not connected to Git; only the "
            "environment connected to Git needs Git credentials."
        )
    return environment


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Set up, or check, the Git credentials of the service principal."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Give the service principal Git credentials of its own "
        "on the workspace connected to Git.",
    )
    parser.add_argument(
        "--environment",
        help="the environment connected to Git; default: the one of "
        "environments.yml",
    )
    parser.add_argument(
        "--connection",
        help="the source control connection, by name or ID; default: the "
        "one that points at the repository of the workspace",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="only tell whether the credentials read the Git status",
    )
    args = parser.parse_args(argv)
    environment = target(args.environment)
    load_credentials(environment.name)
    check_tenant(environment)
    pf.set_auth_provider("env")
    workspace_id = pf.resolve_workspace(environment.workspace)
    if workspace_id is None:
        raise SystemExit(
            f"Workspace {environment.workspace} not found, or the service "
            "principal has no access to it."
        )
    workspace_id = str(workspace_id)

    ok, said = git_status(workspace_id)
    if ok:
        print(f"{environment.name}: the Git credentials work; {said}")
        return 0
    print(f"{environment.name}: {said}")
    if args.check:
        return 1

    connected = pf.api_request(
        f"/workspaces/{workspace_id}/git/connection", return_result=True
    )
    if not connected.success:
        raise SystemExit(
            f"Could not read the Git connection: {explain(connected.error)}"
        )
    details = (connected.data or {}).get("gitProviderDetails") or {}
    if (connected.data or {}).get("gitConnectionState") == "NotConnected":
        raise SystemExit(
            f"{environment.name}: the workspace is not connected to Git; "
            "connect it first (Workspace settings > Git integration)."
        )
    connections = pf.list_connections(df=False) or []
    connection = choose(args.connection, connections, repository_url(details))
    name = connection.get("displayName")
    print(
        f"Pointing the Git credentials of the service principal at {name}..."
    )
    updated = pf.api_request(
        f"/workspaces/{workspace_id}/git/myGitCredentials",
        method="patch",
        payload={
            "source": "ConfiguredConnection",
            "connectionId": str(connection["id"]),
        },
        return_result=True,
    )
    if not updated.success:
        raise SystemExit(f"Fabric refused it: {explain(updated.error)}")

    ok, said = git_status(workspace_id)
    if not ok:
        raise SystemExit(f"The credentials are set, but {said}")
    print(f"{environment.name}: the Git credentials work; {said}")
    return 0
