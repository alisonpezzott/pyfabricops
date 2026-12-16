"""Tests of azure_devops.py: what cicd-init sets up in Azure DevOps,
without Azure DevOps."""

from __future__ import annotations

import urllib.parse
from typing import Any

import pytest

from pyfabricops.api.api import ApiResult
from pyfabricops.cicd import azure_devops
from pyfabricops.cicd.azure_devops import (
    APPROVAL,
    BUILD_VALIDATION,
    EXCLUSIVE_LOCK,
    Project,
)
from pyfabricops.cicd.config import parse

TENANT = "11111111-2222-3333-4444-555555555555"
ENVIRONMENTS = parse(
    "environments:\n"
    "  dev: { workspace: D, branch: develop, gitConnected: true }\n"
    "  prod: { workspace: P, branch: main }\n"
)
PROJECT = Project("contoso", "Sales BI", "sales")
BASE = "/contoso/Sales%20BI/_apis"
SECRETS = {"dev": "secret-dev", "prod": "secret-prod"}
GRAPH = "https://vssps.dev.azure.com/contoso/_apis/graph"
VSAEX = "https://vsaex.dev.azure.com"
CONTRIBUTORS = "vssgp.contributors"


def ok(data: Any = None, status: int = 200) -> ApiResult:
    return ApiResult(True, status, data, {}, None, None)


class DevOps:
    """An Azure DevOps project, as azure_devops.request calls it."""

    def __init__(self, yaml_pushed: bool = True) -> None:
        self.yaml_pushed = yaml_pushed
        self.groups: dict[str, dict[str, Any]] = {}
        self.environments: dict[str, int] = {}
        self.checks: dict[int, list[str]] = {}
        self.pipelines: dict[str, int] = {}
        self.policies: list[dict[str, Any]] = []
        self.authorized: list[str] = []
        self.posts: list[str] = []
        # The service principals of the organization: descriptor by
        # originId; their groups; and the answer to adding one.
        self.members: dict[str, str] = {}
        self.memberships: set[tuple[str, str]] = set()
        self.entitlements: list[dict[str, Any]] = []
        self.added: dict[str, Any] = {
            "isSuccess": True,
            "operationResult": {"isSuccess": True, "errors": []},
        }

    def request(
        self, method: str, endpoint: str, payload: Any = None
    ) -> ApiResult:
        path, _, query = endpoint.partition("?")
        q = dict(urllib.parse.parse_qsl(query))
        if method in ("post", "put"):
            self.posts.append(path)
        if path == f"{GRAPH}/serviceprincipals":
            return ok(
                {
                    "value": [
                        {"originId": o, "descriptor": d}
                        for o, d in self.members.items()
                    ]
                }
            )
        if path == f"{VSAEX}/contoso/_apis/serviceprincipalentitlements":
            self.entitlements.append(payload)
            if self.added["isSuccess"]:
                origin = payload["servicePrincipal"]["originId"]
                self.members[origin] = f"aadsp.{origin}"
                self.memberships.add((f"aadsp.{origin}", CONTRIBUTORS))
            return ok(self.added)
        if path == f"{GRAPH}/descriptors/project-id":
            return ok({"value": "scp.project"})
        if path == f"{GRAPH}/groups":
            assert q["scopeDescriptor"] == "scp.project"
            return ok(
                {
                    "value": [
                        {"displayName": "Readers", "descriptor": "vssgp.r"},
                        {
                            "displayName": "Contributors",
                            "descriptor": CONTRIBUTORS,
                        },
                    ]
                }
            )
        if path.startswith(f"{GRAPH}/Memberships/"):
            subject = path.rsplit("/", 1)[1]
            return ok(
                {
                    "value": [
                        {"containerDescriptor": g}
                        for s, g in self.memberships
                        if s == subject
                    ]
                }
            )
        if path.startswith(f"{GRAPH}/memberships/") and method == "put":
            subject, group = path.rsplit("/", 2)[1:]
            self.memberships.add((subject, group))
            return ok({})
        if path == "/contoso/_apis/connectionData":
            return ok({"authenticatedUser": {"id": "me-id"}})
        if path == "/contoso/_apis/projects/Sales%20BI":
            return ok({"id": "project-id"})
        if path == f"{BASE}/git/repositories/sales":
            return ok({"id": "repo-id"})
        if path == f"{BASE}/distributedtask/variablegroups":
            group = self.groups.get(q["groupName"])
            return ok({"value": [group] if group else []})
        if path == "/contoso/_apis/distributedtask/variablegroups":
            payload = dict(payload, id=len(self.groups) + 1)
            self.groups[payload["name"]] = payload
            return ok(payload)
        if path == f"{BASE}/distributedtask/environments":
            if method == "post":
                self.environments[payload["name"]] = 100 + len(
                    self.environments
                )
                return ok({"id": self.environments[payload["name"]]})
            found = self.environments.get(q["name"])
            return ok({"value": [{"id": found}] if found else []})
        if path == f"{BASE}/pipelines/checks/configurations":
            if method == "post":
                resource = int(payload["resource"]["id"])
                self.checks.setdefault(resource, []).append(
                    payload["type"]["id"]
                )
                return ok({})
            have = self.checks.get(int(q["resourceId"]), [])
            return ok({"value": [{"type": {"id": t.upper()}} for t in have]})
        if path == f"{BASE}/git/repositories/repo-id/items":
            if self.yaml_pushed:
                return ok({})
            return ApiResult(False, 404, None, None, "not found", None)
        if path == f"{BASE}/pipelines":
            if method == "post":
                self.pipelines[payload["name"]] = 10 + len(self.pipelines)
                return ok({"id": self.pipelines[payload["name"]]})
            return ok(
                {
                    "value": [
                        {"name": n, "id": i} for n, i in self.pipelines.items()
                    ]
                }
            )
        if path.startswith(f"{BASE}/pipelines/pipelinepermissions/"):
            self.authorized.append(path.rsplit("/", 2)[-2])
            return ok({})
        if path == f"{BASE}/policy/configurations":
            if method == "post":
                self.policies.append(payload)
                return ok({})
            return ok({"value": self.policies})
        raise AssertionError(f"unexpected {method} {endpoint}")


@pytest.fixture
def devops(monkeypatch: pytest.MonkeyPatch) -> DevOps:
    fake = DevOps()
    monkeypatch.setattr(azure_devops, "request", fake.request)
    return fake


def set_up(said: list[str]) -> bool:
    return azure_devops.set_up(
        PROJECT,
        ENVIRONMENTS,
        tenant=TENANT,
        client_id="client",
        secrets=SECRETS,
        say=said.append,
        principal_id="spn-object",
    )


def test_the_project_of_a_remote_on_azure_repos() -> None:
    url = "https://contoso@dev.azure.com/contoso/Sales%20BI/_git/sales"
    assert azure_devops.project_of(url) == PROJECT
    assert azure_devops.project_of("https://github.com/contoso/sales") is None


def test_everything_the_pipelines_need_is_set_up(devops: DevOps) -> None:
    said: list[str] = []
    assert set_up(said) is True
    prod = devops.groups["fabric-prod"]
    assert prod["variables"]["FAB-CLIENT-SECRET"] == {
        "value": "secret-prod",
        "isSecret": True,
    }
    assert prod["variables"]["FAB-TENANT-ID"]["isSecret"] is False
    assert prod["variableGroupProjectReferences"][0]["projectReference"] == {
        "id": "project-id",
        "name": "Sales BI",
    }
    dev, prod_id = devops.environments["dev"], devops.environments["prod"]
    assert devops.checks[dev] == [EXCLUSIVE_LOCK]
    assert devops.checks[prod_id] == [EXCLUSIVE_LOCK, APPROVAL]
    assert set(devops.pipelines) == {"sales-deploy", "sales-ci"}
    assert sorted(devops.authorized) == [
        "environment",
        "environment",
        "variablegroup",
        "variablegroup",
    ]
    [policy] = devops.policies
    assert policy["type"]["id"] == BUILD_VALIDATION
    assert policy["settings"]["scope"][0]["refName"] == "refs/heads/main"
    assert (
        policy["settings"]["buildDefinitionId"] == devops.pipelines["sales-ci"]
    )
    assert not any("secret-" in line for line in said)


def test_a_second_run_creates_nothing(devops: DevOps) -> None:
    set_up([])
    devops.posts.clear()
    said: list[str] = []
    assert set_up(said) is True
    assert devops.posts == []
    assert "Azure DevOps variable group fabric-dev: kept." in said


def test_pipelines_wait_for_their_yaml_on_origin(devops: DevOps) -> None:
    devops.yaml_pushed = False
    said: list[str] = []
    assert set_up(said) is False
    assert devops.pipelines == {}
    assert devops.policies == []
    assert any("push it and run pyfabricops cicd-init" in s for s in said)


def test_with_no_secret_the_variable_groups_are_left_to_you(
    devops: DevOps,
) -> None:
    said: list[str] = []
    assert (
        azure_devops.set_up(
            PROJECT,
            ENVIRONMENTS,
            tenant=TENANT,
            client_id="client",
            secrets={},
            say=said.append,
        )
        is False
    )
    assert devops.groups == {}
    assert "Azure DevOps environment prod: created" in "\n".join(said)


def test_an_organization_that_refuses_the_sign_in_is_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        azure_devops,
        "request",
        lambda *args, **kwargs: ok(None, 203),
    )
    said: list[str] = []
    assert set_up(said) is False
    assert "nothing set up: you are not signed in" in said[0]


def test_the_principal_joins_with_basic_access_as_a_contributor(
    devops: DevOps,
) -> None:
    said: list[str] = []
    assert set_up(said) is True
    [entitlement] = devops.entitlements
    assert entitlement["accessLevel"] == {
        "accountLicenseType": "express",
        "licensingSource": "account",
    }
    assert entitlement["servicePrincipal"] == {
        "origin": "aad",
        "originId": "spn-object",
        "subjectKind": "servicePrincipal",
    }
    assert entitlement["projectEntitlements"] == [
        {
            "group": {"groupType": "projectContributor"},
            "projectRef": {"id": "project-id"},
        }
    ]
    assert said[0] == (
        "Azure DevOps service principal: added, with Basic access and as a "
        "Contributor of the project."
    )


def test_a_member_already_keeps_its_access_and_becomes_a_contributor(
    devops: DevOps,
) -> None:
    devops.members["spn-object"] = "aadsp.spn"
    said: list[str] = []
    assert set_up(said) is True
    assert devops.entitlements == []
    assert ("aadsp.spn", CONTRIBUTORS) in devops.memberships
    assert "made a Contributor of the project" in said[0]
    said.clear()
    devops.posts.clear()
    set_up(said)
    assert devops.posts == []
    assert "a Contributor of the project already" in said[0]


def test_a_principal_the_organization_refuses_is_told(devops: DevOps) -> None:
    devops.added = {
        "isSuccess": False,
        "operationResult": {
            "isSuccess": False,
            "errors": [{"key": "5000", "value": "Access denied."}],
        },
    }
    said: list[str] = []
    assert set_up(said) is False
    assert said[0].startswith(
        "Azure DevOps service principal: not added: Access denied."
    )
    assert "Project Collection Administrator" in said[0]
    # The rest goes on.
    assert "sales-deploy" in devops.pipelines


def test_a_step_is_tried_again_when_the_connection_drops(
    devops: DevOps, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(azure_devops.time, "sleep", lambda seconds: None)
    dropped = ApiResult(
        False, 503, None, None, "Connection error: reset by peer", None
    )
    real = devops.request
    drops = {"/contoso/_apis/connectionData": 2, f"{BASE}/pipelines": 1}

    def flaky(method: str, endpoint: str, payload: Any = None) -> ApiResult:
        path = endpoint.partition("?")[0]
        if drops.get(path):
            drops[path] -= 1
            return dropped
        return real(method, endpoint, payload)

    monkeypatch.setattr(azure_devops, "request", flaky)
    said: list[str] = []
    assert set_up(said) is True
    assert set(devops.pipelines) == {"sales-deploy", "sales-ci"}


def test_a_connection_that_keeps_dropping_is_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(azure_devops.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        azure_devops,
        "request",
        lambda *args, **kwargs: ApiResult(
            False, 503, None, None, "Connection error: reset", None
        ),
    )
    said: list[str] = []
    assert set_up(said) is False
    assert "keeps dropping" in said[0]
    assert "cicd-init --sign-in again" in said[0]


def test_an_environment_left_half_set_up_names_what_waits(
    devops: DevOps, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The connection drops on each read of the checks of an environment:
    # dev is created, its checks never.
    monkeypatch.setattr(azure_devops.time, "sleep", lambda seconds: None)
    real = devops.request

    def flaky(method: str, endpoint: str, payload: Any = None) -> ApiResult:
        path, _, query = endpoint.partition("?")
        if (
            path == f"{BASE}/pipelines/checks/configurations"
            and method == "get"
            and "resourceId=100" in query
        ):
            return ApiResult(
                False, 503, None, None, "Connection error: reset", None
            )
        return real(method, endpoint, payload)

    monkeypatch.setattr(azure_devops, "request", flaky)
    said: list[str] = []
    assert set_up(said) is False
    assert any(
        s.startswith("Azure DevOps environment dev: not set up:")
        and "keeps dropping" in s
        for s in said
    )
    # The other environment, the pipelines and the policy go on.
    assert "Azure DevOps environment prod: created" in "\n".join(said)
    assert set(devops.pipelines) == {"sales-deploy", "sales-ci"}
    waits = [s for s in said if "waits for a permission" in s]
    assert len(waits) == 1
    assert "fabric-dev and the environment dev" in waits[0]
    assert "each deploy of develop" in waits[0]


def test_tries_again_for_about_two_minutes() -> None:
    waited = sum(
        azure_devops.WAIT * attempt
        for attempt in range(1, azure_devops.ATTEMPTS)
    )
    assert 90 <= waited <= 150
