"""Write the files of a repository that deploys with pyfabricops.

``pyfabricops cicd-init`` first signs you in through the browser, which
gives the tenant of the environments. Then it asks a few questions (the CI
platform, the workspace and branch of each environment, whether one is
connected to Git, whether there are Fabric Apps) and writes
``environments.yml``, the pipelines and what goes with them, in an empty
folder or a repository. With your sign-in it also sets up Fabric and
Entra (see ``provision``): the workspaces that do not exist yet, the
service principal and its access, ``.env.<environment>``; in Git (see
``git_setup``): the first commit, the branches and the push to origin; and
on the CI platform (see ``github`` and ``azure_devops``): the secrets,
the environments and their approvals, the pipelines and the protection
of the branches. It shows all of it before doing anything::

    pyfabricops cicd-init
    pyfabricops cicd-init --offline       # the files only, no sign-in
    pyfabricops cicd-init --answers answers.yml --yes
    pyfabricops cicd-init --dry-run

In a repository that already has ``environments.yml`` it asks nothing: it
reads that file and rewrites the pipelines, and the pyfabricops line of
``requirements.txt``, for the version that runs it. That is how a
repository moves to a newer pyfabricops. It never changes
``environments.yml``, nor a file it does not own once it exists, such as
``README.md``, ``tests/`` or ``fabric-workspace/``. ``--sign-in`` sets up
its environments in Fabric and Entra too.

``--answers`` takes the answers from a file: environments.yml as it
should be, plus an ``init`` mapping::

    init:
      platform: github          # or azure
      apps: false               # Fabric Apps from Rayfin projects in apps/
      capacity: F2-Sales        # of each workspace to create; none: Pro
      servicePrincipal: new     # or the client ID of an existing one
      remote: https://github.com/contoso/sales  # origin, when it has none
    environments:
      dev: { workspace: Sales-DEV, branch: develop, gitConnected: true }
      prod: { workspace: Sales-PRD, branch: main }
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

from .._version import __version__
from . import azure_devops, git_setup, github, provision
from .config import (
    CONFIG_NAME,
    GUID,
    NAME,
    NOT_CONNECTED,
    SOURCE_NAME,
    Environment,
    after,
    parse,
    record_from,
    waves,
)
from .config import root as root_folder

PLATFORMS = ("github", "azure")
TEMPLATES = files("pyfabricops.cicd") / "templates"
# The first line of each pipeline it writes, which cicd-check reads.
MARK = "# Written by pyfabricops cicd-init {version}: run it again to update."
MARKED = re.compile(r"^# Written by pyfabricops cicd-init (\S+):")
# The pipelines of each platform: where they go, from which template.
PIPELINES = {
    "github": {
        ".github/workflows/ci.yml": "github/ci.yml",
        ".github/workflows/deploy.yml": "github/deploy.yml",
    },
    "azure": {
        "azure-pipelines/ci.yml": "azure/ci.yml",
        "azure-pipelines/deploy.yml": "azure/deploy.yml",
    },
}
# What it writes once and leaves to the repository after.
OWNED_BY_REPOSITORY = {
    ".gitignore": "common/gitignore",
    ".env.example": "common/env.example",
    ".python-version": "common/python-version",
    "pytest.ini": "common/pytest.ini",
    "tests/README.md": "common/tests-README.md",
    f"{SOURCE_NAME}/README.md": "common/fabric-workspace-README.md",
}
REQUIREMENTS = "requirements.txt"
# What a repository made from pyfabricops-template holds that the command
# replaces.
LEGACY = (
    "scripts",
    "pyproject.toml",
    "uv.lock",
    ".github/workflows/template-quality.yml",
)


@dataclass
class Answers:
    """What the repository is: its platform, apps and environments."""

    platform: str
    apps: bool
    # The content of environments.yml: apps, defaults and environments.
    config: dict[str, Any] = field(default_factory=dict)
    # For the sign-in: the capacity of each workspace to create (a name,
    # an ID, or none) and the service principal (a client ID, or new);
    # None: asked.
    capacity: str | None = None
    principal: str | None = None
    # The URL of origin, when the repository has none; None: asked.
    remote: str | None = None

    @property
    def environments(self) -> dict[str, dict[str, Any]]:
        """The environments of the configuration, by name."""
        found = self.config.get("environments") or {}
        return found if isinstance(found, dict) else {}


@dataclass(frozen=True)
class Change:
    """A file to write, and why."""

    path: str
    content: str
    # create, update or keep (already as it should be).
    action: str


# Writing environments.yml ---------------------------------------------------


def scalar(value: Any) -> str:
    """A value as YAML reads it back the same, plain when it can be."""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    try:
        if yaml.safe_load(f"k: {text}") == {"k": text}:
            return text
    except yaml.YAMLError:
        pass
    return json.dumps(text, ensure_ascii=False)


def block(content: Mapping[str, Any], indent: int) -> list[str]:
    """A mapping as YAML lines, indented."""
    dumped = yaml.safe_dump(
        dict(content),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=1000,
    )
    return [" " * indent + line for line in dumped.splitlines()]


HEADER = """\
# Every environment this repository deploys to. Check it with
# pyfabricops environments --check, and see pyfabricops deploy --help.
# Names: lowercase letters, digits and "-"; each is also the name of an
# environment of GitHub or Azure DevOps, with the credentials of its
# service principal.
"""

APPS_COMMENT = """\
# The Fabric Apps of the repository, one Rayfin project in apps/<name>/
# each (see apps/README.md). An app is deployed only to the environments
# that list it below, and only once its folder holds package.json."""

NO_APPS = (
    APPS_COMMENT
    + """
# apps:
#   sales:
#     item: Sales App            # the name of its item in each workspace
"""
)

DEFAULTS_COMMENT = """\
# What every environment deployed through the API has unless it says
# otherwise: tenant, valueSet, parameters, connections and keep. valueSet
# is the value set made active in every variable library after a
# deployment: every library must have one of this exact name."""

NO_DEFAULTS = (
    DEFAULTS_COMMENT
    + """
# defaults:
#   valueSet: Production
"""
)

GIT_COMMENT = """\
  # The environment Fabric Git integration writes: its workspace is
  # connected to its branch, on the fabric-workspace folder. No run deploys
  # its items; a run of its branch updates it from Git, and pyfabricops
  # deploy reads its items to translate their IDs into those of the
  # others; those of another tenant read them from fabric-workspace.ids.json,
  # which pyfabricops snapshot writes."""

TENANT_COMMENT = """\
    # The tenant of the workspace. When given, a run whose credentials are
    # of another tenant stops before it calls Fabric."""

EXAMPLES = """\
    # The text parameters of each semantic model, by model and parameter
    # name. Quote every value: YAML reads 5432 as a number and yes as true.
    # parameters:
    #   Sales:
    #     Server: "<server>.database.windows.net"

    # The connection of this environment in place of each connection of
    # dev, by name or ID, such as the source of a mirrored database.
    # connections:
    #   sql-erp-dev: sql-erp-prod

    # The orphans --allow-deletions leaves in the workspace, as regular
    # expressions matched against the whole display name.
    # keep:
    #   - "Sandbox .*"

    # The wave of the environment among those of its branch: a run deploys
    # it once no environment of a lower wave failed. Without it, wave 1.
    # wave: 2
"""

# The order of the keys of an environment in the file.
ORDER = (
    "workspace",
    "branch",
    "gitConnected",
    "tenant",
    "valueSet",
    "parameters",
    "connections",
    "keep",
    "apps",
)


def render_environment(
    name: str, raw: Mapping[str, Any], examples: bool
) -> list[str]:
    """The lines of one environment, with what explains it."""
    lines: list[str] = []
    if raw.get("gitConnected"):
        lines.append(GIT_COMMENT)
    lines.append(f"  {name}:")
    for key in ("workspace", "branch"):
        if raw.get(key) is not None:
            value = raw[key]
            if isinstance(value, list):
                lines += block({key: value}, 4)
            else:
                lines.append(f"    {key}: {scalar(value)}")
    if raw.get("gitConnected"):
        lines.append("    gitConnected: true")
    lines.append(TENANT_COMMENT)
    if raw.get("tenant"):
        lines.append(f"    tenant: {scalar(raw['tenant'])}")
    else:
        lines.append("    # tenant: 00000000-0000-0000-0000-000000000000")
    rest = {
        k: raw[k]
        for k in ORDER[4:]
        if k in raw and raw[k] not in (None, {}, [])
    }
    rest.update(
        {k: v for k, v in raw.items() if k not in ORDER and v is not None}
    )
    if rest:
        lines += block(rest, 4)
    if examples and not raw.get("gitConnected") and not rest:
        lines.append("")
        lines.append(EXAMPLES.rstrip("\n"))
    return lines


def render(config: Mapping[str, Any]) -> str:
    """environments.yml for a configuration, with comments."""
    parts = [HEADER]
    apps = config.get("apps")
    if apps:
        parts.append(APPS_COMMENT + "\n" + "\n".join(block({"apps": apps}, 0)))
    else:
        parts.append(NO_APPS.rstrip("\n"))
    defaults = config.get("defaults")
    if defaults:
        parts.append(
            DEFAULTS_COMMENT
            + "\n"
            + "\n".join(block({"defaults": defaults}, 0))
        )
    else:
        parts.append(NO_DEFAULTS.rstrip("\n"))
    lines = ["environments:"]
    examples = True
    for index, (name, raw) in enumerate(
        (config.get("environments") or {}).items()
    ):
        if index:
            lines.append("")
        lines += render_environment(name, raw or {}, examples)
        if not (raw or {}).get("gitConnected"):
            examples = False
    parts.append("\n".join(lines))
    return "\n\n".join(parts) + "\n"


# Writing the pipelines ------------------------------------------------------


def template(name: str) -> str:
    """The text of a template of the package."""
    return (TEMPLATES / name).read_text(encoding="utf-8")


def azure_list(text: str, entries: Sequence[tuple[str, Sequence[str]]]) -> str:
    """
    deploy.yml of Azure DevOps with these environments in its parameter,
    each with those of an earlier wave, whose stages it waits for.
    """
    lines = text.splitlines(keepends=True)
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if line.strip() == "- name: environments"
        ),
        None,
    )
    if start is None:
        raise SystemExit("azure-pipelines/deploy.yml: no environments list.")
    default = next(
        i for i in range(start, len(lines)) if lines[i].strip() == "default:"
    )
    indent = lines[default][
        : len(lines[default]) - len(lines[default].lstrip())
    ]
    end = default + 1
    while (
        end < len(lines)
        and lines[end].strip().startswith("- ")
        and (len(lines[end]) - len(lines[end].lstrip()) > len(indent))
    ):
        end += 1
    items = [
        f"{indent}  - {{ name: {name}, after: [{', '.join(before)}] }}\n"
        for name, before in entries
    ]
    return "".join(lines[: default + 1] + items + lines[end:])


def azure_record(text: str, source: str) -> str:
    """
    deploy.yml of Azure DevOps whose recordFrom parameter names the
    environment whose IDs the Record stage records, or none.
    """
    lines = text.splitlines(keepends=True)
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if line.strip() == "- name: recordFrom"
        ),
        None,
    )
    if start is None:
        raise SystemExit("azure-pipelines/deploy.yml: no recordFrom.")
    default = next(
        i
        for i in range(start, len(lines))
        if lines[i].strip().startswith("default:")
    )
    indent = lines[default][
        : len(lines[default]) - len(lines[default].lstrip())
    ]
    value = source or "''"
    lines[default] = f"{indent}default: {value}\n"
    return "".join(lines)


def github_waves(text: str, later: Sequence[int]) -> str:
    """
    deploy.yml of GitHub Actions with a job per wave after the first: a copy
    of the deploy job, deploy-wave-<n>, that reads matrix_<n> and starts once
    no job of an earlier wave failed. A matrix has no order among its rows,
    hence a job per wave.
    """
    if not later:
        return text
    lines = text.splitlines(keepends=True)
    outputs = next(
        i
        for i, line in enumerate(lines)
        if line.strip() == "any: ${{ steps.plan.outputs.any }}"
    )
    start = next(i for i, line in enumerate(lines) if line == "  deploy:\n")
    indent = lines[outputs][
        : len(lines[outputs]) - len(lines[outputs].lstrip())
    ]
    added = [
        f"{indent}{key}_{wave}: ${{{{ steps.plan.outputs.{key}_{wave} }}}}\n"
        for wave in later
        for key in ("matrix", "any")
    ]
    job = "".join(lines[start:])
    jobs: list[str] = []
    before = ["deploy"]
    for wave in later:
        copy = job
        for old, new in (
            ("  deploy:\n", f"  deploy-wave-{wave}:\n"),
            (
                "    name: Deploy ${{ matrix.environment }}\n",
                f"    name: Deploy ${{{{ matrix.environment }}}} (wave {wave})\n",
            ),
            (
                "    needs: [resolve, record]\n",
                f"    needs: [resolve, record, {', '.join(before)}]\n",
            ),
            (
                "      && needs.resolve.outputs.any == 'true' }}\n",
                f"      && needs.resolve.outputs.any_{wave} == 'true' }}}}\n",
            ),
            (
                "fromJSON(needs.resolve.outputs.matrix)",
                f"fromJSON(needs.resolve.outputs.matrix_{wave})",
            ),
        ):
            if copy.count(old) != 1:
                raise SystemExit(
                    "github/deploy.yml: the deploy job is not as expected."
                )
            copy = copy.replace(old, new)
        jobs.append(
            f"\n  # Wave {wave}: once no job of an earlier wave failed.\n"
        )
        jobs.append(copy)
        before.append(f"deploy-wave-{wave}")
    head = lines[: outputs + 1] + added + lines[outputs + 1 : start]
    return "".join(head) + job + "".join(jobs)


def pipeline(
    platform: str, source: str, environments: Sequence[Environment]
) -> str:
    """A pipeline of the platform, marked with the version that wrote it."""
    text = template(source)
    if source == "azure/deploy.yml":
        text = azure_list(
            text,
            [
                (e.name, after(e, environments))
                for e in environments
                if e.branches
            ],
        )
        text = azure_record(text, record_from(environments))
    if source == "github/deploy.yml":
        text = github_waves(text, [w for w in waves(environments) if w > 1])
    return MARK.format(version=__version__) + "\n" + text


def requirements(current: str | None, requirement: str) -> str:
    """requirements.txt with this pyfabricops line, the others kept."""
    header = (
        "# What every run of the pipelines installs. A change here deploys\n"
        "# every environment again; pyfabricops cicd-init writes the\n"
        "# pyfabricops line, and keeps the others, such as what your tests\n"
        "# need.\n"
    )
    if current is None:
        return f"{header}{requirement}\n"
    lines = current.splitlines()
    pyfabricops = re.compile(r"^\s*pyfabricops\b", re.IGNORECASE)
    if any(pyfabricops.match(line) for line in lines):
        lines = [
            requirement if pyfabricops.match(line) else line for line in lines
        ]
    else:
        lines.append(requirement)
    return "\n".join(lines) + "\n"


def readme(
    answers: Answers, environments: Sequence[Environment], title: str
) -> str:
    """The README of the repository: what it holds, and what is left."""
    rows = {
        "github": "| `.github/workflows/` | The CI of each pull request, "
        "and the deploy of each branch |\n",
        "azure": "| `azure-pipelines/` | The CI of each pull request, and "
        "the deploy of each branch |\n",
    }
    text = template("common/README.md")
    text = text.replace("@@TITLE@@", title)
    text = text.replace(
        "@@APPS_ROW@@",
        "| `apps/` | The Fabric Apps, one Rayfin project each |\n"
        if answers.apps
        else "",
    )
    text = text.replace("@@PIPELINES_ROW@@", rows[answers.platform])
    steps = "\n".join(
        f"{n}. {step}"
        for n, step in enumerate(next_steps(answers, environments), 1)
    )
    return text.replace("@@STEPS@@", steps)


def next_steps(
    answers: Answers,
    environments: Sequence[Environment],
    *,
    signed_in: bool = False,
    secrets_set: bool = False,
    pushed: bool = False,
    ci_set: bool | None = None,
    uncommitted: Sequence[str] = (),
) -> list[str]:
    """
    What is left to do outside the repository, step by step: less once
    the sign-in has set up the service principal (``signed_in``), the
    secrets of the GitHub environments (``secrets_set``), the push of the
    branches (``pushed``) and what Azure DevOps needs (``ci_set``: True
    when all of it, False when cicd-init set up part of it and said what
    is left, None when it did not try). ``uncommitted`` are the files
    cicd-init wrote in a repository with commits, that it leaves to you
    to commit.
    """
    deployed = [e for e in environments if e.branches]
    names = ", ".join(e.name for e in deployed) or "none"
    allowed = (
        "Fabric API access allowed for service principals in the tenant "
        "settings of Fabric, for it or a security group it belongs to"
    )
    steps = (
        [f"For the service principal cicd-init set up: {allowed}."]
        if signed_in
        else [
            "A service principal per tenant, a Contributor of the workspaces "
            f"of its environments, with {allowed}: pyfabricops cicd-init "
            "--sign-in creates the workspaces that do not exist yet, and "
            "creates the service principal or takes yours and gives it "
            "access.",
        ]
    )
    if answers.platform == "github":
        if not secrets_set:
            steps += [
                f"A GitHub environment per environment ({names}), with the "
                "secrets FAB_TENANT_ID, FAB_CLIENT_ID and FAB_CLIENT_SECRET "
                "of its service principal (Settings > Environments).",
            ]
    elif ci_set is False:
        steps += [
            "What cicd-init said above it could not set up on Azure DevOps: "
            "run pyfabricops cicd-init --sign-in again, which keeps what is "
            "done.",
        ]
    elif ci_set is None:
        steps += [
            "A variable group per environment, named fabric-<environment> "
            f"({', '.join(f'fabric-{e.name}' for e in deployed)}), with "
            "FAB-TENANT-ID, FAB-CLIENT-ID and FAB-CLIENT-SECRET, this one "
            "secret (Pipelines > Library).",
            f"An environment per environment ({names}), with an Exclusive "
            "Lock check, and an approval on production (Pipelines > "
            "Environments).",
            "The pipelines azure-pipelines/deploy.yml and "
            "azure-pipelines/ci.yml (Pipelines > New pipeline > Existing "
            "Azure Pipelines YAML file), the CI one as the Build Validation "
            "of each branch that deploys.",
        ]
    if uncommitted:
        steps += [
            f"Commit and push what cicd-init wrote ({', '.join(uncommitted)})"
            ", through a pull request where the branch is protected: the "
            "pipelines read it from the remote.",
        ]
    connected = next((e for e in environments if e.git_connected), None)
    if connected is not None:
        branch = connected.branches[0] if connected.branches else "its branch"
        token = (
            " For GitHub it asks for a fine-grained token that can read and "
            "write the contents of the repository, as GitHub has no API to "
            "make one."
            if answers.platform == "github"
            else ""
        )
        if not pushed:
            steps += [f"Push the repository, with main and {branch}."]
        steps += [
            f"Connect the workspace of {connected.name} to Git: pyfabricops "
            "git-connect. It signs you in through the browser, creates the "
            "source control connection, which you own, connects the "
            f"workspace to {branch} and the folder {SOURCE_NAME} as you, "
            "gives you and the service principal of "
            f".env.{connected.name} Git credentials, and commits the items "
            "of the workspace. The service principal needs no more than "
            f"Contributor.{token}",
        ]
    elif not pushed:
        steps += ["Push the repository."]
    steps += [
        "For each semantic model that imports data, a shareable cloud "
        "connection to its source in each environment, of which the "
        "service principal is a user.",
    ]
    return steps


# Asking -------------------------------------------------------------------


class Prompter:
    """Asks the questions, with a default for each."""

    def __init__(
        self,
        read: Callable[[str], str] = input,
        say: Callable[[str], None] = print,
    ) -> None:
        self.read = read
        self.say = say

    def text(
        self,
        question: str,
        default: str | None = None,
        required: bool = True,
        check: Callable[[str], str | None] | None = None,
    ) -> str:
        """A line of text; blank takes the default."""
        hint = f" [{default}]" if default else ""
        while True:
            answer = self.read(f"{question}{hint}: ").strip() or default or ""
            if not answer and required:
                self.say("  An answer is needed.")
                continue
            problem = check(answer) if (check and answer) else None
            if problem:
                self.say(f"  {problem}")
                continue
            return answer

    def yes(self, question: str, default: bool) -> bool:
        """Yes or no."""
        hint = "Y/n" if default else "y/N"
        while True:
            answer = self.read(f"{question} [{hint}]: ").strip().lower()
            if not answer:
                return default
            if answer in ("y", "yes", "s", "sim"):
                return True
            if answer in ("n", "no", "nao", "não"):
                return False
            self.say("  Answer y or n.")

    def choice(
        self, question: str, options: Sequence[str], default: str
    ) -> str:
        """One of some options."""
        listed = "/".join(options)
        return self.text(
            f"{question} ({listed})",
            default,
            check=lambda a: None if a in options else f"One of {listed}.",
        )


def _name(taken: Sequence[str]) -> Callable[[str], str | None]:
    """A check of a new name: its form, and that it is free."""

    def check(answer: str) -> str | None:
        if not NAME.fullmatch(answer):
            return "Lowercase letters, digits and '-'."
        if answer in taken:
            return f"{answer} is taken."
        return None

    return check


def _tenant(answer: str) -> str | None:
    """A check of a tenant ID."""
    return None if GUID.fullmatch(answer) else "The ID of a tenant (a GUID)."


def ask_environment(
    ask: Prompter,
    name: str,
    branch: str,
    tenant: str | None = None,
    ask_tenant: bool = True,
) -> dict[str, Any]:
    """
    The workspace, branch and tenant of an environment. The tenant signed
    in to is the tenant, or the default answer with ``ask_tenant``.
    """
    result: dict[str, Any] = {
        "workspace": ask.text(f"  Workspace of {name} (name or ID)"),
        "branch": ask.text(f"  Branch that deploys to {name}", branch),
    }
    if not ask_tenant and tenant:
        result["tenant"] = tenant
        return result
    hint = "the one signed in to" if tenant else "blank: not checked"
    answer = ask.text(
        f"  Tenant of {name} (ID; {hint})",
        tenant,
        required=False,
        check=_tenant,
    )
    if answer:
        result["tenant"] = answer.lower()
    return result


def ask_answers(ask: Prompter, tenant: str | None = None) -> Answers:
    """
    The answers, asked one by one. Signed in, dev and prod are of the
    tenant signed in to; another environment may be of another one.
    """
    platform = ask.choice("CI platform", PLATFORMS, "github")
    environments: dict[str, dict[str, Any]] = {}
    for name, branch in (("dev", "develop"), ("prod", "main")):
        ask.say(f"\nEnvironment {name}")
        environments[name] = ask_environment(
            ask, name, branch, tenant, ask_tenant=tenant is None
        )
    while ask.yes(
        "\nAdd an environment? (each client on the same branch is one more)",
        False,
    ):
        name = ask.text("  Name", check=_name(list(environments)))
        environments[name] = ask_environment(ask, name, "main", tenant)
    if ask.yes(
        "\nIs one of them connected to Git (Fabric Git integration)?", True
    ):
        connected = ask.choice(
            "Which one", list(environments), next(iter(environments))
        )
        environments[connected]["gitConnected"] = True
    apps = ask.yes("Fabric Apps from Rayfin projects in apps/?", False)
    return Answers(platform, apps, {"environments": environments})


# Reading what there is ------------------------------------------------------


def from_answers(text: str) -> Answers:
    """The answers of a file: environments.yml with an init mapping."""
    loaded = yaml.safe_load(text) or {}
    if not isinstance(loaded, dict):
        raise SystemExit("The answers are not a mapping.")
    init = loaded.pop("init", None) or {}
    if not isinstance(init, dict):
        raise SystemExit("init of the answers is not a mapping.")
    unknown = set(init) - {
        "platform",
        "apps",
        "capacity",
        "servicePrincipal",
        "remote",
    }
    if unknown:
        raise SystemExit(f"init: unknown key {', '.join(sorted(unknown))}.")
    platform = init.get("platform", "github")
    if platform not in PLATFORMS:
        raise SystemExit(f"init: platform is one of {', '.join(PLATFORMS)}.")
    apps = bool(init.get("apps", bool(loaded.get("apps"))))
    capacity = init.get("capacity")
    principal = init.get("servicePrincipal")
    remote = init.get("remote")
    return Answers(
        platform=platform,
        apps=apps,
        config=loaded,
        capacity=None if capacity is None else str(capacity),
        principal=None if principal is None else str(principal),
        remote=None if remote is None else str(remote),
    )


def platform_of(root: Path) -> str | None:
    """github or azure, by the pipelines the repository holds, if one."""
    github = (root / ".github" / "workflows" / "deploy.yml").is_file()
    azure = (root / "azure-pipelines" / "deploy.yml").is_file()
    if github != azure:
        return "github" if github else "azure"
    return None


def existing(root: Path, platform: str | None) -> Answers:
    """The answers a repository with environments.yml gives."""
    text = (root / CONFIG_NAME).read_text(encoding="utf-8-sig")
    config = yaml.safe_load(text) or {}
    found = platform or platform_of(root)
    if found is None:
        raise SystemExit(
            "The repository holds the pipelines of no platform, or of both: "
            "name one with --platform github or --platform azure."
        )
    apps = bool(config.get("apps")) or (root / "apps").is_dir()
    return Answers(found, apps, config)


# Writing --------------------------------------------------------------------


def changes(
    answers: Answers, root: Path, requirement: str, config_text: str | None
) -> list[Change]:
    """What to write: each file, and whether it is new or changes."""
    environments = parse(config_text or render(answers.config))
    wanted: dict[str, str] = {}
    owned: dict[str, str] = {}
    if config_text is None:
        owned[CONFIG_NAME] = render(answers.config)
    for path, source in PIPELINES[answers.platform].items():
        wanted[path] = pipeline(answers.platform, source, environments)
    current = root / REQUIREMENTS
    wanted[REQUIREMENTS] = requirements(
        current.read_text(encoding="utf-8") if current.is_file() else None,
        requirement,
    )
    owned["README.md"] = readme(answers, environments, root.name)
    for path, source in OWNED_BY_REPOSITORY.items():
        owned[path] = template(source)
    if answers.apps:
        owned["apps/README.md"] = template("apps/README.md")

    result: list[Change] = []
    for path, content in owned.items():
        if not (root / path).exists():
            result.append(Change(path, content, "create"))
    for path, content in wanted.items():
        file = root / path
        if not file.is_file():
            result.append(Change(path, content, "create"))
        elif file.read_text(encoding="utf-8") != content:
            result.append(Change(path, content, "update"))
        else:
            result.append(Change(path, content, "keep"))
    return sorted(result, key=lambda c: c.path)


def write(root: Path, planned: Sequence[Change]) -> None:
    """Write each file that is new or changes."""
    for change in planned:
        if change.action == "keep":
            continue
        file = root / change.path
        file.parent.mkdir(parents=True, exist_ok=True)
        # LF, as Git keeps it and the agents of the pipelines read it.
        with open(file, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(change.content)


def ci_lines(
    platform: str,
    setup: provision.Plan | None,
    repository: git_setup.GitPlan | None,
    environments: Sequence[Environment],
) -> list[str]:
    """What the sign-in sets up on the CI platform, one action per line."""
    if setup is None or repository is None:
        return []
    if platform == "github":
        return github.lines(setup.github, environments) if setup.github else []
    project = (
        azure_devops.project_of(repository.remote)
        if repository.remote
        else None
    )
    if project is None:
        return [
            "  skip    Azure DevOps: it takes a remote origin on Azure Repos"
        ]
    return azure_devops.lines(project, environments, setup.principal.name)


def set_up_ci(
    platform: str,
    setup: provision.Plan,
    repository: git_setup.GitPlan,
    environments: Sequence[Environment],
    say: Callable[[str], None] = print,
) -> bool | None:
    """
    Set up the CI platform once the files are written and the branches
    pushed: on Azure DevOps True when nothing is left to do there, False
    when something is, which it says; None when it set up none of it.
    """
    if platform == "github":
        if setup.github:
            github.protect(setup.github, environments, repository.pushed, say)
        return None
    project = (
        azure_devops.project_of(repository.remote)
        if repository.remote
        else None
    )
    if project is None:
        return None
    principal = setup.principal
    return azure_devops.set_up(
        project,
        environments,
        tenant=setup.person.tenant,
        client_id=principal.client_id,
        secrets=principal.secrets,
        say=say,
        principal_id=principal.object_id,
    )


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Write the files of the repository; 0 when written or nothing to do."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Write environments.yml, the pipelines and what goes "
        "with them, for a repository that deploys with pyfabricops.",
    )
    parser.add_argument(
        "--answers", type=Path, help="take the answers from this file"
    )
    parser.add_argument(
        "--platform",
        choices=PLATFORMS,
        help="the CI platform, when environments.yml exists already",
    )
    parser.add_argument(
        "--requirement",
        default=f"pyfabricops=={__version__}",
        help="the pyfabricops line of requirements.txt. Default: %(default)s",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show, write and set up nothing (signed in, it still reads "
        "what there is)",
    )
    parser.add_argument(
        "--yes", action="store_true", help="write without asking to confirm"
    )
    parser.add_argument(
        "--capacity",
        help="signed in: the capacity of each workspace to create, by name "
        "or ID, or none for Pro; default: asked (init.capacity of the "
        "answers)",
    )
    parser.add_argument(
        "--client-id",
        help="signed in: the client ID of the service principal of the "
        "pipelines, or new to create one; default: asked "
        "(init.servicePrincipal of the answers)",
    )
    parser.add_argument(
        "--remote",
        help="signed in: the URL of the repository on GitHub or Azure Repos "
        "to add as origin and push to, when the repository has no origin; "
        "default: asked (init.remote of the answers)",
    )
    online = parser.add_mutually_exclusive_group()
    online.add_argument(
        "--offline",
        action="store_true",
        help="write the files only: no sign-in, nothing set up in Fabric or "
        "Entra",
    )
    online.add_argument(
        "--sign-in",
        action="store_true",
        help="in a repository with environments.yml, sign in and set up its "
        "environments in Fabric and Entra too",
    )
    parser.add_argument(
        "--another-account",
        action="store_true",
        help="open the browser to sign in, even when a sign-in is kept from "
        "an earlier run, such as to use another account",
    )
    args = parser.parse_args(argv)
    ask = Prompter()
    root = root_folder()
    config_text: str | None = None
    fresh = not (root / CONFIG_NAME).is_file()
    if not fresh and args.answers:
        parser.error(
            f"{root / CONFIG_NAME} exists: it gives the answers, so "
            "--answers is not taken."
        )
    if fresh and args.yes and not args.answers:
        parser.error("--yes without --answers: nothing to answer with.")
    person: provision.Person | None = None
    if (fresh and not args.offline) or args.sign_in:
        ask.say(
            "Signing in (the browser opens unless an earlier sign-in is "
            "kept): what cicd-init sets up in Fabric and Entra is done as you."
        )
        person = provision.sign_in(fresh=args.another_account)
        ask.say(
            f"Signed in as {person.username}, tenant {person.tenant} "
            "(--another-account to sign in as someone else).\n"
        )
    if not fresh:
        answers = existing(root, args.platform)
        config_text = (root / CONFIG_NAME).read_text(encoding="utf-8-sig")
        ask.say(f"Reading {CONFIG_NAME} of {root}.")
    elif args.answers:
        answers = from_answers(args.answers.read_text(encoding="utf-8"))
        if person is not None:
            for raw in answers.environments.values():
                if isinstance(raw, dict):
                    raw.setdefault("tenant", person.tenant)
    else:
        answers = ask_answers(ask, person.tenant if person else None)
    for raw in answers.environments.values():
        if isinstance(raw, dict) and raw.get("gitConnected"):
            for key in NOT_CONNECTED:
                raw.pop(key, None)

    planned = changes(answers, root, args.requirement, config_text)
    environments = parse(config_text or render(answers.config))
    repository = (
        git_setup.plan(
            ask,
            root,
            environments,
            platform=answers.platform,
            remote=args.remote or answers.remote,
            interactive=not args.yes,
        )
        if person is not None
        else None
    )
    setup = (
        provision.plan(
            ask,
            person,
            root,
            environments,
            capacity=args.capacity or answers.capacity,
            principal=args.client_id or answers.principal,
            interactive=not args.yes,
            platform=answers.platform,
            remote=repository.remote if repository else None,
        )
        if person is not None
        else None
    )
    ci = ci_lines(answers.platform, setup, repository, environments)
    ask.say("")
    for change in planned:
        ask.say(f"  {change.action:<7} {change.path}")
    if repository is not None:
        ask.say("\nIn Git:")
        for line in repository.lines():
            ask.say(line)
    if setup is not None:
        ask.say(f"\nIn Fabric and Entra, as {setup.person.username}:")
        for line in setup.lines():
            ask.say(line)
    if ci:
        where = "GitHub" if answers.platform == "github" else "Azure DevOps"
        ask.say(f"\nOn {where}:")
        for line in ci:
            ask.say(line)
    legacy = [path for path in LEGACY if (root / path).exists()]
    if legacy:
        ask.say(
            "\nFrom pyfabricops-template, and replaced by the pyfabricops "
            f"command: {', '.join(legacy)}. Delete them with git rm -r."
        )
    if all(c.action == "keep" for c in planned) and setup is None:
        ask.say("\nNothing to write.")
        return 0
    if args.dry_run:
        ask.say("\nDry run: nothing written or set up.")
        return 0
    question = "Write these files?" if setup is None else "Do all of this?"
    if not args.yes and not ask.yes(f"\n{question}", True):
        ask.say("Nothing written.")
        return 1
    # The files first: the .gitignore that keeps .env.<environment> out of
    # Git is among them.
    write(root, planned)
    ready = repository is not None and git_setup.prepare(
        repository, [c.path for c in planned], ask.say
    )
    code = provision.apply(setup, ask.say) if setup is not None else 0
    pushed = (
        ready
        and repository is not None
        and git_setup.push(repository, ask.say)
    )
    ci_set: bool | None = None
    if setup is not None and repository is not None and ready:
        ci_set = set_up_ci(
            answers.platform, setup, repository, environments, ask.say
        )
    steps = "\n".join(
        f"{n}. {step}"
        for n, step in enumerate(
            next_steps(
                answers,
                environments,
                signed_in=setup is not None,
                secrets_set=bool(
                    setup and setup.github and setup.principal.secrets
                ),
                pushed=pushed,
                ci_set=ci_set,
                uncommitted=git_setup.changed(
                    root, [c.path for c in planned if c.action != "keep"]
                ),
            ),
            1,
        )
    )
    ask.say(
        f"\nDone. Before the first deploy (also in README.md):\n{steps}"
        "\n\nThen: pyfabricops cicd-check."
    )
    return code
