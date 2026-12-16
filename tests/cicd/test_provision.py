"""Tests of provision.py: what cicd-init sets up once signed in, without
Fabric, Entra, GitHub or a browser."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pyfabricops.api.api import ApiResult
from pyfabricops.cicd import provision
from pyfabricops.cicd.config import parse
from pyfabricops.cicd.provision import (
    Capacity,
    Person,
    Plan,
    Principal,
    Workspace,
)

TENANT = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
ME = Person(TENANT, "me-object", "me@contoso.com")
F2 = Capacity("capacity-id", "Sales", "F2")
CONFIG = f"""
environments:
  dev: {{ workspace: Sales-DEV, branch: develop, gitConnected: true,
         tenant: {TENANT} }}
  prod: {{ workspace: Sales-PRD, branch: main, tenant: {TENANT} }}
  client-b: {{ workspace: Sales-B, branch: main, tenant: {OTHER} }}
"""


def ok(data: Any = None, status: int = 200) -> ApiResult:
    """A call that succeeded."""
    return ApiResult(True, status, data, {}, None, None)


def failed(status: int, error: str) -> ApiResult:
    """A call that failed."""
    return ApiResult(False, status, None, None, error, None)


class Replies:
    """Says nothing; answers each question from a list."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def text(self, question: str, default: str | None = None, **_: Any) -> str:
        answer = self.answers.pop(0)
        return answer or default or ""


@pytest.fixture
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Waiting for Entra and Fabric takes no time."""
    monkeypatch.setattr(provision.time, "sleep", lambda seconds: None)


def plan_of(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: Any
) -> Plan:
    """The plan of CONFIG: dev exists, prod does not."""
    monkeypatch.setattr(
        provision,
        "find_workspace",
        lambda name: "dev-id" if name == "Sales-DEV" else None,
    )
    monkeypatch.setattr(provision, "capacities", lambda: [F2])
    monkeypatch.setattr(
        provision, "github_repository", lambda root, remote=None: None
    )
    return provision.plan(
        Replies(), ME, tmp_path, parse(CONFIG), interactive=False, **kwargs
    )


def test_the_plan_creates_what_is_missing_in_the_tenant_signed_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = plan_of(tmp_path, monkeypatch, capacity="Sales", principal="new")
    assert [(w.environment, w.id, w.capacity) for w in plan.workspaces] == [
        ("dev", "dev-id", None),
        ("prod", None, F2),
    ]
    assert plan.principal.new
    assert plan.elsewhere == ["client-b"]
    lines = "\n".join(plan.lines())
    assert "keep    workspace Sales-DEV (dev)" in lines
    assert "create  workspace Sales-PRD (prod), on Sales (F2)" in lines
    assert f"create  service principal pyfabricops-{tmp_path.name}" in lines
    assert (
        "grant   " in lines and "Contributor of Sales-DEV, Sales-PRD" in lines
    )
    assert "create  .env.dev" in lines
    assert "skip    client-b" in lines


def test_a_missing_workspace_needs_a_capacity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="init.capacity"):
        plan_of(tmp_path, monkeypatch, principal="new")


def test_none_is_a_pro_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = plan_of(tmp_path, monkeypatch, capacity="none", principal="new")
    assert plan.workspaces[1].capacity is None
    assert "Pro, no capacity" in "\n".join(plan.lines())


def test_an_unknown_capacity_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="No active capacity F64"):
        plan_of(tmp_path, monkeypatch, capacity="F64", principal="new")


def test_an_existing_principal_takes_the_secret_of_its_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env.dev").write_text(
        "FAB_CLIENT_ID=client\nFAB_CLIENT_SECRET=secret\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        provision,
        "find_principal",
        lambda client_id: Principal("spn", client_id, "spn-object"),
    )
    plan = plan_of(tmp_path, monkeypatch, capacity="none", principal="client")
    assert plan.principal.secrets == {"dev": "secret", "prod": "secret"}
    lines = "\n".join(plan.lines())
    assert "keep    .env.dev" in lines
    assert "create  .env.prod" in lines


def test_the_capacity_is_asked_from_a_numbered_list() -> None:
    ask = Replies("2")
    other = Capacity("other-id", "Other", "F4")
    assert provision.ask_capacity(ask, "Sales-PRD", [F2, other], "1") == other
    assert "    0. none: a Pro workspace (Power BI items only)" in ask.said
    assert provision.ask_capacity(Replies("0"), "W", [F2], "1") is None


def test_the_principal_is_asked_for_and_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        provision,
        "find_principal",
        lambda client_id: Principal("spn", client_id, "spn-object"),
    )
    principal = provision.ask_principal(
        Replies(TENANT),
        "pyfabricops-sales",
        {},
        ["dev", "prod"],
        read_secret=lambda prompt: "typed-secret",
    )
    assert principal.client_id == TENANT
    assert principal.secrets == {"dev": "typed-secret", "prod": "typed-secret"}
    assert provision.ask_principal(
        Replies(""), "pyfabricops-sales", {}, ["dev"]
    ) == Principal("pyfabricops-sales")


def test_errors_of_fabric_and_graph_read_in_one_line() -> None:
    fabric = '{"errorCode": "InsufficientPrivileges", "message": "No."}'
    graph = (
        '{"error": {"code": "Authorization_RequestDenied", "message": "No."}}'
    )
    assert (
        provision.reason(failed(403, fabric)) == "InsufficientPrivileges: No."
    )
    assert provision.reason(failed(403, graph)) == (
        "Authorization_RequestDenied: No."
    )


def git(folder: Path, *args: str) -> None:
    """Run git in a folder."""
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


def test_an_env_file_is_written_only_when_git_ignores_it(
    tmp_path: Path,
) -> None:
    git(tmp_path, "init", "-q")
    principal = Principal("spn", "client", "spn-object", {"dev": "secret"})
    assert provision.write_env(tmp_path, "dev", TENANT, principal) == (
        "not ignored"
    )
    assert not (tmp_path / ".env.dev").exists()
    (tmp_path / ".gitignore").write_text(".env.*\n", encoding="utf-8")
    assert provision.write_env(tmp_path, "dev", TENANT, principal) == "written"
    text = (tmp_path / ".env.dev").read_text("utf-8")
    assert f"FAB_TENANT_ID={TENANT}\n" in text
    assert "FAB_CLIENT_SECRET=secret\n" in text
    assert provision.write_env(tmp_path, "dev", TENANT, principal) == "kept"
    assert provision.write_env(tmp_path, "prod", TENANT, principal) == (
        "no secret"
    )


class Cloud:
    """Fabric and Graph, as provision.request calls them."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.payloads: dict[str, Any] = {}
        self.roles: dict[str, ApiResult] = {}

    def request(
        self,
        method: str,
        endpoint: str,
        payload: Any = None,
        *,
        audience: str = "fabric",
    ) -> ApiResult:
        self.calls.append((audience, method, endpoint))
        self.payloads[endpoint] = payload
        if endpoint == "/applications":
            return ok({"id": "app-object", "appId": "new-client"}, 201)
        if endpoint == "/servicePrincipals":
            return ok({"id": "spn-object"}, 201)
        if endpoint.endswith("/addPassword"):
            name = payload["passwordCredential"]["displayName"]
            return ok({"secretText": f"secret of {name}"})
        if endpoint == "/workspaces":
            return ok({"id": f"{payload['displayName']}-id"}, 201)
        if endpoint.endswith("/roleAssignments"):
            return self.roles.get(endpoint, ok({}, 201))
        raise AssertionError(f"unexpected {method} {endpoint}")


def test_apply_creates_the_principal_workspaces_roles_and_env_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_wait: None
) -> None:
    cloud = Cloud()
    cloud.roles["/workspaces/dev-id/roleAssignments"] = failed(
        409, "PrincipalAlreadyHasWorkspaceRolePermissions"
    )
    monkeypatch.setattr(provision, "request", cloud.request)
    checked: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        provision,
        "reads_workspace",
        lambda tenant, client, secret, workspace: checked.append(
            (client, secret, workspace)
        ),
    )
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text(".env.*\n", encoding="utf-8")
    plan = Plan(
        person=ME,
        root=tmp_path,
        workspaces=[
            Workspace("dev", "Sales-DEV", "dev-id"),
            Workspace("prod", "Sales-PRD", None, F2),
        ],
        principal=Principal("pyfabricops-sales"),
    )
    said: list[str] = []
    assert provision.apply(plan, said.append) == 0
    assert cloud.payloads["/applications"]["signInAudience"] == "AzureADMyOrg"
    assert cloud.payloads["/workspaces"] == {
        "displayName": "Sales-PRD",
        "capacityId": "capacity-id",
    }
    role = cloud.payloads["/workspaces/Sales-PRD-id/roleAssignments"]
    assert role == {
        "principal": {"id": "spn-object", "type": "ServicePrincipal"},
        "role": "Contributor",
    }
    assert [w.granted for w in plan.workspaces] == ["kept", "added"]
    assert "FAB_CLIENT_SECRET=secret of pyfabricops prod" in (
        tmp_path / ".env.prod"
    ).read_text("utf-8")
    assert checked == [
        ("new-client", "secret of pyfabricops dev", "dev-id"),
        ("new-client", "secret of pyfabricops prod", "Sales-PRD-id"),
    ]
    assert not any("secret of" in line for line in said)


def test_a_principal_fabric_does_not_see_yet_is_waited_for(
    monkeypatch: pytest.MonkeyPatch, no_wait: None
) -> None:
    answers = iter([failed(400, "PrincipalNotFound"), ok({}, 201)])
    monkeypatch.setattr(
        provision, "request", lambda *args, **kwargs: next(answers)
    )
    principal = Principal("spn", "client", "spn-object")
    assert provision.grant("w", principal, patient=True) == "added"


def test_a_role_refused_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        provision,
        "request",
        lambda *args, **kwargs: failed(
            403, '{"errorCode": "InsufficientPrivileges"}'
        ),
    )
    with pytest.raises(SystemExit, match="InsufficientPrivileges"):
        provision.grant("w", Principal("spn", "client", "spn-object"))


class Gh:
    """gh, as provision.run calls it: what it ran, and what it answers."""

    def __init__(self, environment: bool, secrets: list[str]) -> None:
        self.environment = environment
        self.secrets = secrets
        self.ran: list[tuple[tuple[str, ...], str | None]] = []

    def run(
        self, *args: str, stdin: str | None = None, cwd: Any = None
    ) -> Any:
        self.ran.append((args, stdin))
        code, out = 0, ""
        if args[1:] == ("api", "repos/contoso/sales/environments/prod"):
            code = 0 if self.environment else 1
        elif args[1:3] == ("secret", "list"):
            out = json.dumps([{"name": n} for n in self.secrets])
        return subprocess.CompletedProcess(args, code, out, "")


def test_github_secrets_go_through_stdin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh = Gh(environment=False, secrets=[])
    monkeypatch.setattr(provision, "run", gh.run)
    monkeypatch.setattr(provision.shutil, "which", lambda name: "gh")
    done, problem = provision.set_github_secrets(
        "contoso/sales", "prod", {"FAB_CLIENT_SECRET": "s3cr3t"}
    )
    assert (done, problem) == (["FAB_CLIENT_SECRET"], None)
    commands = [args[1:3] for args, _ in gh.ran]
    assert commands == [
        ("api", "repos/contoso/sales/environments/prod"),
        ("api", "-X"),
        ("secret", "list"),
        ("secret", "set"),
    ]
    command, stdin = gh.ran[-1]
    assert "s3cr3t" not in command
    assert stdin == "s3cr3t"


def test_github_keeps_an_environment_and_the_secrets_it_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh = Gh(environment=True, secrets=["FAB_CLIENT_SECRET"])
    monkeypatch.setattr(provision, "run", gh.run)
    monkeypatch.setattr(provision.shutil, "which", lambda name: "gh")
    done, problem = provision.set_github_secrets(
        "contoso/sales",
        "prod",
        {"FAB_CLIENT_ID": "client", "FAB_CLIENT_SECRET": "other"},
    )
    assert (done, problem) == (["FAB_CLIENT_ID"], None)
    assert not any("-X" in args for args, _ in gh.ran)
    assert [stdin for _, stdin in gh.ran if stdin] == ["client"]
