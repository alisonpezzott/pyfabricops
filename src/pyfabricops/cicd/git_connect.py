"""
Connect the workspace of the environment connected to Git to the
repository, once: the source control connection, the Git connection of
the workspace, the Git credentials of you and of the service principal,
and the first commit or update::

    pyfabricops git-connect
    pyfabricops git-connect --owner <object ID of a user>
    pyfabricops git-connect --connection <name or ID>
    pyfabricops git-connect --service-principal

The repository is the remote origin of the Git checkout, its branch the
one environments.yml gives the environment, and its folder
fabric-workspace. The branch must be pushed already.

It signs you in through the browser and does it as you, an Admin of the
workspace, as Fabric requires to connect one to Git. The service
principal of .env.<environment> needs no more than Contributor: it only
gets Git credentials of its own, so that a run of the branch can update
the workspace.

Fabric reaches the repository through a source control connection. It
takes the one, among those you can use, that points at the repository, or
creates one, which you own:

- for Azure DevOps, with the credentials of the service principal, which
  must be a user of the organization with access to the repository;
- for GitHub, with a fine-grained token that can read and write the
  contents of the repository: GITHUB_TOKEN, from the environment or
  .env, or asked for without echo. GitHub has no API to make one.

The service principal is made a user of the connection, and --owner makes
other people owners of it too, so that they can renew the token. Then it
connects the workspace with that connection as your Git credentials and
those of the service principal, and brings both sides together: the items
of the workspace are committed to the branch when the branch has none,
and the workspace is updated from the branch otherwise. Run it again at
any time: what is done already is left as it is.

``--service-principal`` does it all as the service principal instead,
with no browser: it must then be an Admin of the workspace, and owns the
connection it creates.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import pyfabricops as pf

from . import provision
from .config import SOURCE_NAME, Environment, root
from .credentials import (
    check_tenant,
    console,
    keep_secret,
    load_credentials,
    read_secret,
)
from .git_credentials import (
    choose,
    explain,
    git_status,
    matching,
    target,
)
from .workspace import update_from_git

TOKEN = "GITHUB_TOKEN"

_GITHUB = re.compile(
    r"^(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:"
    r"|ssh://git@github\.com/)"
    r"(?P<owner>[^/]+)/(?P<repository>[^/]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_AZURE = (
    re.compile(
        r"^https://(?:[^@/]+@)?dev\.azure\.com/(?P<organization>[^/]+)/"
        r"(?P<project>[^/]+)/_git/(?P<repository>[^/]+?)/?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:git@)?ssh\.dev\.azure\.com:v3/(?P<organization>[^/]+)/"
        r"(?P<project>[^/]+)/(?P<repository>[^/]+?)/?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^https://(?P<organization>[^./]+)\.visualstudio\.com/"
        r"(?:DefaultCollection/)?(?P<project>[^/]+)/_git/"
        r"(?P<repository>[^/]+?)/?$",
        re.IGNORECASE,
    ),
    # A repository of the name of its project: Azure DevOps leaves the
    # project out of its URL.
    re.compile(
        r"^https://(?:[^@/]+@)?dev\.azure\.com/(?P<organization>[^/]+)/"
        r"_git/(?P<repository>[^/]+?)/?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^https://(?P<organization>[^./]+)\.visualstudio\.com/"
        r"(?:DefaultCollection/)?_git/(?P<repository>[^/]+?)/?$",
        re.IGNORECASE,
    ),
)


@dataclass(frozen=True)
class Repository:
    """A Git repository, as Fabric names it."""

    # GitHub or AzureDevOps, as gitProviderType.
    provider: str
    # The gitProviderDetails of a connection to it, without branch and
    # folder.
    details: Mapping[str, str]

    @property
    def url(self) -> str:
        """Its URL, as the path of a source control connection."""
        d = {k: urllib.parse.quote(v) for k, v in self.details.items()}
        if self.provider == "GitHub":
            return f"https://github.com/{d['ownerName']}/{d['repositoryName']}"
        return (
            f"https://dev.azure.com/{d['organizationName']}/"
            f"{d['projectName']}/_git/{d['repositoryName']}"
        )

    @property
    def label(self) -> str:
        """Its name, for a connection and a message."""
        return "/".join(self.details.values())


def parse_remote(url: str) -> Repository:
    """The repository of a remote URL of GitHub or Azure DevOps."""
    url = url.strip()
    found = _GITHUB.match(url)
    if found:
        return Repository(
            "GitHub",
            {
                "ownerName": found["owner"],
                "repositoryName": found["repository"],
            },
        )
    for pattern in _AZURE:
        found = pattern.match(url)
        if found:
            return Repository(
                "AzureDevOps",
                {
                    "organizationName": found["organization"],
                    "projectName": urllib.parse.unquote(
                        found.groupdict().get("project") or found["repository"]
                    ),
                    "repositoryName": found["repository"],
                },
            )
    raise SystemExit(
        f"{url} is not a repository of GitHub or Azure DevOps, the two Fabric "
        "connects to: give the URL of one with --repository."
    )


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run git in the repository."""
    return subprocess.run(
        ["git", *args],
        cwd=root(),
        capture_output=True,
        text=True,
        check=False,
    )


def origin() -> str:
    """The URL of the remote origin of the checkout."""
    found = git("remote", "get-url", "origin")
    if found.returncode != 0:
        raise SystemExit(
            "The repository has no remote origin: push it first, or give "
            "its URL with --repository."
        )
    return found.stdout.strip()


def branch_of(environment: Environment) -> str:
    """The branch the workspace follows: the one of the environment."""
    branches = [b for b in environment.branches if not set(b) & set("*?[")]
    if not branches:
        raise SystemExit(
            f"{environment.where}: no branch by name, which the workspace "
            "would follow."
        )
    return branches[0]


def pushed(branch: str) -> bool:
    """Whether the remote origin has the branch."""
    found = git("ls-remote", "--heads", "origin", branch)
    return found.returncode == 0 and bool(found.stdout.strip())


def has_items(branch: str) -> bool:
    """Whether the branch, on origin, holds items in fabric-workspace."""
    git("fetch", "--quiet", "origin", branch)
    found = git(
        "ls-tree", "-r", "--name-only", f"origin/{branch}", "--", SOURCE_NAME
    )
    return any(
        line.endswith("/.platform") for line in found.stdout.splitlines()
    )


def call(
    method: Literal["get", "post", "patch", "delete"],
    endpoint: str,
    payload: Mapping[str, Any] | None = None,
    *,
    lro: bool = False,
) -> Any:
    """Call Fabric; stop with what it answered when it fails."""
    result = pf.api_request(
        endpoint,
        method=method,
        payload=dict(payload) if payload is not None else None,
        support_lro=lro,
        return_result=True,
    )
    if not result.success:
        raise SystemExit(f"Fabric refused it: {explain(result.error)}")
    return result.data


def token() -> str:
    """A GitHub token: GITHUB_TOKEN, or asked for without echo."""
    value = os.environ.get(TOKEN, "").strip()
    if not value and console():
        print(
            "Fabric reaches GitHub with a fine-grained token that can read "
            "and write the contents of the repository (GitHub > Settings > "
            "Developer settings > Fine-grained tokens)."
        )
        value = read_secret(f"{TOKEN} (not shown): ")
    if not value:
        raise SystemExit(
            f"No {TOKEN}, and no terminal to ask for it: run this in a "
            f"terminal, or set {TOKEN} in the environment or in .env."
        )
    keep_secret(value)
    return value


def connection_payload(repository: Repository) -> dict[str, Any]:
    """What Fabric needs to create a connection to the repository."""
    if repository.provider == "GitHub":
        kind = "GitHubSourceControl"
        credentials: dict[str, Any] = {"credentialType": "Key", "key": token()}
    else:
        kind = "AzureDevOpsSourceControl"
        credentials = {
            "credentialType": "ServicePrincipal",
            "tenantId": os.environ["FAB_TENANT_ID"],
            "servicePrincipalClientId": os.environ["FAB_CLIENT_ID"],
            "servicePrincipalSecret": os.environ["FAB_CLIENT_SECRET"],
        }
    provider = "GitHub" if repository.provider == "GitHub" else "Azure DevOps"
    return {
        "connectivityType": "ShareableCloud",
        "displayName": f"{provider} {repository.label}",
        "connectionDetails": {
            "type": kind,
            "creationMethod": f"{kind}.Contents",
            "parameters": [
                {"dataType": "Text", "name": "url", "value": repository.url}
            ],
        },
        "privacyLevel": "Organizational",
        "credentialDetails": {
            "singleSignOnType": "None",
            "connectionEncryption": "NotEncrypted",
            "credentials": credentials,
        },
    }


def share(
    connection_id: str,
    principal_id: str,
    kind: Literal["User", "ServicePrincipal"],
    role: Literal["Owner", "User"],
) -> str:
    """
    Give someone a role on a connection, unless they have one already;
    what happened, in a few words.
    """
    roles = pf.api_request(
        f"/connections/{connection_id}/roleAssignments", return_result=True
    )
    data = roles.data if roles.success else None
    listed = (
        data
        if isinstance(data, list)
        else (data or {}).get("value", [])
        if isinstance(data, dict)
        else []
    )
    if any(
        str((r.get("principal") or {}).get("id", "")).lower()
        == principal_id.lower()
        for r in listed
    ):
        return "had a role already"
    result = pf.api_request(
        f"/connections/{connection_id}/roleAssignments",
        method="post",
        payload={
            "principal": {"id": principal_id, "type": kind},
            "role": role,
        },
        return_result=True,
    )
    if result.success:
        return f"made {role.lower()}"
    if result.status_code == 409:
        return "had a role already"
    return f"not made {role.lower()}: {explain(result.error)}"


def connection_for(
    repository: Repository, given: str | None, owners: Sequence[str]
) -> Mapping[str, Any]:
    """
    The source control connection to the repository, made if missing,
    with each of ``owners`` (object IDs of users) as an owner of it.
    """
    connections = pf.list_connections(df=False) or []
    if given or matching(connections, repository.url):
        connection = choose(given, connections, repository.url)
        print(f"Connection {connection.get('displayName')}: found.")
    else:
        connection = call(
            "post", "/connections", connection_payload(repository)
        )
        print(f"Connection {connection.get('displayName')}: created.")
    for owner in owners:
        said = share(str(connection["id"]), owner, "User", "Owner")
        print(f"  {owner}: {said}.")
    return connection


def wanted(repository: Repository, branch: str) -> dict[str, str]:
    """The gitProviderDetails the workspace should have."""
    return {
        "gitProviderType": repository.provider,
        **repository.details,
        "branchName": branch,
        "directoryName": f"/{SOURCE_NAME}",
    }


def differences(
    current: Mapping[str, Any], expected: Mapping[str, str]
) -> list[str]:
    """What differs between two Git connections of a workspace."""
    found = []
    for key, value in expected.items():
        have = str(current.get(key) or "")
        if key == "directoryName":
            same = have.strip("/") == value.strip("/")
        else:
            same = have.lower() == value.lower()
        if not same:
            found.append(f"{key} {have or '(none)'}, not {value}")
    return found


def initialize(
    workspace_id: str, environment: str, branch: str, commit: bool
) -> int:
    """Bring a newly connected workspace and its branch together."""
    remote_items = has_items(branch)
    strategy = "PreferRemote" if remote_items else "PreferWorkspace"
    data = (
        call(
            "post",
            f"/workspaces/{workspace_id}/git/initializeConnection",
            {"initializationStrategy": strategy},
            lro=True,
        )
        or {}
    )
    action = data.get("requiredAction") or "None"
    if action == "CommitToGit":
        if not commit:
            print(
                f"{environment}: its items are not committed yet "
                "(--no-commit): commit them from Source control."
            )
            return 0
        call(
            "post",
            f"/workspaces/{workspace_id}/git/commitToGit",
            {
                "mode": "All",
                "workspaceHead": data.get("workspaceHead"),
                "comment": f"Commit the items of {environment}",
            },
            lro=True,
        )
        print(f"{environment}: its items are committed to {branch}.")
        return 0
    if action == "UpdateFromGit":
        print(f"{environment}: updating the workspace from {branch}...")
        return update_from_git(
            workspace_id, environment, apply=True, strict=True
        )
    print(f"{environment}: the workspace and {branch} are together already.")
    return 0


def connect(
    environment: Environment,
    workspace_id: str,
    repository: Repository,
    branch: str,
    args: argparse.Namespace,
    who: str,
) -> tuple[Mapping[str, Any] | None, int]:
    """
    Connect the workspace to the branch as whoever is signed in, or give
    them Git credentials on it when it is connected already.

    Returns:
        The connection their Git credentials were pointed at, None when
        they worked already; and the exit code of the first sync.
    """
    expected = wanted(repository, branch)
    state = call("get", f"/workspaces/{workspace_id}/git/connection") or {}
    connected = state.get("gitConnectionState") != "NotConnected"
    if connected:
        found = differences(state.get("gitProviderDetails") or {}, expected)
        if found:
            raise SystemExit(
                f"{environment.name}: the workspace is connected to another "
                f"place ({'; '.join(found)}). Disconnect it in Workspace "
                "settings > Git integration, or fix environments.yml, and "
                "run this again."
            )
        print(
            f"{environment.name}: connected to {repository.label}, "
            f"{branch}, folder {SOURCE_NAME}, already."
        )
        ok, said = git_status(workspace_id)
        if ok:
            print(f"{environment.name}: {who} Git credentials work; {said}")
            return None, 0

    connection = connection_for(repository, args.connection, args.owner)
    credentials = {
        "source": "ConfiguredConnection",
        "connectionId": str(connection["id"]),
    }
    if connected:
        call(
            "patch",
            f"/workspaces/{workspace_id}/git/myGitCredentials",
            credentials,
        )
        print(f"{environment.name}: {who} Git credentials set.")
        return connection, 0
    try:
        call(
            "post",
            f"/workspaces/{workspace_id}/git/connect",
            {"gitProviderDetails": expected, "myGitCredentials": credentials},
        )
    except SystemExit as refused:
        said = str(refused)
        if any(
            code in said
            for code in ("InsufficientPrivileges", "Unauthorized", "Forbidden")
        ):
            raise SystemExit(
                "Fabric refused to connect the workspace to Git: that takes "
                "an Admin of the workspace."
            ) from None
        raise
    print(
        f"{environment.name}: connected to {repository.label}, "
        f"{branch}, folder {SOURCE_NAME}."
    )
    return connection, initialize(
        workspace_id, environment.name, branch, not args.no_commit
    )


def resolved(environment: Environment, who: str) -> str:
    """The ID of the workspace of the environment; stops when not found."""
    workspace_id = pf.resolve_workspace(environment.workspace)
    if workspace_id is None:
        raise SystemExit(
            f"Workspace {environment.workspace} not found, or {who} no "
            "access to it."
        )
    return str(workspace_id)


def check_service_principal(
    environment: Environment, workspace_id: str, connection_id: str | None
) -> int:
    """
    Give the service principal of .env Git credentials on the workspace
    when it has none that work, and read the Git status with them.
    """
    pf.set_auth_provider("env")
    ok, said = git_status(workspace_id)
    if not ok and connection_id:
        call(
            "patch",
            f"/workspaces/{workspace_id}/git/myGitCredentials",
            {"source": "ConfiguredConnection", "connectionId": connection_id},
        )
        print(
            f"{environment.name}: the Git credentials of the service principal set."
        )
        ok, said = git_status(workspace_id)
    if not ok:
        raise SystemExit(f"Connected, but the service principal: {said}")
    print(
        f"{environment.name}: the Git credentials of the service principal "
        f"work; {said}"
    )
    return 0


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Connect the workspace of the environment connected to Git."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Connect the workspace of the environment connected to "
        "Git to the repository, signed in as you, and give you and the "
        "service principal Git credentials on it.",
    )
    parser.add_argument(
        "--environment",
        help="the environment connected to Git; default: the one of "
        "environments.yml",
    )
    parser.add_argument(
        "--repository",
        help="the URL of the repository; default: the remote origin",
    )
    parser.add_argument(
        "--connection",
        help="the source control connection, by name or ID; default: the "
        "one that points at the repository, created when there is none",
    )
    parser.add_argument(
        "--owner",
        action="append",
        default=[],
        metavar="OBJECT_ID",
        help="the Entra object ID of a user to make an owner of the "
        "connection, such as to renew its token; repeatable",
    )
    parser.add_argument(
        "--no-commit",
        action="store_true",
        help="do not commit the items of the workspace to an empty branch",
    )
    parser.add_argument(
        "--service-principal",
        action="store_true",
        help="do it all as the service principal of .env, with no browser: "
        "it must be an Admin of the workspace, and owns the connection it "
        "creates",
    )
    parser.add_argument(
        "--another-account",
        action="store_true",
        help="open the browser to sign in, even when a sign-in is kept from "
        "an earlier run, such as to use another account",
    )
    args = parser.parse_args(argv)
    environment = target(args.environment)
    branch = branch_of(environment)
    repository = parse_remote(args.repository or origin())
    if not args.repository and not pushed(branch):
        raise SystemExit(
            f"origin has no branch {branch} yet: push it first "
            f"(git push -u origin {branch}), then run this again."
        )
    load_credentials(environment.name)
    check_tenant(environment)

    if args.service_principal:
        pf.set_auth_provider("env")
        workspace_id = resolved(environment, "the service principal has")
        _, code = connect(
            environment, workspace_id, repository, branch, args, "its"
        )
        if code:
            return code
        ok, said = git_status(workspace_id)
        if not ok:
            raise SystemExit(f"Connected, but {said}")
        print(f"{environment.name}: the Git credentials work; {said}")
        return 0

    person = provision.sign_in(environment.tenant, fresh=args.another_account)
    print(
        f"Signed in as {person.username} (--another-account to sign in as "
        "someone else)."
    )
    if environment.tenant and person.tenant != environment.tenant:
        raise SystemExit(
            f"{environment.where}: you signed in to another tenant than the "
            "one of the environment."
        )
    workspace_id = resolved(environment, "you have")
    connection, code = connect(
        environment, workspace_id, repository, branch, args, "your"
    )
    if code:
        return code
    if connection is None:
        # Your Git credentials worked already: the service principal gets
        # the connection they point at.
        mine = call("get", f"/workspaces/{workspace_id}/git/myGitCredentials")
        if (mine or {}).get("connectionId"):
            connection = {"id": mine["connectionId"]}
            for owner in args.owner:
                said = share(str(connection["id"]), owner, "User", "Owner")
                print(f"  {owner}: {said}.")
        else:
            connection = connection_for(
                repository, args.connection, args.owner
            )
    principal = provision.find_principal(os.environ["FAB_CLIENT_ID"])
    if principal is None or principal.object_id is None:
        print(
            "The service principal of .env is not in the tenant: it gets no "
            "role on the connection."
        )
    else:
        said = share(
            str(connection["id"]),
            principal.object_id,
            "ServicePrincipal",
            "User",
        )
        print(f"  {principal.name}: {said}.")
    return check_service_principal(
        environment, workspace_id, str(connection["id"])
    )
