"""Tests of git_connect.py: pyfabricops git-connect, without Fabric."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pyfabricops.cicd import config, credentials, git_connect
from pyfabricops.cicd.config import parse
from pyfabricops.cicd.git_connect import (
    Repository,
    branch_of,
    connection_payload,
    differences,
    parse_remote,
    token,
    wanted,
)
from pyfabricops.cicd.provision import Person, Principal

GITHUB = Repository(
    "GitHub", {"ownerName": "contoso", "repositoryName": "sales"}
)
AZURE = Repository(
    "AzureDevOps",
    {
        "organizationName": "contoso",
        "projectName": "Sales Project",
        "repositoryName": "sales",
    },
)
CONFIG = """
environments:
  dev: { workspace: Sales-DEV, branch: develop, gitConnected: true }
  prod: { workspace: Sales-PRD, branch: main }
"""


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/contoso/sales",
        "https://github.com/contoso/sales.git",
        "https://someone@github.com/contoso/sales/",
        "git@github.com:contoso/sales.git",
        "ssh://git@github.com/contoso/sales.git",
    ],
)
def test_a_github_remote(url: str) -> None:
    assert parse_remote(url) == GITHUB


@pytest.mark.parametrize(
    "url",
    [
        "https://dev.azure.com/contoso/Sales%20Project/_git/sales",
        "https://contoso@dev.azure.com/contoso/Sales%20Project/_git/sales",
        "git@ssh.dev.azure.com:v3/contoso/Sales%20Project/sales",
        "https://contoso.visualstudio.com/Sales%20Project/_git/sales",
        "https://contoso.visualstudio.com/DefaultCollection/"
        "Sales%20Project/_git/sales",
    ],
)
def test_an_azure_devops_remote(url: str) -> None:
    assert parse_remote(url) == AZURE


@pytest.mark.parametrize(
    "url",
    [
        "https://dev.azure.com/contoso/_git/sales",
        "https://contoso@dev.azure.com/contoso/_git/sales",
        "https://contoso.visualstudio.com/_git/sales",
    ],
)
def test_a_repository_of_the_name_of_its_project(url: str) -> None:
    """Azure DevOps leaves the project out of the URL of such a one."""
    repository = parse_remote(url)
    assert repository.details == {
        "organizationName": "contoso",
        "projectName": "sales",
        "repositoryName": "sales",
    }
    assert repository.url == "https://dev.azure.com/contoso/sales/_git/sales"


def test_another_remote_stops() -> None:
    with pytest.raises(SystemExit, match="GitHub or Azure DevOps"):
        parse_remote("https://gitlab.com/contoso/sales")


def test_the_url_of_a_repository_is_that_of_its_connection() -> None:
    assert GITHUB.url == "https://github.com/contoso/sales"
    assert AZURE.url == (
        "https://dev.azure.com/contoso/Sales%20Project/_git/sales"
    )


def test_the_branch_is_the_first_one_by_name() -> None:
    (environment,) = parse(
        "environments:\n  dev: { workspace: W, branch: [feature/*, develop],"
        " gitConnected: true }\n"
    )
    assert branch_of(environment) == "develop"
    (globbed,) = parse(
        "environments:\n  dev: { workspace: W, branch: feature/*,"
        " gitConnected: true }\n"
    )
    with pytest.raises(SystemExit, match="no branch by name"):
        branch_of(globbed)


def test_a_connection_of_the_same_place_has_no_difference() -> None:
    current = {
        "gitProviderType": "GitHub",
        "ownerName": "Contoso",
        "repositoryName": "sales",
        "branchName": "develop",
        "directoryName": "fabric-workspace/",
    }
    assert differences(current, wanted(GITHUB, "develop")) == []
    assert differences(current, wanted(GITHUB, "main")) == [
        "branchName develop, not main"
    ]


def test_a_github_connection_takes_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "github_pat_secret")
    payload = connection_payload(GITHUB)
    assert payload["displayName"] == "GitHub contoso/sales"
    assert payload["connectionDetails"]["type"] == "GitHubSourceControl"
    assert payload["connectionDetails"]["parameters"][0]["value"] == (
        "https://github.com/contoso/sales"
    )
    assert payload["credentialDetails"]["credentials"] == {
        "credentialType": "Key",
        "key": "github_pat_secret",
    }


def test_an_azure_devops_connection_takes_the_service_principal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in (
        ("FAB_TENANT_ID", "tenant"),
        ("FAB_CLIENT_ID", "client"),
        ("FAB_CLIENT_SECRET", "secret"),
    ):
        monkeypatch.setenv(name, value)
    payload = connection_payload(AZURE)
    assert payload["displayName"] == "Azure DevOps contoso/Sales Project/sales"
    assert payload["credentialDetails"]["credentials"] == {
        "credentialType": "ServicePrincipal",
        "tenantId": "tenant",
        "servicePrincipalClientId": "client",
        "servicePrincipalSecret": "secret",
    }


def test_no_token_outside_a_terminal_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit, match="No GITHUB_TOKEN"):
        token()


def test_the_null_device_is_no_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # On Windows the null device passes isatty() while getpass reads the
    # console: asked there, the token would be waited for for ever.
    asked: list[str] = []
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(
        "getpass.getpass", lambda prompt="": asked.append(prompt) or "x"
    )
    with open(os.devnull, encoding="utf-8") as null:
        monkeypatch.setattr("sys.stdin", null)
        assert credentials.console() is False
        assert credentials.read_secret("secret: ") == ""
        with pytest.raises(SystemExit, match="no terminal to ask"):
            token()
    assert asked == []


def test_a_terminal_is_asked_for_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(git_connect, "console", lambda: True)
    monkeypatch.setattr(git_connect, "read_secret", lambda prompt: "ghp_x")
    assert token() == "ghp_x"


# The whole command, with Fabric and git replaced -------------------------


class Fabric:
    """What Fabric answers, and what it was asked."""

    def __init__(self, connected: dict[str, Any] | None = None) -> None:
        self.connection = connected or {"gitConnectionState": "NotConnected"}
        self.calls: list[tuple[str, str]] = []
        self.payloads: dict[str, Any] = {}
        self.connections: list[dict[str, Any]] = []
        self.required = "CommitToGit"
        self.signed_in: list[str | None] = []
        self.shared: list[tuple[str, str, str, str]] = []
        # An answer of Fabric that fails, by the last part of the endpoint.
        self.refuse: dict[str, str] = {}

    def call(
        self,
        method: str,
        endpoint: str,
        payload: Any = None,
        *,
        lro: bool = False,
    ) -> Any:
        name = endpoint.rsplit("/", 1)[-1]
        self.calls.append((method, name))
        self.payloads[name] = payload
        if name in self.refuse:
            raise SystemExit(f"Fabric refused it: {self.refuse[name]}")
        if name == "connection":
            return self.connection
        if name == "connections":
            return {"id": "new-connection", "displayName": "GitHub new"}
        if name == "initializeConnection":
            return {"requiredAction": self.required, "workspaceHead": "abc"}
        if name == "myGitCredentials" and method == "get":
            return {"source": "ConfiguredConnection", "connectionId": "mine"}
        return {}


@pytest.fixture
def fabric(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Fabric]:
    """A repository of a GitHub remote, its branch pushed and empty."""
    (tmp_path / "environments.yml").write_text(CONFIG, encoding="utf-8")
    config.set_root(tmp_path)
    fake = Fabric()
    monkeypatch.setenv("GITHUB_TOKEN", "github_pat_secret")
    monkeypatch.setattr(git_connect, "call", fake.call)
    monkeypatch.setattr(
        git_connect, "origin", lambda: "https://github.com/contoso/sales"
    )
    monkeypatch.setattr(git_connect, "pushed", lambda branch: True)
    monkeypatch.setattr(git_connect, "has_items", lambda branch: False)
    monkeypatch.setattr(git_connect, "load_credentials", lambda name: None)
    monkeypatch.setattr(git_connect, "check_tenant", lambda e: None)
    monkeypatch.setattr(git_connect.pf, "set_auth_provider", lambda p: None)
    monkeypatch.setattr(
        git_connect.pf, "resolve_workspace", lambda name: "workspace-id"
    )
    monkeypatch.setattr(
        git_connect.pf,
        "list_connections",
        lambda df=False: fake.connections,
    )
    monkeypatch.setattr(
        git_connect, "git_status", lambda workspace: (True, "all fine")
    )
    # Signed in as a person, with the service principal of .env in the
    # tenant; who was given a role on the connection.
    monkeypatch.setenv("FAB_CLIENT_ID", "spn-client")
    monkeypatch.setattr(
        git_connect.provision,
        "sign_in",
        lambda tenant=None, fresh=False: (
            fake.signed_in.append(tenant)
            or Person("tenant", "me", "me@contoso.com")
        ),
    )
    monkeypatch.setattr(
        git_connect.provision,
        "find_principal",
        lambda client_id: Principal("spn", client_id, "spn-object"),
    )
    monkeypatch.setattr(
        git_connect,
        "share",
        lambda connection, principal, kind, role: (
            fake.shared.append((connection, principal, kind, role))
            or f"made {role.lower()}"
        ),
    )
    yield fake
    config.set_root(None)


def test_connects_a_new_workspace_and_commits_its_items(
    fabric: Fabric, capsys: pytest.CaptureFixture[str]
) -> None:
    assert git_connect.main([]) == 0
    assert [name for _, name in fabric.calls] == [
        "connection",
        "connections",
        "connect",
        "initializeConnection",
        "commitToGit",
    ]
    connect = fabric.payloads["connect"]
    assert connect["gitProviderDetails"] == {
        "gitProviderType": "GitHub",
        "ownerName": "contoso",
        "repositoryName": "sales",
        "branchName": "develop",
        "directoryName": "/fabric-workspace",
    }
    assert connect["myGitCredentials"]["connectionId"] == "new-connection"
    assert fabric.payloads["initializeConnection"] == {
        "initializationStrategy": "PreferWorkspace"
    }
    out = capsys.readouterr().out
    assert "committed to develop" in out
    assert "github_pat_secret" not in out
    # As the person signed in, the service principal made a user of the
    # connection.
    assert fabric.signed_in == [None]
    assert fabric.shared == [
        ("new-connection", "spn-object", "ServicePrincipal", "User")
    ]


def test_the_service_principal_gets_git_credentials_of_its_own(
    fabric: Fabric, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = iter([(False, "GitCredentialsNotConfigured"), (True, "ok")])
    monkeypatch.setattr(git_connect, "git_status", lambda w: next(answers))
    assert git_connect.main([]) == 0
    assert fabric.calls[-1] == ("patch", "myGitCredentials")
    assert fabric.payloads["myGitCredentials"]["connectionId"] == (
        "new-connection"
    )


def test_connecting_without_being_admin_says_so(fabric: Fabric) -> None:
    fabric.refuse["connect"] = "InsufficientPrivileges: the caller ..."
    with pytest.raises(SystemExit, match="Admin of the workspace"):
        git_connect.main([])


def test_another_tenant_signed_in_stops(
    tmp_path: Path, fabric: Fabric, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "environments.yml").write_text(
        "environments:\n  dev: { workspace: Sales-DEV, branch: develop, "
        "gitConnected: true, tenant: 11111111-2222-3333-4444-555555555555 }\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="another tenant"):
        git_connect.main([])
    assert fabric.signed_in == ["11111111-2222-3333-4444-555555555555"]
    assert fabric.calls == []


def test_as_the_service_principal_nobody_signs_in(fabric: Fabric) -> None:
    assert git_connect.main(["--service-principal"]) == 0
    assert fabric.signed_in == []
    assert fabric.shared == []
    assert ("post", "connect") in fabric.calls


def test_owners_are_added_to_a_connection_found(fabric: Fabric) -> None:
    fabric.connections = [
        {
            "id": "old",
            "displayName": "sales",
            "connectionDetails": {
                "type": "GitHubSourceControl",
                "path": "https://github.com/contoso/sales",
            },
        }
    ]
    assert git_connect.main(["--service-principal", "--owner", "dev-1"]) == 0
    assert fabric.shared == [("old", "dev-1", "User", "Owner")]


def test_an_existing_connection_is_used(fabric: Fabric) -> None:
    fabric.connections = [
        {
            "id": "old",
            "displayName": "sales",
            "connectionDetails": {
                "type": "GitHubSourceControl",
                "path": "https://github.com/contoso/sales",
            },
        }
    ]
    assert git_connect.main([]) == 0
    assert ("post", "connections") not in fabric.calls
    assert fabric.payloads["connect"]["myGitCredentials"]["connectionId"] == (
        "old"
    )


def test_a_branch_with_items_updates_the_workspace(
    fabric: Fabric, monkeypatch: pytest.MonkeyPatch
) -> None:
    updated: list[str] = []
    monkeypatch.setattr(git_connect, "has_items", lambda branch: True)
    monkeypatch.setattr(
        git_connect,
        "update_from_git",
        lambda workspace, name, apply, strict: updated.append(name) or 0,
    )
    fabric.required = "UpdateFromGit"
    assert git_connect.main([]) == 0
    assert fabric.payloads["initializeConnection"] == {
        "initializationStrategy": "PreferRemote"
    }
    assert updated == ["dev"]
    assert ("post", "commitToGit") not in fabric.calls


def test_a_workspace_connected_already_is_left_alone(fabric: Fabric) -> None:
    fabric.connection = {
        "gitConnectionState": "ConnectedAndInitialized",
        "gitProviderDetails": wanted(GITHUB, "develop"),
    }
    assert git_connect.main([]) == 0
    # Your credentials work: the service principal gets their connection.
    assert [name for _, name in fabric.calls] == [
        "connection",
        "myGitCredentials",
    ]
    assert fabric.shared == [
        ("mine", "spn-object", "ServicePrincipal", "User")
    ]


def test_a_workspace_connected_already_gets_git_credentials(
    fabric: Fabric, monkeypatch: pytest.MonkeyPatch
) -> None:
    fabric.connection = {
        "gitConnectionState": "ConnectedAndInitialized",
        "gitProviderDetails": wanted(GITHUB, "develop"),
    }
    answers = iter([(False, "GitCredentialsNotConfigured"), (True, "ok")])
    monkeypatch.setattr(git_connect, "git_status", lambda w: next(answers))
    assert git_connect.main([]) == 0
    assert ("patch", "myGitCredentials") in fabric.calls
    assert ("post", "connect") not in fabric.calls


def test_a_workspace_connected_elsewhere_stops(fabric: Fabric) -> None:
    fabric.connection = {
        "gitConnectionState": "ConnectedAndInitialized",
        "gitProviderDetails": wanted(GITHUB, "main"),
    }
    with pytest.raises(SystemExit, match="branchName main, not develop"):
        git_connect.main([])


def test_a_branch_not_pushed_stops_before_fabric(
    fabric: Fabric, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_connect, "pushed", lambda branch: False)
    with pytest.raises(SystemExit, match="git push -u origin develop"):
        git_connect.main([])
    assert fabric.calls == []
