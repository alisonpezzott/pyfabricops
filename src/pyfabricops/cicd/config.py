"""
The environments a repository deploys to, all in ``environments.yml``.

The file at the root of the repository says everything that tells the
environments apart: the workspace of each, the branch that deploys to it,
the tenant it lives in, the value set of its variable libraries, the
parameters of its semantic models, the connections that replace those of
dev, the orphans a deployment leaves in place and the Fabric Apps it
holds. So the pipelines hold no environment of their own: they ask which
environments a branch deploys to.

::

    apps:                       # the Fabric Apps, one folder of apps/ each
      sales:
        item: Sales App         # the name of its item in every workspace

    defaults:                   # what every environment deployed through
      valueSet: Production      # the API has, unless it says otherwise

    environments:
      dev:
        workspace: Sales-DEV
        branch: develop
        gitConnected: true
      prod:
        workspace: Sales-PRD
        branch: main
        tenant: <tenant-id>
        apps:
          sales:
            semanticModels:
              sales: Sales Model

Several environments may share a branch, such as the production of each
client of a consultancy, each in its own tenant: a push to that branch
deploys to every one of them, each with its own credentials, all at once,
or in waves: an environment of ``wave: 2`` waits for every environment of
wave 1 the run deploys, and starts only when they all succeeded.

An environment in another tenant than the one connected to Git cannot read
it, so its runs translate the IDs of dev from ``fabric-workspace.ids.json``,
the record ``pyfabricops snapshot`` writes of the workspace connected to
Git.

The repository is the nearest folder, from the current one up, that holds
``environments.yml``, unless ``set_root`` names another.

The command answers the pipelines::

    pyfabricops environments --branch main   # the environments, one a line
    pyfabricops environments --check         # validates the file, and the
                                             # list of azure-pipelines/
    pyfabricops environments --names         # every environment, one a line
"""

from __future__ import annotations

import argparse
import fnmatch
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import yaml

CONFIG_NAME = "environments.yml"
# The folder of one YAML file per environment, before environments.yml.
LEGACY_NAME = "environments"
# The Fabric Apps, one Rayfin project per folder.
APPS_NAME = "apps"
# The items of the workspace, as Fabric Git integration writes them.
SOURCE_NAME = "fabric-workspace"
# The record of the IDs of the workspace connected to Git, for the
# environments of another tenant, which cannot read it.
IDS_NAME = "fabric-workspace.ids.json"
# The deploy pipeline of each platform.
AZURE_DEPLOY = "azure-pipelines/deploy.yml"
GITHUB_DEPLOY = ".github/workflows/deploy.yml"

_root: Path | None = None


def find_root(start: Path) -> Path:
    """Find the repository a folder is in.

    Args:
        start: The folder to search from, such as the current one.

    Returns:
        The nearest folder, from ``start`` up, that holds
        ``environments.yml``; ``start`` itself when none does.
    """
    start = start.resolve()
    for folder in (start, *start.parents):
        if (folder / CONFIG_NAME).is_file():
            return folder
    return start


def set_root(path: Path | str | None) -> None:
    """Name the repository the commands work on.

    Args:
        path: Its root folder, or None to find it again from the current
            folder.
    """
    global _root
    _root = Path(path).resolve() if path is not None else None


def root() -> Path:
    """The root of the repository the commands work on."""
    return _root if _root is not None else find_root(Path.cwd())


def config_file() -> Path:
    """The environments.yml of the repository."""
    return root() / CONFIG_NAME


def apps_folder() -> Path:
    """The folder of the Fabric Apps of the repository."""
    return root() / APPS_NAME


def source_folder() -> Path:
    """The folder of the items of the workspace."""
    return root() / SOURCE_NAME


def ids_file() -> Path:
    """The record of the IDs of the workspace connected to Git."""
    return root() / IDS_NAME


TOP_KEYS = {"apps", "defaults", "environments"}
KEYS = {
    "workspace",
    "branch",
    "tenant",
    "gitConnected",
    "valueSet",
    "parameters",
    "connections",
    "keep",
    "apps",
    "wave",
}
# What defaults may give: what an environment deployed through the API
# usually shares with the others.
DEFAULT_KEYS = {"tenant", "valueSet", "parameters", "connections", "keep"}
# What an environment connected to Git cannot have: no run deploys its
# items, so nothing would use them.
NOT_CONNECTED = ("valueSet", "parameters", "connections", "keep")
APP_KEYS = {"item"}
ENVIRONMENT_APP_KEYS = {"item", "workspace", "semanticModels"}
# Lowercase letters, digits and "-": the same name for the environment of
# GitHub or Azure DevOps, the folder of an app and --environment, on any
# system.
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
# An alias of fabric.yaml, as the app code uses it.
ALIAS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
GUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SemanticModel:
    """A semantic model an app reads, by name or ID."""

    workspace: str
    model: str


@dataclass(frozen=True)
class App:
    """A Fabric App of an environment."""

    # The folder of apps/ it lives in.
    name: str
    # The name of its item in the workspace.
    item: str
    # The workspace of its item: that of the environment, unless it says.
    workspace: str
    # The semantic models it reads, by the alias the app code uses.
    semantic_models: Mapping[str, SemanticModel]

    @property
    def folder(self) -> Path:
        """The Rayfin project of the app."""
        return apps_folder() / self.name

    @property
    def present(self) -> bool:
        """Whether its folder holds an app yet, as the template does not."""
        return (self.folder / "package.json").is_file()


@dataclass(frozen=True)
class Environment:
    """An environment, as environments.yml describes it."""

    name: str
    workspace: str
    # The branches that deploy to it, as names or globs such as release/*.
    branches: tuple[str, ...]
    # The tenant its workspace lives in, if the file says: checked against
    # the credentials of the run before any call to Fabric.
    tenant: str | None
    # Whether its workspace is connected to Git, whose IDs the items hold.
    git_connected: bool
    # The value set made active in each variable library, if any.
    value_set: str | None
    # The parameter values of each semantic model, as the file gives them.
    parameters: Mapping[str, Mapping[str, str]]
    # The connection of this environment in place of each one of dev, by
    # name or ID, such as the source of a mirrored database.
    connections: Mapping[str, str] = field(default_factory=dict)
    # The names of the orphans --allow-deletions leaves in the workspace.
    keep: tuple[re.Pattern[str], ...] = ()
    # Its Fabric Apps, by the folder of each.
    apps: Mapping[str, App] = field(default_factory=dict)
    # Its wave: a run deploys it once every environment of a lower wave it
    # deploys succeeded.
    wave: int = 1

    @property
    def where(self) -> str:
        """The place of the environment, for a message."""
        return f"{CONFIG_NAME} ({self.name})"

    def keeps(self, name: str) -> bool:
        """Whether an orphan of this name stays in the workspace."""
        return any(pattern.fullmatch(name) for pattern in self.keep)

    def deploys(self, branch: str) -> bool:
        """Whether a branch deploys to this environment."""
        return any(
            fnmatch.fnmatchcase(branch, pattern) for pattern in self.branches
        )


def _text(value: Any) -> bool:
    """Whether a YAML value is a non-empty string."""
    return isinstance(value, str) and bool(value.strip())


def _parameters(
    where: str, raw: Any
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """
    The parameters of each model, and what is wrong with them.

    Every name and value must be text: YAML reads 5432 as a number, and
    yes or on as true, which would reach the model as another text than
    the one written.
    """
    if not isinstance(raw, dict):
        return {}, [f"{where}: parameters is not a mapping."]
    parameters: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for model, values in raw.items():
        if not isinstance(values, dict):
            problems.append(
                f"{where}: parameters of {model} is not a mapping."
            )
            continue
        for name, value in values.items():
            if not isinstance(name, str):
                problems.append(
                    f"{where}: a parameter of {model} is named {name!r}, "
                    "not text; quote it."
                )
            elif not isinstance(value, str):
                problems.append(
                    f"{where}: parameter {name} of {model} is {value!r}, "
                    "not text; quote it."
                )
        parameters[str(model)] = {str(k): str(v) for k, v in values.items()}
    return parameters, problems


def _branches(where: str, raw: Any) -> tuple[tuple[str, ...], list[str]]:
    """The branches of an environment: none, one or a list of them."""
    if raw is None:
        return (), []
    if _text(raw):
        return (str(raw),), []
    if isinstance(raw, list) and raw and all(_text(b) for b in raw):
        return tuple(str(b) for b in raw), []
    return (), [f"{where}: branch is neither a name nor a list of names."]


def _semantic_models(
    where: str, raw: Any, workspace: str
) -> tuple[dict[str, SemanticModel], list[str]]:
    """The semantic models of an app, and what is wrong with them."""
    if raw is None:
        return {}, []
    if not isinstance(raw, dict):
        return {}, [f"{where}: semanticModels is not a mapping."]
    models: dict[str, SemanticModel] = {}
    problems: list[str] = []
    for alias, value in raw.items():
        if not isinstance(alias, str) or not ALIAS.fullmatch(alias):
            problems.append(
                f"{where}: semantic model alias {alias!r} is not an "
                "identifier."
            )
        elif _text(value):
            models[alias] = SemanticModel(workspace, str(value))
        elif (
            isinstance(value, dict)
            and _text(value.get("model"))
            and set(value) <= {"workspace", "model"}
            and (value.get("workspace") is None or _text(value["workspace"]))
        ):
            models[alias] = SemanticModel(
                str(value.get("workspace") or workspace), str(value["model"])
            )
        else:
            problems.append(
                f"{where}: semantic model {alias} is neither a name or ID "
                "nor { workspace, model }."
            )
    return models, problems


def _apps(
    where: str,
    raw: Any,
    declared: Mapping[str, str],
    workspace: str,
) -> tuple[dict[str, App], list[str]]:
    """The apps of an environment, and what is wrong with them."""
    if raw is None:
        return {}, []
    if not isinstance(raw, dict):
        return {}, [f"{where}: apps is not a mapping of app names."]
    apps: dict[str, App] = {}
    problems: list[str] = []
    for name, value in raw.items():
        context = f"{where}, app {name}"
        if name not in declared:
            problems.append(
                f"{context}: not one of the apps of {CONFIG_NAME} "
                f"({', '.join(sorted(declared)) or 'none'})."
            )
            continue
        value = {} if value is None else value
        if not isinstance(value, dict):
            problems.append(f"{context}: not a mapping.")
            continue
        problems += [
            f"{context}: unknown key {key}."
            for key in sorted(set(map(str, value)) - ENVIRONMENT_APP_KEYS)
        ]
        for key in ("item", "workspace"):
            if key in value and not _text(value[key]):
                problems.append(f"{context}: {key} is not a name.")
        app_workspace = str(value.get("workspace") or workspace)
        models, wrong = _semantic_models(
            context, value.get("semanticModels"), app_workspace
        )
        problems += wrong
        apps[name] = App(
            name=name,
            item=str(value.get("item") or declared[name]),
            workspace=app_workspace,
            semantic_models=models,
        )
    return apps, problems


def _declared_apps(raw: Any) -> tuple[dict[str, str], list[str]]:
    """The apps of the file, by folder, with the name of their item."""
    if raw is None:
        return {}, []
    if not isinstance(raw, dict):
        return {}, [f"{CONFIG_NAME}: apps is not a mapping of app names."]
    declared: dict[str, str] = {}
    problems: list[str] = []
    for name, value in raw.items():
        context = f"{CONFIG_NAME}, app {name}"
        if not isinstance(name, str) or not NAME.fullmatch(name):
            problems.append(
                f"{context}: name an app, and its folder of apps/, with "
                "lowercase letters, digits and '-'."
            )
            continue
        if not isinstance(value, dict) or not _text(value.get("item")):
            problems.append(
                f"{context}: give item, the name of the Fabric App item."
            )
            continue
        problems += [
            f"{context}: unknown key {key}."
            for key in sorted(set(map(str, value)) - APP_KEYS)
        ]
        declared[name] = str(value["item"])
    return declared, problems


def _environment(
    name: Any,
    raw: Any,
    defaults: Mapping[str, Any],
    declared: Mapping[str, str],
) -> tuple[Environment | None, list[str]]:
    """An environment of the file, and what is wrong with it."""
    where = f"{CONFIG_NAME} ({name})"
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None, [
            f"{where}: name an environment with lowercase letters, digits "
            "and '-'."
        ]
    if not isinstance(raw, dict):
        return None, [f"{where}: not a mapping of keys."]
    problems = [
        f"{where}: unknown key {key}."
        for key in sorted(set(map(str, raw)) - KEYS)
    ]
    git_connected = raw.get("gitConnected", False)
    if not isinstance(git_connected, bool):
        problems.append(f"{where}: gitConnected is not true or false.")
        git_connected = False
    if git_connected:
        problems += [
            f"{where}: {key}, but it is connected to Git, and no run "
            "deploys its items."
            for key in NOT_CONNECTED
            if key in raw
        ]
        # Only the tenant of the defaults applies to it.
        content = {
            **{k: v for k, v in defaults.items() if k == "tenant"},
            **raw,
        }
    else:
        content = {**defaults, **raw}
    workspace = content.get("workspace")
    if not _text(workspace):
        problems.append(f"{where}: no workspace.")
    branches, wrong = _branches(where, content.get("branch"))
    problems += wrong
    tenant = content.get("tenant")
    if tenant is not None and not (
        isinstance(tenant, str) and GUID.fullmatch(tenant)
    ):
        problems.append(f"{where}: tenant is not the ID of a tenant.")
        tenant = None
    value_set = content.get("valueSet")
    if value_set is not None and not _text(value_set):
        problems.append(f"{where}: valueSet is not a name.")
    parameters, wrong = _parameters(where, content.get("parameters", {}))
    problems += wrong
    connections = content.get("connections", {})
    if not isinstance(connections, dict) or not all(
        _text(k) and _text(v) for k, v in connections.items()
    ):
        problems.append(
            f"{where}: connections is not a mapping of the connection of "
            "dev to the one of this environment, by name or ID."
        )
        connections = {}
    keep = content.get("keep", [])
    patterns: list[re.Pattern[str]] = []
    if not isinstance(keep, list):
        problems.append(f"{where}: keep is not a list of names.")
    else:
        for entry in keep:
            try:
                patterns.append(re.compile(str(entry)))
            except re.error as error:
                problems.append(f"{where}: keep {entry!r}: {error}.")
    apps, wrong = _apps(where, content.get("apps"), declared, str(workspace))
    problems += wrong
    wave = content.get("wave", 1)
    if isinstance(wave, bool) or not isinstance(wave, int) or wave < 1:
        problems.append(f"{where}: wave is not a whole number from 1.")
    if problems:
        return None, problems
    return (
        Environment(
            name=name,
            workspace=str(workspace),
            branches=branches,
            tenant=tenant.lower() if tenant else None,
            git_connected=git_connected,
            value_set=value_set,
            parameters=parameters,
            connections=dict(connections),
            keep=tuple(patterns),
            apps=apps,
            wave=wave,
        ),
        [],
    )


def parse(text: str) -> list[Environment]:
    """
    The environments of the text of environments.yml; exits when it is
    wrong, or when its environments do not fit together.
    """
    content = yaml.safe_load(text) or {}
    if not isinstance(content, dict):
        raise SystemExit(f"{CONFIG_NAME}: not a mapping of keys.")
    problems = [
        f"{CONFIG_NAME}: unknown key {key}."
        for key in sorted(set(map(str, content)) - TOP_KEYS)
    ]
    defaults = content.get("defaults") or {}
    if not isinstance(defaults, dict):
        problems.append(f"{CONFIG_NAME}: defaults is not a mapping.")
        defaults = {}
    problems += [
        f"{CONFIG_NAME}: defaults cannot give {key}, which is each "
        "environment's own."
        for key in sorted(set(map(str, defaults)) - DEFAULT_KEYS)
    ]
    declared, wrong = _declared_apps(content.get("apps"))
    problems += wrong
    raw = content.get("environments")
    if not isinstance(raw, dict) or not raw:
        problems.append(f"{CONFIG_NAME}: no environments.")
        raw = {}
    environments: list[Environment] = []
    for name, value in raw.items():
        environment, wrong = _environment(name, value, defaults, declared)
        problems += wrong
        if environment is not None:
            environments.append(environment)
    if problems:
        raise SystemExit("\n".join(problems))
    connected = [e.name for e in environments if e.git_connected]
    if len(connected) > 1:
        problems.append(
            "One environment at most is connected to Git, not "
            f"{', '.join(connected)}."
        )
    # Every environment of an app binds the same aliases, as the code of
    # the app reads them all.
    for app in sorted(declared):
        aliases = {
            e.name: frozenset(e.apps[app].semantic_models)
            for e in environments
            if app in e.apps
        }
        if len(set(aliases.values())) > 1:
            listed = "; ".join(
                f"{name}: {', '.join(sorted(a)) or 'none'}"
                for name, a in aliases.items()
            )
            problems.append(
                f"App {app}: the environments do not bind the same semantic "
                f"model aliases, which its code needs in all ({listed})."
            )
    if problems:
        raise SystemExit("\n".join(problems))
    return sorted(environments, key=lambda e: e.name)


def read_all() -> list[Environment]:
    """Every environment of environments.yml; exits when it is wrong."""
    return _read_all(root())


@cache
def _read_all(folder: Path) -> list[Environment]:
    """Every environment of the environments.yml of a repository."""
    legacy = folder / LEGACY_NAME
    if legacy.is_dir() and any(legacy.glob("*.yml")):
        raise SystemExit(
            f"{LEGACY_NAME}/ holds one file per environment, which "
            f"{CONFIG_NAME} replaces: move each file under environments: "
            f"in {CONFIG_NAME}, by its name, then delete the folder (see "
            "Migrating in the CI/CD docs of pyfabricops)."
        )
    config = folder / CONFIG_NAME
    if not config.is_file():
        raise SystemExit(
            f"No {CONFIG_NAME} in {folder} nor in a folder above it: run "
            "the command in a repository, or give --root."
        )
    return parse(config.read_text(encoding="utf-8-sig"))


def names() -> list[str]:
    """The names of the environments."""
    return [e.name for e in read_all()]


def read_environment(name: str) -> Environment:
    """The environment of a name; exits when there is none."""
    for environment in read_all():
        if environment.name == name:
            return environment
    raise SystemExit(
        f"No environment {name} in {CONFIG_NAME}. Known: {', '.join(names())}."
    )


def git_environment() -> Environment | None:
    """The environment connected to Git, whose IDs the items hold, if any."""
    return next((e for e in read_all() if e.git_connected), None)


def across_tenants(
    environments: Sequence[Environment] | None = None,
) -> list[Environment]:
    """
    The environments in another tenant than the one connected to Git.

    Their service principal cannot read the workspace connected to Git, so
    their runs translate its IDs from the record of ``pyfabricops
    snapshot``. Only environments whose tenant the file gives, as the one
    connected to Git does, are known to be in another tenant.
    """
    if environments is None:
        environments = read_all()
    connected = next((e for e in environments if e.git_connected), None)
    if connected is None or connected.tenant is None:
        return []
    return [
        e
        for e in environments
        if not e.git_connected and e.tenant and e.tenant != connected.tenant
    ]


def record_from(environments: Sequence[Environment]) -> str:
    """
    The environment whose IDs a run records for those of another tenant:
    the one connected to Git, when an environment is in another tenant;
    otherwise none ("").
    """
    if not across_tenants(environments):
        return ""
    return next(e.name for e in environments if e.git_connected)


def waves(environments: Sequence[Environment]) -> list[int]:
    """The waves of the environments a branch deploys to, in order."""
    return sorted({e.wave for e in environments if e.branches})


def after(
    environment: Environment, environments: Sequence[Environment]
) -> list[str]:
    """
    The environments a branch deploys to that come before this one: those
    of a lower wave. A run waits only for those it deploys; the others,
    such as those of another branch, are skipped and hold nothing up.
    """
    return sorted(
        e.name
        for e in environments
        if e.branches and e.wave < environment.wave
    )


def for_branch(branch: str) -> list[Environment]:
    """
    The environments a branch deploys to, in the order of their names.

    A ref such as refs/heads/main, as Azure DevOps gives it, is read as its
    branch.
    """
    branch = branch.removeprefix("refs/heads/")
    return [e for e in read_all() if e.deploys(branch)]


def azure_pipelines_mismatch(
    environments: Sequence[Environment],
    pipeline: Path | None = None,
) -> str | None:
    """
    What the deploy pipeline of Azure DevOps lacks or has too many, if any.

    Azure DevOps needs the environments when it compiles the pipeline, so
    the pipeline lists them in its environments parameter: an environment
    with a branch that the list lacks would never be deployed. A repository
    without that pipeline (on GitHub) has nothing to match.
    """
    base = root()
    if pipeline is None:
        pipeline = base / AZURE_DEPLOY
    if not pipeline.is_file():
        return None
    parameters = yaml.safe_load(pipeline.read_text(encoding="utf-8-sig"))
    raw = next(
        (
            p.get("default") or []
            for p in (parameters or {}).get("parameters") or []
            if p.get("name") == "environments"
        ),
        [],
    )
    recorded = next(
        (
            str(p.get("default") or "")
            for p in (parameters or {}).get("parameters") or []
            if p.get("name") == "recordFrom"
        ),
        "",
    )
    # Each entry is a name, or { name, after } since waves.
    listed: dict[str, list[str]] = {}
    for entry in raw:
        if isinstance(entry, dict):
            listed[str(entry.get("name"))] = sorted(
                map(str, entry.get("after") or [])
            )
        else:
            listed[str(entry)] = []
    wanted = {
        e.name: after(e, environments) for e in environments if e.branches
    }
    source = record_from(environments)
    if listed == wanted and recorded == source:
        return None
    where = (
        pipeline.relative_to(base).as_posix()
        if pipeline.is_relative_to(base)
        else pipeline
    )
    if listed == wanted:
        return (
            f"The recordFrom parameter of {where} names "
            f"{recorded or 'nothing'}; {CONFIG_NAME} needs "
            f"{source or 'nothing'} (the environment connected to Git, when "
            "another is in another tenant). Run pyfabricops cicd-init to "
            "write it again."
        )
    if sorted(listed) != sorted(wanted):
        return (
            f"The environments parameter of {where} lists "
            f"{', '.join(sorted(listed)) or 'nothing'}; it must list the "
            f"environments of {CONFIG_NAME} that have a branch: "
            f"{', '.join(sorted(wanted)) or 'none'}. Run pyfabricops "
            "cicd-init to write it again."
        )
    return (
        f"The environments parameter of {where} does not order the "
        f"environments by the waves of {CONFIG_NAME}: run pyfabricops "
        "cicd-init to write it again."
    )


def github_pipeline_mismatch(
    environments: Sequence[Environment],
    pipeline: Path | None = None,
) -> str | None:
    """
    What the deploy workflow of GitHub Actions lacks or has too many, if
    any: one job per wave after the first, deploy-wave-<n>. A repository
    without that workflow (on Azure DevOps) has nothing to match.
    """
    base = root()
    if pipeline is None:
        pipeline = base / GITHUB_DEPLOY
    if not pipeline.is_file():
        return None
    workflow = yaml.safe_load(pipeline.read_text(encoding="utf-8-sig"))
    jobs = (workflow or {}).get("jobs") or {}
    found = sorted(
        int(name.removeprefix("deploy-wave-"))
        for name in jobs
        if re.fullmatch(r"deploy-wave-\d+", str(name))
    )
    wanted = [w for w in waves(environments) if w > 1]
    if found == wanted:
        return None
    where = (
        pipeline.relative_to(base).as_posix()
        if pipeline.is_relative_to(base)
        else pipeline
    )
    listed = ", ".join(map(str, wanted)) or "none"
    return (
        f"{where} has no job for each wave after the first of "
        f"{CONFIG_NAME} ({listed}): run pyfabricops cicd-init to write it "
        "again."
    )


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Answer the pipelines: the environments of a branch, or a check."""
    parser = argparse.ArgumentParser(
        prog=prog, description="Tell which environments a branch deploys to."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--branch",
        help="Print the environments this branch deploys to, one a line.",
    )
    group.add_argument(
        "--check", action="store_true", help="Validate environments.yml."
    )
    group.add_argument(
        "--names",
        action="store_true",
        help="Print every environment, one a line.",
    )
    args = parser.parse_args(argv)
    if args.check:
        environments = read_all()
        for environment in environments:
            targets = ", ".join(environment.branches) or "no pipeline"
            apps = ", ".join(environment.apps) or "no app"
            wave = f"; wave {environment.wave}" if environment.wave > 1 else ""
            print(f"{environment.name}: {targets}; {apps}{wave}")
        problems = [
            m
            for m in (
                azure_pipelines_mismatch(environments),
                github_pipeline_mismatch(environments),
            )
            if m
        ]
        # Imported here: it reads the items with the pyfabricops package.
        from .snapshot import record_problems

        problems += record_problems(environments)
        if problems:
            raise SystemExit("\n".join(problems))
        return 0
    if args.names:
        print("\n".join(names()))
        return 0
    print("\n".join(e.name for e in for_branch(args.branch)))
    return 0
