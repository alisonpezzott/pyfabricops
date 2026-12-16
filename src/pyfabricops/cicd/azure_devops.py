"""
What ``pyfabricops cicd-init`` sets up in Azure DevOps with your sign-in,
in the project of the repository of origin, on Azure Repos:

- the **service principal as a member** of the organization, with Basic
  access, and a Contributor of the project: the source control connection
  of Fabric reaches the repository with its credentials, to read the Git
  status of a run, update the workspace and commit from it;
- a **variable group** ``fabric-<environment>`` per environment, with
  ``FAB-TENANT-ID``, ``FAB-CLIENT-ID`` and ``FAB-CLIENT-SECRET``, this one
  as a secret;
- an **environment** per environment, with an *Exclusive Lock* check, and
  an *Approval* by you on each one main deploys to;
- the **pipelines** of ``azure-pipelines/deploy.yml`` and
  ``azure-pipelines/ci.yml``, once origin has them, the deploy one allowed
  to use the variable groups and the environments;
- **Build Validation** with the CI pipeline on each branch that deploys,
  other than the one of the workspace connected to Git: a policy on it
  would refuse the commits of Fabric.

What exists already is kept as it is, values included: a variable group,
an environment, a check, a pipeline or a policy is only created when
missing.
"""

from __future__ import annotations

import time
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import pyfabricops as pf

from .config import Environment
from .credentials import hide
from .git_connect import parse_remote
from .git_setup import production, protected_branches
from .provision import reason as fabric_reason

API = "api-version=7.1"
PREVIEW = "api-version=7.1-preview.1"
# The hosts of the users and their licenses, and of the Graph of identities.
VSAEX = "https://vsaex.dev.azure.com"
VSSPS = "https://vssps.dev.azure.com"
# Basic access, as the license of a member is named in the API.
BASIC = "express"
CONTRIBUTORS = "Contributors"
# The types of check of an environment, and of branch policy.
EXCLUSIVE_LOCK = "2ef31ad6-baa0-403a-8b45-2cbc9b4e5563"
APPROVAL = "8c6f20a7-a545-4486-9777-f762fafe0d4d"
BUILD_VALIDATION = "0609b952-1397-4640-95ec-e00a01b2c241"
# How long a check waits, in minutes: 30 days, the longest allowed.
TIMEOUT = 43200
# The pipelines, by the suffix of their name, from which YAML.
PIPELINES = {
    "deploy": "azure-pipelines/deploy.yml",
    "ci": "azure-pipelines/ci.yml",
}


# How many times a step is tried when the connection drops, and the wait
# before each new try, in seconds, times its number: about two minutes in
# all, as a network that drops one connection often drops a streak.
ATTEMPTS = 7
WAIT = 5.0
# What Azure DevOps answers when the connection dropped or it is busy.
DROPPED = (502, 503, 504)
AGAIN = (
    "the connection to Azure DevOps keeps dropping (on some networks its "
    "IPv6 addresses do): run pyfabricops cicd-init --sign-in again, what "
    "is done already is kept"
)


class Refused(Exception):
    """A call Azure DevOps refused, or that never reached it."""

    def __init__(self, message: str, dropped: bool = False) -> None:
        super().__init__(AGAIN if dropped else message)
        # The connection dropped: the call may succeed once tried again.
        self.dropped = dropped


def patiently[T](step: Callable[[], T]) -> T:
    """
    Run a step, and again when the connection drops. Each step looks for
    what exists before it creates it, so a step tried again after a write
    that went through only finds it.
    """
    attempt = 1
    while True:
        try:
            return step()
        except Refused as error:
            if not error.dropped or attempt >= ATTEMPTS:
                raise
        time.sleep(WAIT * attempt)
        attempt += 1


@dataclass(frozen=True)
class Project:
    """The organization, project and repository of origin."""

    organization: str
    project: str
    repository: str

    @property
    def label(self) -> str:
        """Its name, for a message."""
        return f"{self.organization}/{self.project}/{self.repository}"

    @property
    def base(self) -> str:
        """The start of the endpoints of the project."""
        quoted = urllib.parse.quote(self.project, safe="")
        return f"/{self.organization}/{quoted}/_apis"


def project_of(url: str) -> Project | None:
    """The project of a remote URL on Azure Repos; None otherwise."""
    try:
        repository = parse_remote(url)
    except SystemExit:
        return None
    if repository.provider != "AzureDevOps":
        return None
    d = repository.details
    return Project(
        d["organizationName"], d["projectName"], d["repositoryName"]
    )


def lines(
    project: Project,
    environments: Sequence[Environment],
    principal: str | None = None,
) -> list[str]:
    """The plan, one action per line."""
    names = [e.name for e in environments if e.branches]
    approved = [e.name for e in production(environments)]
    branches = protected_branches(environments)
    repo = project.repository
    result = [
        f"  set up  Azure DevOps {project.label}, what it lacks:",
        *(
            [
                f"            {principal} as a member of {project.organization}"
                ", with Basic access, and a Contributor of the project"
            ]
            if principal
            else []
        ),
        "            variable groups "
        + ", ".join(f"fabric-{n}" for n in names)
        + ", the client secret as a secret",
        f"            environments {', '.join(names)}, with an Exclusive "
        "Lock"
        + (
            f"; an Approval by you on {', '.join(approved)}"
            if approved
            else ""
        ),
        f"            pipelines {repo}-deploy and {repo}-ci, from "
        "azure-pipelines/, the deploy one allowed to use them",
    ]
    if branches:
        result.append(
            f"            Build Validation with {repo}-ci on "
            f"{', '.join(branches)}"
        )
    return result


# Calling Azure DevOps -------------------------------------------------------


def request(
    method: Literal["get", "post", "put", "patch"],
    endpoint: str,
    payload: Mapping[str, Any] | None = None,
) -> pf.ApiResult:
    """Call Azure DevOps as whoever is signed in."""
    return pf.api_request(
        endpoint,
        method=method,
        payload=dict(payload) if payload is not None else None,
        audience="azuredevops",
        return_result=True,
    )


def call(
    method: Literal["get", "post", "put", "patch"],
    endpoint: str,
    payload: Mapping[str, Any] | None = None,
) -> Any:
    """The data of a call that must succeed; Refused otherwise."""
    result = request(method, endpoint, payload)
    # 203: the page to sign in, which Azure DevOps answers to a token it
    # does not take.
    if not result.success or result.status_code == 203:
        raise Refused(reason(result), dropped=result.status_code in DROPPED)
    return result.data or {}


def reason(result: pf.ApiResult) -> str:
    """What a failed call answered, in one line fit for a log."""
    if result.status_code in (401, 203):
        return (
            "you are not signed in to this organization of Azure DevOps, or "
            "it does not let Microsoft Entra ID users in"
        )
    return fabric_reason(result)


def values(data: Any) -> list[dict[str, Any]]:
    """The items of a list Azure DevOps answers."""
    found = data.get("value") if isinstance(data, dict) else data
    return list(found or [])


# The resources --------------------------------------------------------------


@dataclass
class Context:
    """What the calls need: the project, its repository and you."""

    project: Project
    project_id: str
    repository_id: str
    me: str


def context(project: Project) -> Context:
    """Read the project, its repository and who you are."""
    org = f"/{project.organization}/_apis"
    me = call("get", f"{org}/connectionData")["authenticatedUser"]["id"]
    quoted = urllib.parse.quote(project.project, safe="")
    found = call("get", f"{org}/projects/{quoted}?{API}")
    repo = call(
        "get",
        f"{project.base}/git/repositories/"
        f"{urllib.parse.quote(project.repository, safe='')}?{API}",
    )
    return Context(project, str(found["id"]), str(repo["id"]), str(me))


def contributors(c: Context) -> str:
    """The descriptor of the Contributors group of the project."""
    graph = f"{VSSPS}/{c.project.organization}/_apis/graph"
    scope = call("get", f"{graph}/descriptors/{c.project_id}?{PREVIEW}")
    for group in values(
        call(
            "get",
            f"{graph}/groups?scopeDescriptor={scope['value']}&{PREVIEW}",
        )
    ):
        if group.get("displayName") == CONTRIBUTORS or str(
            group.get("principalName", "")
        ).endswith(f"\\{CONTRIBUTORS}"):
            return str(group["descriptor"])
    raise Refused(f"the project has no {CONTRIBUTORS} group")


def member(c: Context, object_id: str) -> str:
    """
    Make the service principal, by the object ID of its service principal
    in Entra, a member of the organization with Basic access and a
    Contributor of the project. A member already keeps its access level,
    and is only made a Contributor when it is not one.
    """
    org = c.project.organization
    graph = f"{VSSPS}/{org}/_apis/graph"
    found = next(
        (
            p
            for p in values(
                call("get", f"{graph}/serviceprincipals?{PREVIEW}")
            )
            if str(p.get("originId", "")).lower() == object_id.lower()
        ),
        None,
    )
    if found is None:
        made = call(
            "post",
            f"{VSAEX}/{org}/_apis/serviceprincipalentitlements?{PREVIEW}",
            {
                "accessLevel": {
                    "accountLicenseType": BASIC,
                    "licensingSource": "account",
                },
                "projectEntitlements": [
                    {
                        "group": {"groupType": "projectContributor"},
                        "projectRef": {"id": c.project_id},
                    }
                ],
                "servicePrincipal": {
                    "origin": "aad",
                    "originId": object_id,
                    "subjectKind": "servicePrincipal",
                },
            },
        )
        result = made.get("operationResult") or {}
        if not (made.get("isSuccess") or result.get("isSuccess")):
            errors = "; ".join(
                str(e.get("value", e)) if isinstance(e, dict) else str(e)
                for e in result.get("errors") or []
            )
            raise Refused(hide(errors or "not added"))
        return "added, with Basic access and as a Contributor of the project"
    group = contributors(c)
    descriptor = str(found["descriptor"])
    memberships = values(
        call("get", f"{graph}/Memberships/{descriptor}?direction=Up&{PREVIEW}")
    )
    if any(m.get("containerDescriptor") == group for m in memberships):
        return "kept, a member and a Contributor of the project already"
    call("put", f"{graph}/memberships/{descriptor}/{group}?{PREVIEW}")
    return (
        "kept, a member already with its access level, and made a "
        "Contributor of the project"
    )


def variable_group(
    c: Context, environment: str, variables: Mapping[str, str] | None
) -> tuple[int | None, str]:
    """The ID of the variable group of an environment, created if missing."""
    name = f"fabric-{environment}"
    found = values(
        call(
            "get",
            f"{c.project.base}/distributedtask/variablegroups"
            f"?groupName={urllib.parse.quote(name)}&{API}",
        )
    )
    if found:
        return int(found[0]["id"]), "kept"
    if variables is None:
        return None, "not created, as the client secret is unknown"
    made = call(
        "post",
        f"/{c.project.organization}/_apis/distributedtask/variablegroups"
        f"?{API}",
        {
            "name": name,
            "type": "Vsts",
            "description": "The service principal of pyfabricops, "
            f"{environment}.",
            "variables": {
                key: {"value": value, "isSecret": key == "FAB-CLIENT-SECRET"}
                for key, value in variables.items()
            },
            "variableGroupProjectReferences": [
                {
                    "name": name,
                    "projectReference": {
                        "id": c.project_id,
                        "name": c.project.project,
                    },
                }
            ],
        },
    )
    return int(made["id"]), "created"


def environment(c: Context, name: str, approve: bool) -> tuple[int, str]:
    """The ID of an environment, created if missing, with its checks."""
    base = f"{c.project.base}/distributedtask/environments"
    found = values(
        call("get", f"{base}?name={urllib.parse.quote(name)}&{API}")
    )
    said = "kept"
    if found:
        environment_id = int(found[0]["id"])
    else:
        made = call(
            "post",
            f"{base}?{API}",
            {"name": name, "description": "Deployed by pyfabricops."},
        )
        environment_id, said = int(made["id"]), "created"
    checks = f"{c.project.base}/pipelines/checks/configurations"
    have = {
        str(check.get("type", {}).get("id", "")).lower()
        for check in values(
            call(
                "get",
                f"{checks}?resourceType=environment"
                f"&resourceId={environment_id}&{PREVIEW}",
            )
        )
    }
    resource = {"type": "environment", "id": str(environment_id)}
    wanted: dict[str, dict[str, Any]] = {
        EXCLUSIVE_LOCK: {
            "type": {"id": EXCLUSIVE_LOCK, "name": "ExclusiveLock"},
            "settings": {},
        }
    }
    if approve:
        wanted[APPROVAL] = {
            "type": {"id": APPROVAL, "name": "Approval"},
            "settings": {
                "approvers": [{"id": c.me}],
                "executionOrder": 1,
                "minRequiredApprovers": 1,
                "instructions": "Deploy to this environment?",
                "blockedApprovers": [],
                "requesterCannotBeApprover": False,
            },
        }
    added = []
    for type_id, check in wanted.items():
        if type_id in have:
            continue
        call(
            "post",
            f"{checks}?{PREVIEW}",
            check | {"resource": resource, "timeout": TIMEOUT},
        )
        added.append(check["type"]["name"])
    if added:
        said += f", with {' and '.join(added)} added"
    return environment_id, said


def pipeline(c: Context, suffix: str, path: str) -> tuple[int | None, str]:
    """The ID of a pipeline, created when missing and origin has its YAML."""
    name = f"{c.project.repository}-{suffix}"
    base = f"{c.project.base}/pipelines"
    for found in values(call("get", f"{base}?{API}")):
        if found.get("name") == name:
            return int(found["id"]), f"{name} kept"
    item = request(
        "get",
        f"{c.project.base}/git/repositories/{c.repository_id}/items"
        f"?path={urllib.parse.quote('/' + path)}&{API}",
    )
    if not item.success:
        return None, (
            f"{name} not created, as origin does not have {path} on its "
            "default branch yet: push it and run pyfabricops cicd-init "
            "--sign-in again"
        )
    made = call(
        "post",
        f"{base}?{API}",
        {
            "name": name,
            "folder": "\\",
            "configuration": {
                "type": "yaml",
                "path": f"/{path}",
                "repository": {
                    "id": c.repository_id,
                    "type": "azureReposGit",
                },
            },
        },
    )
    return int(made["id"]), f"{name} created"


def authorize(
    c: Context, pipeline_id: int, kind: str, resource_id: int
) -> None:
    """Let a pipeline use a variable group or an environment."""
    call(
        "patch",
        f"{c.project.base}/pipelines/pipelinepermissions/{kind}/"
        f"{resource_id}?{PREVIEW}",
        {"pipelines": [{"id": pipeline_id, "authorized": True}]},
    )


def build_validation(c: Context, pipeline_id: int, branch: str) -> str:
    """A Build Validation policy with the CI on a branch, if missing."""
    ref = f"refs/heads/{branch}"
    base = f"{c.project.base}/policy/configurations"
    for policy in values(call("get", f"{base}?{API}")):
        settings = policy.get("settings") or {}
        if (
            str(policy.get("type", {}).get("id", "")).lower()
            == BUILD_VALIDATION
            and settings.get("buildDefinitionId") == pipeline_id
            and any(
                s.get("refName") == ref
                and s.get("repositoryId") == c.repository_id
                for s in settings.get("scope") or []
            )
        ):
            return "kept"
    call(
        "post",
        f"{base}?{API}",
        {
            "isEnabled": True,
            "isBlocking": True,
            "type": {"id": BUILD_VALIDATION},
            "settings": {
                "buildDefinitionId": pipeline_id,
                "displayName": "CI",
                "manualQueueOnly": False,
                "queueOnSourceUpdateOnly": True,
                "validDuration": 720,
                "scope": [
                    {
                        "repositoryId": c.repository_id,
                        "refName": ref,
                        "matchKind": "exact",
                    }
                ],
            },
        },
    )
    return "created"


# All of it ------------------------------------------------------------------


def set_up(
    project: Project,
    environments: Sequence[Environment],
    *,
    tenant: str,
    client_id: str | None,
    secrets: Mapping[str, str],
    say: Callable[[str], None],
    principal_id: str | None = None,
) -> bool:
    """
    Set up what the pipelines need in the project; True when all of it is
    there, False when something is left to do, which it says.
    """
    try:
        c = patiently(lambda: context(project))
    except Refused as e:
        say(f"Azure DevOps {project.label}: nothing set up: {e}.")
        return False
    complete = True
    if principal_id:
        try:
            said = patiently(lambda: member(c, principal_id))
        except Refused as error:
            complete = False
            said = (
                f"not added: {error}. Adding a member takes a Project "
                "Collection Administrator of the organization; a service "
                "principal created just now may take a few minutes to be "
                "found: run pyfabricops cicd-init --sign-in again"
            )
        say(f"Azure DevOps service principal: {said}.")
    deployed = [e for e in environments if e.branches]
    approved = {e.name for e in production(environments)}
    groups: dict[str, int] = {}
    targets: dict[str, int] = {}
    # The environments a dropped or refused call left half set up.
    failed: list[Environment] = []
    for e in deployed:
        secret = secrets.get(e.name)
        variables = (
            {
                "FAB-TENANT-ID": e.tenant or tenant,
                "FAB-CLIENT-ID": client_id,
                "FAB-CLIENT-SECRET": secret,
            }
            if secret and client_id
            else None
        )
        try:
            group_id, said = patiently(
                lambda: variable_group(c, e.name, variables)
            )
        except Refused as error:
            group_id, said = None, f"not set up: {error}"
            failed.append(e)
        say(f"Azure DevOps variable group fabric-{e.name}: {said}.")
        if group_id is None:
            complete = False
        else:
            groups[e.name] = group_id
        try:
            targets[e.name], said = patiently(
                lambda: environment(c, e.name, e.name in approved)
            )
        except Refused as error:
            complete, said = False, f"not set up: {error}"
            if e not in failed:
                failed.append(e)
        say(f"Azure DevOps environment {e.name}: {said}.")
    ids: dict[str, int] = {}
    for suffix, path in PIPELINES.items():
        try:
            pipeline_id, said = patiently(lambda: pipeline(c, suffix, path))
        except Refused as error:
            pipeline_id, said = None, f"{suffix} not created: {error}"
        say(f"Azure DevOps pipeline {said}.")
        if pipeline_id is None:
            complete = False
        else:
            ids[suffix] = pipeline_id
    if "deploy" in ids:
        try:
            for group_id in groups.values():
                patiently(
                    lambda: authorize(
                        c, ids["deploy"], "variablegroup", group_id
                    )
                )
            for target_id in targets.values():
                patiently(
                    lambda: authorize(
                        c, ids["deploy"], "environment", target_id
                    )
                )
            say(
                "Azure DevOps: the deploy pipeline may use the variable "
                "groups and the environments."
            )
        except Refused as error:
            complete = False
            say(f"Azure DevOps: the deploy pipeline not authorized: {error}.")
        for e in failed:
            say(
                f"Azure DevOps: until fabric-{e.name} and the environment "
                f"{e.name} are set up, each deploy of "
                f"{', '.join(e.branches)} waits for a permission on them: "
                "run pyfabricops cicd-init --sign-in again."
            )
    if "ci" in ids:
        for branch in protected_branches(environments):
            try:
                said = patiently(
                    lambda: build_validation(c, ids["ci"], branch)
                )
            except Refused as error:
                complete, said = False, f"not created: {error}"
            say(f"Azure DevOps Build Validation on {branch}: {hide(said)}.")
    return complete
