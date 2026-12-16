"""
What ``pyfabricops cicd-init`` sets up in Fabric and Entra once you sign
in through the browser, so that nothing is left to do in the portal:

- the tenant of each environment, taken from the sign-in;
- each workspace that does not exist yet, created by you, on the capacity
  you choose, so that you are its Admin;
- the service principal of the pipelines: an existing one, by its client
  ID, or a new one, which you own, with a secret per environment;
- the service principal as a Contributor of each workspace: it never needs
  to be Admin, as ``pyfabricops git-connect`` connects the workspace to Git
  with your sign-in;
- ``.env.<environment>`` with its credentials, for a local run, and, on
  GitHub, the secrets of each GitHub environment, set with ``gh``;
- a check that the service principal reads each workspace.

Run again, what is done already is left as it is. An environment of
another tenant than the one you signed in to is left out: sign in to that
one with ``pyfabricops cicd-init --sign-in`` from its repository.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import requests
from dotenv import dotenv_values

import pyfabricops as pf

from .config import GUID, Environment
from .credentials import (
    FABRIC_SCOPE,
    TOKEN_URL,
    hide,
    keep_secret,
    read_secret,
)

# The role of the service principal in each workspace: enough to deploy,
# to update the workspace connected to Git and to commit from it.
ROLE = "Contributor"
# How long a new service principal may take to be seen by Fabric, and its
# new secret to sign in.
PROPAGATION_SECONDS = 180
PROPAGATION_STEP = 10
FABRIC_API = "https://api.fabric.microsoft.com/v1"


class Asker(Protocol):
    """What asks the questions: scaffold.Prompter."""

    def say(self, text: str) -> None: ...

    def text(
        self,
        question: str,
        default: str | None = None,
        required: bool = True,
        check: Callable[[str], str | None] | None = None,
    ) -> str: ...


@dataclass(frozen=True)
class Person:
    """Who signed in through the browser."""

    tenant: str
    object_id: str
    username: str


def sign_in(tenant: str | None = None, fresh: bool = False) -> Person:
    """
    Sign in, through the browser unless a sign-in is kept; every call after
    runs as that person. ``fresh`` opens the browser anyway.
    """
    me = pf.sign_in(tenant, fresh=fresh)
    return Person(me["tenant_id"], me["object_id"], me["username"])


# Calling Fabric and Graph ---------------------------------------------------


def request(
    method: Literal["get", "post", "patch", "delete"],
    endpoint: str,
    payload: Mapping[str, Any] | None = None,
    *,
    audience: Literal["fabric", "graph"] = "fabric",
) -> pf.ApiResult:
    """Call Fabric or Graph as whoever is signed in."""
    return pf.api_request(
        endpoint,
        method=method,
        payload=dict(payload) if payload is not None else None,
        audience=audience,
        support_pagination=method == "get" and audience == "fabric",
        return_result=True,
    )


def reason(result: pf.ApiResult) -> str:
    """What a failed call answered, in one line fit for a log."""
    text = str(result.error or result.status_code)
    try:
        content = json.loads(text)
    except ValueError:
        return hide(text)
    error = content.get("error") if isinstance(content, dict) else None
    if isinstance(error, dict):  # Graph
        content = error
    if isinstance(content, dict):
        code = content.get("errorCode") or content.get("code")
        message = content.get("message")
        if code or message:
            return hide(": ".join(str(p) for p in (code, message) if p))
    return hide(text)


def required(result: pf.ApiResult, doing: str, hint: str = "") -> Any:
    """The data of a call that must succeed; stops otherwise."""
    if not result.success:
        raise SystemExit(f"Could not {doing}: {reason(result)}{hint}")
    return result.data


# What there is --------------------------------------------------------------


@dataclass(frozen=True)
class Capacity:
    """A capacity a workspace can be created on."""

    id: str
    name: str
    sku: str

    @property
    def label(self) -> str:
        """Its name and SKU, for a question and the plan."""
        return f"{self.name} ({self.sku})" if self.sku else self.name


def capacities() -> list[Capacity]:
    """The active capacities the person signed in can create workspaces on."""
    data = required(request("get", "/capacities"), "list the capacities")
    found = data if isinstance(data, list) else (data or {}).get("value", [])
    return [
        Capacity(
            str(c["id"]), str(c.get("displayName", c["id"])), c.get("sku", "")
        )
        for c in found
        if str(c.get("state", "Active")).lower() == "active"
    ]


def find_workspace(name: str) -> str | None:
    """The ID of a workspace, by name or ID, if the person can see it."""
    found = pf.resolve_workspace(name)
    return str(found) if found else None


@dataclass
class Principal:
    """The service principal of the pipelines."""

    # Its name: of the one found, or of the one to create.
    name: str
    # Its application (client) ID; None for one to create.
    client_id: str | None = None
    # The object ID of its service principal, which roles are given to.
    object_id: str | None = None
    # Its secret for each environment: a new one each when it is created,
    # the one given otherwise, none when you set them yourself.
    secrets: dict[str, str] = field(default_factory=dict)

    @property
    def new(self) -> bool:
        """Whether it is to be created."""
        return self.client_id is None


def find_principal(client_id: str) -> Principal | None:
    """The service principal of an application, by its client ID."""
    result = request(
        "get",
        f"/servicePrincipals?$filter=appId eq '{client_id}'"
        "&$select=id,appId,displayName",
        audience="graph",
    )
    found = (required(result, "read Entra ID") or {}).get("value") or []
    if not found:
        return None
    return Principal(
        name=str(found[0].get("displayName") or client_id),
        client_id=str(found[0]["appId"]),
        object_id=str(found[0]["id"]),
    )


def create_principal(name: str, environments: Sequence[str]) -> Principal:
    """
    A new application and its service principal, owned by the person
    signed in, with a secret per environment.
    """
    app = required(
        request(
            "post",
            "/applications",
            {"displayName": name, "signInAudience": "AzureADMyOrg"},
            audience="graph",
        ),
        f"register the application {name}",
        ". The tenant may not let users register applications: give the "
        "client ID of an existing service principal instead.",
    )
    principal = Principal(name=name, client_id=str(app["appId"]))
    deadline = time.monotonic() + PROPAGATION_SECONDS
    while True:
        created = request(
            "post",
            "/servicePrincipals",
            {"appId": app["appId"]},
            audience="graph",
        )
        if created.success or time.monotonic() > deadline:
            break
        time.sleep(PROPAGATION_STEP)
    principal.object_id = str(
        required(created, f"create the service principal of {name}")["id"]
    )
    for environment in environments:
        password = required(
            request(
                "post",
                f"/applications/{app['id']}/addPassword",
                {
                    "passwordCredential": {
                        "displayName": f"pyfabricops {environment}"
                    }
                },
                audience="graph",
            ),
            f"make a secret of {name} for {environment}",
        )
        secret = str(password["secretText"])
        keep_secret(secret)
        principal.secrets[environment] = secret
    return principal


def grant(
    workspace_id: str, principal: Principal, *, patient: bool = False
) -> Literal["added", "kept"]:
    """
    Make the service principal a Contributor of a workspace; one with a
    role already keeps it. A new service principal can take minutes to be
    seen by Fabric: ``patient`` waits for it.
    """
    deadline = time.monotonic() + (PROPAGATION_SECONDS if patient else 0)
    while True:
        result = request(
            "post",
            f"/workspaces/{workspace_id}/roleAssignments",
            {
                "principal": {
                    "id": principal.object_id,
                    "type": "ServicePrincipal",
                },
                "role": ROLE,
            },
        )
        if result.success:
            return "added"
        if result.status_code == 409 or "AlreadyHas" in str(result.error):
            return "kept"
        if not patient or time.monotonic() > deadline:
            raise SystemExit(
                f"Could not make {principal.name} a {ROLE} of the workspace: "
                f"{reason(result)}"
            )
        time.sleep(PROPAGATION_STEP)


# Credentials outside Fabric -------------------------------------------------

ENV_HEADER = """\
# The service principal of {environment}, written by pyfabricops cicd-init.
# Git ignores this file: never paste its values anywhere else.
"""


def env_file(root: Path, environment: str) -> Path:
    """The .env of an environment, for a local run."""
    return root / f".env.{environment}"


def known_credentials(root: Path, environment: str) -> dict[str, str]:
    """FAB_CLIENT_ID and FAB_CLIENT_SECRET of .env.<environment> or .env."""
    found: dict[str, str] = {}
    for path in (env_file(root, environment), root / ".env"):
        if path.is_file():
            for key, value in dotenv_values(path).items():
                if value and key not in found:
                    found[key] = value
    return found


def write_env(
    root: Path, environment: str, tenant: str, principal: Principal
) -> Literal["written", "kept", "not ignored", "no secret"]:
    """
    Write .env.<environment> when missing, and only when Git ignores it,
    so that a secret never lands in a commit.
    """
    path = env_file(root, environment)
    secret = principal.secrets.get(environment)
    if path.exists():
        return "kept"
    if not secret or not principal.client_id:
        return "no secret"
    # 0: ignored; 1: not ignored; 128: not a repository, whose .gitignore
    # cicd-init has just written.
    if run("git", "check-ignore", "-q", path.name, cwd=root).returncode == 1:
        return "not ignored"
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(
            ENV_HEADER.format(environment=environment)
            + f"FAB_TENANT_ID={tenant}\n"
            f"FAB_CLIENT_ID={principal.client_id}\n"
            f"FAB_CLIENT_SECRET={secret}\n"
        )
    return "written"


def run(
    *args: str, stdin: str | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a program; its output kept, never printed."""
    return subprocess.run(
        list(args),
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )


def github_repository(root: Path, remote: str | None = None) -> str | None:
    """
    owner/name of the GitHub repository of origin, or of ``remote`` when
    origin is yet to be added, when gh can use it.
    """
    gh = shutil.which("gh")
    if gh is None:
        return None
    if remote is None:
        found = run("git", "remote", "get-url", "origin", cwd=root)
        if found.returncode != 0:
            return None
        remote = found.stdout
    from .git_connect import parse_remote

    try:
        repository = parse_remote(remote)
    except SystemExit:
        return None
    if repository.provider != "GitHub":
        return None
    if run(gh, "auth", "status").returncode != 0:
        return None
    return f"{repository.details['ownerName']}/{repository.details['repositoryName']}"


def set_github_secrets(
    repository: str, environment: str, values: Mapping[str, str]
) -> tuple[list[str], str | None]:
    """
    Create the GitHub environment if missing, and set those of its secrets
    it does not have yet, through stdin, never the command line. An
    environment that exists keeps its protection rules, and a secret that
    exists keeps its value.

    Returns:
        The names of the secrets set, and what went wrong, if anything.
    """
    gh = shutil.which("gh") or "gh"
    endpoint = f"repos/{repository}/environments/{environment}"
    if run(gh, "api", endpoint).returncode != 0:
        made = run(gh, "api", "-X", "PUT", endpoint)
        if made.returncode != 0:
            return [], hide(made.stderr.strip() or "gh api failed")
    listed = run(
        gh,
        "secret",
        "list",
        "--env",
        environment,
        "--repo",
        repository,
        "--json",
        "name",
    )
    if listed.returncode != 0:
        return [], hide(listed.stderr.strip() or "gh secret list failed")
    have = {s["name"] for s in json.loads(listed.stdout or "[]")}
    missing = {k: v for k, v in values.items() if k not in have}
    for name, value in missing.items():
        done = run(
            gh,
            "secret",
            "set",
            name,
            "--env",
            environment,
            "--repo",
            repository,
            stdin=value,
        )
        if done.returncode != 0:
            return [], hide(
                done.stderr.strip() or f"gh secret set {name} failed"
            )
    return list(missing), None


def reads_workspace(
    tenant: str, client_id: str, secret: str, workspace_id: str
) -> str | None:
    """
    Whether the service principal signs in and reads the workspace, waiting
    for a new secret or role to take effect; what fails, if anything.
    """
    deadline = time.monotonic() + PROPAGATION_SECONDS
    problem = ""
    while True:
        token = requests.post(
            TOKEN_URL.format(tenant=tenant),
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": secret,
                "scope": FABRIC_SCOPE,
            },
            timeout=60,
        )
        if token.status_code == 200:
            access = token.json()["access_token"]
            keep_secret(access)
            read = requests.get(
                f"{FABRIC_API}/workspaces/{workspace_id}",
                headers={"Authorization": f"Bearer {access}"},
                timeout=60,
            )
            if read.ok:
                return None
            problem = f"{read.status_code} reading the workspace"
            if read.status_code == 401:
                problem += (
                    ": a Fabric administrator must allow service principals "
                    "to use Fabric APIs (tenant settings), for it or a "
                    "security group it belongs to"
                )
        else:
            problem = f"sign-in {token.status_code}"
        if time.monotonic() > deadline:
            return hide(problem)
        time.sleep(PROPAGATION_STEP)


# The plan -------------------------------------------------------------------


@dataclass
class Workspace:
    """The workspace of an environment, found or to create."""

    environment: str
    name: str
    # Its ID; None for one to create.
    id: str | None = None
    # The capacity of one to create; None for a Pro workspace.
    capacity: Capacity | None = None
    # Whether the service principal got a role in it.
    granted: str = ""


@dataclass
class Plan:
    """What the sign-in sets up, shown before it is done."""

    person: Person
    root: Path
    workspaces: list[Workspace]
    principal: Principal
    # owner/name of the GitHub repository whose environments get the
    # secrets; None when not on GitHub or gh cannot.
    github: str | None = None
    # The environments left out: of another tenant.
    elsewhere: list[str] = field(default_factory=list)
    # The CI platform: github or azure; None, not said.
    platform: str | None = None

    @property
    def environments(self) -> list[str]:
        """The environments set up."""
        return [w.environment for w in self.workspaces]

    def lines(self) -> list[str]:
        """The plan, one action per line."""
        lines: list[str] = []
        for w in self.workspaces:
            if w.id:
                lines.append(f"  keep    workspace {w.name} ({w.environment})")
            else:
                on = (
                    f"on {w.capacity.label}"
                    if w.capacity
                    else "Pro, no capacity"
                )
                lines.append(
                    f"  create  workspace {w.name} ({w.environment}), {on}, "
                    "with you as Admin"
                )
        p = self.principal
        if p.new:
            lines.append(
                f"  create  service principal {p.name}, owned by you, with a "
                f"secret per environment ({', '.join(self.environments)})"
            )
        else:
            lines.append(f"  keep    service principal {p.name}")
        names = ", ".join(w.name for w in self.workspaces)
        lines.append(f"  grant   {p.name} {ROLE} of {names}")
        for environment in self.environments:
            path = env_file(self.root, environment)
            if path.exists():
                lines.append(f"  keep    {path.name}")
            elif p.new or p.secrets.get(environment):
                lines.append(f"  create  {path.name}")
        if self.github and (p.new or p.secrets):
            lines.append(
                f"  set     FAB_TENANT_ID, FAB_CLIENT_ID and FAB_CLIENT_SECRET "
                f"of the GitHub environments {', '.join(self.environments)} "
                f"of {self.github}, those they do not have yet"
            )
        elif self.platform == "github" and not self.github:
            lines.append(
                "  skip    the secrets of the GitHub environments: they take "
                "gh, installed and signed in (gh auth login), and a remote "
                "origin on GitHub"
            )
        for environment in self.elsewhere:
            lines.append(
                f"  skip    {environment}: of another tenant than the one you "
                "signed in to"
            )
        return lines


def ask_capacity(
    ask: Asker, workspace: str, choices: Sequence[Capacity], default: str
) -> Capacity | None:
    """The capacity of a workspace to create, from a numbered list."""
    ask.say(
        f"\n  {workspace} does not exist: it will be created. On which capacity?"
    )
    for n, capacity in enumerate(choices, 1):
        ask.say(f"    {n}. {capacity.label}")
    ask.say("    0. none: a Pro workspace (Power BI items only)")
    numbers = [str(n) for n in range(len(choices) + 1)]
    answer = ask.text(
        "  Capacity (number)",
        default,
        check=lambda a: (
            None if a in numbers else f"A number, 0 to {len(choices)}."
        ),
    )
    return choices[int(answer) - 1] if answer != "0" else None


def pick_capacity(given: str, choices: Sequence[Capacity]) -> Capacity | None:
    """A capacity by name or ID, or none; stops when unknown."""
    if given.lower() in ("none", "pro", ""):
        return None
    for capacity in choices:
        if given.lower() in (capacity.id.lower(), capacity.name.lower()):
            return capacity
    raise SystemExit(
        f"No active capacity {given} that you can use: one of "
        f"{', '.join(c.name for c in choices) or 'none'}, or none."
    )


def ask_principal(
    ask: Asker,
    default_name: str,
    known: Mapping[str, str],
    environments: Sequence[str],
    read_secret: Callable[[str], str] = read_secret,
) -> Principal:
    """The service principal: found by client ID, or one to create."""
    while True:
        client_id = ask.text(
            "\nService principal of the pipelines: its client ID "
            "(blank: create one)",
            known.get("FAB_CLIENT_ID"),
            required=False,
            check=lambda a: (
                None if GUID.fullmatch(a) else "A client ID (a GUID)."
            ),
        )
        if not client_id:
            return Principal(name=default_name)
        principal = find_principal(client_id)
        if principal is not None:
            break
        ask.say(
            f"  No service principal of client ID {client_id} in the tenant."
        )
    secret = (
        known.get("FAB_CLIENT_SECRET")
        if known.get("FAB_CLIENT_ID", "").lower() == client_id.lower()
        else None
    ) or read_secret(
        "  Its secret, for .env.<environment> and the CI (not shown; blank: "
        "you set them yourself): "
    ).strip()
    if secret:
        keep_secret(secret)
        principal.secrets = {e: secret for e in environments}
    return principal


def plan(
    ask: Asker,
    person: Person,
    root: Path,
    environments: Sequence[Environment],
    *,
    capacity: str | None = None,
    principal: str | None = None,
    interactive: bool = True,
    platform: str = "github",
    remote: str | None = None,
) -> Plan:
    """
    What to set up for the environments of the tenant signed in to, asking
    what the answers do not say: the capacity of each workspace to create,
    and the service principal. ``remote`` is the URL of origin, when it is
    yet to be added.
    """
    mine = [e for e in environments if e.tenant in (None, person.tenant)]
    elsewhere = [e.name for e in environments if e not in mine]
    workspaces = [
        Workspace(e.name, e.workspace, find_workspace(e.workspace))
        for e in mine
    ]
    missing = [w for w in workspaces if w.id is None]
    if missing:
        choices = capacities()
        default = "1" if choices else "0"
        for w in missing:
            if capacity is not None:
                w.capacity = pick_capacity(capacity, choices)
            elif interactive:
                w.capacity = ask_capacity(ask, w.name, choices, default)
                default = (
                    str(choices.index(w.capacity) + 1) if w.capacity else "0"
                )
            else:
                raise SystemExit(
                    f"Workspace {w.name} does not exist: give the capacity to "
                    "create it on with init.capacity in the answers (a name, "
                    "an ID, or none)."
                )
    names = [w.environment for w in workspaces]
    known: dict[str, str] = {}
    for name in names:
        known = known or known_credentials(root, name)
    default_name = f"pyfabricops-{root.name}"
    if principal is not None:
        found = (
            Principal(name=default_name)
            if principal.lower() == "new"
            else find_principal(principal)
        )
        if found is None:
            raise SystemExit(f"No service principal of client ID {principal}.")
        if (
            not found.new
            and known.get("FAB_CLIENT_ID", "").lower() == principal.lower()
        ):
            if known.get("FAB_CLIENT_SECRET"):
                found.secrets = {n: known["FAB_CLIENT_SECRET"] for n in names}
    elif interactive:
        found = ask_principal(ask, default_name, known, names)
    else:
        raise SystemExit(
            "Which service principal: give init.servicePrincipal in the "
            "answers (a client ID, or new to create one)."
        )
    return Plan(
        person=person,
        root=root,
        workspaces=workspaces,
        principal=found,
        github=(
            github_repository(root, remote) if platform == "github" else None
        ),
        elsewhere=elsewhere,
        platform=platform,
    )


def apply(plan: Plan, say: Callable[[str], None] = print) -> int:
    """Do what the plan says; 0 when the service principal reads it all."""
    principal = plan.principal
    created_now = principal.new
    if created_now:
        say(f"Creating the service principal {principal.name}...")
        plan.principal = principal = create_principal(
            principal.name, plan.environments
        )
        say(f"  client ID {principal.client_id}")
    for w in plan.workspaces:
        if w.id is None:
            result = request(
                "post",
                "/workspaces",
                {"displayName": w.name}
                | ({"capacityId": w.capacity.id} if w.capacity else {}),
            )
            if not result.success and "AlreadyExists" in str(result.error):
                raise SystemExit(
                    f"Workspace {w.name} exists already, but you have no "
                    "access to it: ask an Admin of it for one, or give the "
                    "environment another workspace in environments.yml."
                )
            created = required(result, f"create the workspace {w.name}")
            w.id = str(created["id"])
            say(f"Workspace {w.name}: created.")
        w.granted = grant(w.id, principal, patient=created_now)
        say(
            f"Workspace {w.name}: {principal.name} "
            + (
                "is a "
                if w.granted == "added"
                else "had a role already, kept; not made a "
            )
            + ROLE
            + "."
        )
    for environment in plan.environments:
        done = write_env(plan.root, environment, plan.person.tenant, principal)
        if done == "written":
            say(f".env.{environment}: written.")
        elif done == "not ignored":
            say(
                f".env.{environment}: not written, as Git does not ignore it: "
                "add .env.* to .gitignore and run this again."
            )
    if plan.github and principal.secrets:
        for environment in plan.environments:
            secret = principal.secrets.get(environment)
            if not secret:
                continue
            values = {
                "FAB_TENANT_ID": plan.person.tenant,
                "FAB_CLIENT_ID": str(principal.client_id),
                "FAB_CLIENT_SECRET": secret,
            }
            done, problem = set_github_secrets(
                plan.github, environment, values
            )
            kept = [name for name in values if name not in done]
            if problem:
                said = f"not set: {problem}"
            else:
                said = (
                    f"set {', '.join(done)}" if done else "nothing set"
                ) + (
                    f"; kept {', '.join(kept)}, which it had already"
                    if kept
                    else ""
                )
            say(f"GitHub environment {environment}: {said}.")
    code = 0
    for w in plan.workspaces:
        secret = principal.secrets.get(w.environment)
        if not secret or not w.id:
            continue
        problem = reads_workspace(
            plan.person.tenant, str(principal.client_id), secret, w.id
        )
        if problem:
            code = 1
            say(
                f"{w.environment}: the service principal cannot read {w.name} yet: {problem}"
            )
        else:
            say(f"{w.environment}: the service principal reads {w.name}.")
    return code
