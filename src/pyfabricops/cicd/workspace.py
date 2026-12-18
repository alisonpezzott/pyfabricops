"""
Deploy the items of a Git repository to a workspace, on a Fabric capacity or
not.

The items are in ``fabric-workspace``, and each environment is a workspace:
a push to main deploys to prod, from Azure DevOps (``azure-pipelines``)
or GitHub Actions (``.github/workflows``). Who writes the repository tells
what a run does:

- Power BI Desktop saves a Power BI Project, which holds no ID of a
  workspace. The repository is then the source of every environment, dev
  included, each on a capacity or a Pro workspace, without one, and the
  environments may mix them, such as dev on Pro and prod on a capacity.
  Variable libraries, semantic models and reports go.
- Fabric Git integration writes the items of dev, connected to
  ``fabric-workspace``. They hold the IDs of dev, such as the default
  lakehouse of a notebook, the OneLake path of a Direct Lake model or the
  items of the same workspace in a pipeline: sent as they are, the items of
  prod would read and write dev. So no run deploys to dev, and in a staging
  copy each ID of dev becomes the ID of the same item, by type and name, in
  the workspace to deploy to, as Fabric lists both at every run. Every item
  type of pyfabricops goes. A shortcut to an item of the same workspace gets
  the logical ID of that item in the target, since Fabric looks it up among
  the items of the workspace. The query URI of an eventhouse and the SQL
  endpoint of dev become those of the target too, and a data agent the
  run sends is published, as its users get only what is published.

The item types go one at a time, in the dependency order of pyfabricops and
pipelines last, so that an item refers by ID only to items already in the
target, and a report bound to a model by path is sent bound to its ID there.
Within a type, the items the others refer to are created first, such as a
lakehouse a shortcut points to. A run stops before it sends an item that
would still refer to dev. A type with nothing to send is skipped.

A mirrored database is deployed with the connection to its source that
``connections`` in the file of the environment gives in place of the one
of dev, as is any other item that names that connection by ID, such as a
copy activity. Its replication does not belong to its definition: each run
starts it where it does not run, and waits for it to, before the
lakehouses whose shortcuts point to its tables. A source database feeds
one mirrored database only, so each environment mirrors a source of its
own, and the run says when two environments reach the same one. The first
run fails there until the source lets the identity of the connection in,
which no Fabric API does; run it again after. --reconcile checks that it
runs.

An item of a type pyfabricops does not deploy, such as a type newer than
the pyfabricops of the pipelines, is made in each workspace by hand, with
the same name: the run sends nothing of it,
and the IDs of the one in dev, such as the target of a shortcut, become
those of the one in the target. The run stops before anything is deployed
when the target lacks it.

Some items stop the run before anything is deployed: without dev connected
to Git, any item but a
variable library, a semantic model or a report, and a Direct Lake model,
whose source is a Fabric item by ID; for a Pro workspace, which holds
semantic models and reports only, any other item; and a model saved as
model.bim, whose parameters the script does not read.

Each environment is an entry of ``environments.yml`` (--environment
prod reads ``environments: prod:``), which gives its workspace, the branch
that deploys to it, its tenant, the value set of its variable libraries
and the parameters of each semantic model there (see ``config.py``)::

    environments:
      prod:
        workspace: <workspace>
        branch: main
        tenant: <tenant-id>
        valueSet: <value set>
        parameters:
          Main:
            Server: "<server>.database.windows.net"
            Database: "<db>"

The environment connected to Git gives ``gitConnected: true``, its
workspace, its branch and its tenant only; one environment at most is. No
item is deployed to it through the API: a run of its branch updates its
workspace from Git, as Update in Source control does, so that what reaches
the branch from outside the workspace, such as a merged pull request, gets
there. A workspace on the commit of the branch is left alone, and the
changes not committed yet are named but do not fail the run. An update
touches only the items the new commits changed, so a change of the
workspace to another item stays as it is, uncommitted; an item changed both
in the workspace and in Git is a conflict, which the update would resolve
for Git, discarding the change of the workspace: the run fails and names
them instead. A Fabric App of apps/ that pyfabricops deploy-app made in the
workspace is not counted as a change: it is never meant to be committed.
--plan tells what an update would do, and --reconcile fails when the
workspace is not on the commit of the branch.
The service principal needs Git credentials of its own on the workspace:
pyfabricops git-connect gives it them, once.

So what
tells the environments apart is in Git, reviewed like the items, and the
pipelines only pass the environment: --environment prod. --branch main
deploys to the environment whose branch is main, when only one is.
--workspace overrides the workspace of the file, for a local run.

When the file gives the tenant of the environment, a run whose credentials
are of another tenant stops before it calls Fabric. The environment
connected to Git is read with the credentials of the target, in the same
tenant. In another tenant, which the file tells when it gives the tenant of
both, it cannot be read: the IDs of dev come from fabric-workspace.ids.json,
the record pyfabricops snapshot writes, which the record job of the deploy
pipeline hands over, or the repository holds. The run stops before it calls
Fabric when a committed record misses an item of the repository. With
neither, a local run records dev itself, with .env.<environment of dev>. A repository with
no item deploys nothing and calls nothing.

A Fabric App that Fabric Git integration wrote in the repository, with
its built frontend, is created or updated from that definition, after the
other items, with the IDs of dev put as the target's, those in its
frontend too. Fabric makes the database and the functions of its backend.
The apps of apps/ are pyfabricops deploy-app's: an app of apps/ that the
workspace connected to Git committed too, so that the repository has its
definition as well, is left to deploy-app in each environment that lists
it, as that definition is the build of dev at the time of the commit and
would undo the deployment of deploy-app. Neither the items of a Fabric App
nor those of its backend count as orphans of --reconcile, and
--allow-deletions never deletes them.

A variable library is sent as it is: its value sets hold what differs
between environments, for the items that read it. The value set of the
environment, which every library must have, is made active in each once it
is deployed, and read back: the active value set is no part of the
definition, so no deployment sets it; each run makes it active again
where it is not, and --reconcile checks it. An environment without one
keeps the default values: a library starts on them, and the script leaves
its active value set alone, as the Fabric API documents no way back to
them.

The repository keeps the parameter values dev opens with. In the staging
copy, which leaves out what Git ignores, such as the data cache of Power BI
Desktop, and the diagram layout of each model, which the service does not
keep, the text parameters of each semantic model get the values the file of
the environment gives. A parameter it does not give keeps the value of the
repository, such as the database of dev, and the run says which; a model or
a parameter the repository does not have stops the run, as a misspelled
name would leave that value unnoticed. The repository is never changed.

A semantic model carries no credentials, and an import model arrives empty.
So each import model deployed, or never refreshed, or whose last refresh
failed, is taken over by the service principal, each of its SQL data
sources is bound to the shareable cloud connection of the same server and
database, and it is refreshed, without the options of an enhanced refresh: a
workspace without a capacity refuses them, and the plain refresh serves
both. A workspace without a capacity refreshes a model at most eight times a
day; --no-refresh only binds. A Direct Lake model is left alone: it reads
the tables of its source as they are loaded.

The workspace is its own deployment state: nothing records what a run
sent. Each run compares the staging copy with the definitions the target
returns, and sends only the items it lacks or that differ, whether Git
changed them or someone changed them in the workspace, a model whose
parameters differ included. A run that failed leaves nothing to resume: the
next one sends what still differs. An item whose definition Fabric does not
return cannot be compared, so every item of its type is sent. Two runs to
one environment are kept apart by the pipeline, not by the script.

An item the target holds and the repository does not, an orphan, is only
reported, unless --allow-deletions is given. It then deletes the orphans of
the types the run manages, once every item is deployed, but never a
lakehouse, a warehouse, an eventhouse or a KQL database, which hold data,
nor an item whose name matches a pattern of ``keep`` in the file of the
environment. A workspace deployed this way is written by this script alone.

Instead of deploying, --plan prints what a run would send and delete;
--reconcile reports how the target stands against the repository, its
active value sets included, changes nothing, and exits with 1 when anything
differs.

Usage::

    pyfabricops deploy --environment <env> [--plan | --reconcile]
    pyfabricops deploy --environment <env> --allow-deletions
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyfabricops as pf

from .config import (
    IDS_NAME,
    Environment,
    across_tenants,
    for_branch,
    git_environment,
    read_environment,
    source_folder,
)
from .credentials import (
    check_tenant,
    hide,
    keep_name,
    load_credentials,
    public_log,
)
from .snapshot import load_record, record_problems

ItemKey = tuple[str, str]
# The parameters of each semantic model, by model and parameter name.
Parameters = dict[str, dict[str, str]]
# restore_items or deploy_all_items: what a run does to the items of a type.
Operation = Callable[..., Any]

# What the script deploys, in the dependency order of pyfabricops. A pipeline
# refers to what it runs by ID, so pipelines go last.
ITEM_TYPES = [t for t in pf.DEPLOY_ORDER if t != "DataPipeline"] + [
    "DataPipeline"
]
# What goes without dev connected to Git: as Power BI Desktop saves them, or
# as the values of a variable library, they hold no ID of a workspace.
WITHOUT_GIT = ("VariableLibrary", "SemanticModel", "Report")
# What a workspace holds without a capacity, as a Pro workspace.
ANY_WORKSPACE = ("SemanticModel", "Report")
# What a workspace holds of a Fabric App: its item, and the database and
# functions Fabric makes for its backend.
APP_TYPES = ("AppBackend", "SQLDatabase", "UserDataFunction")
# What holds data, so that no run deletes it, even as an orphan.
HOLDS_DATA = (
    "Lakehouse",
    "Warehouse",
    "Eventhouse",
    "KQLDatabase",
    "MirroredDatabase",
)
# A connection ID, or any other GUID, in the text of a definition.
GUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
# How long a mirrored database may take to start replicating, in seconds.
MIRRORING_TIMEOUT = 900
# What a deployment did to an item that sent its definition.
SENT = ("created", "updated")
# The refresh statuses that need no new refresh: done, or still running.
REFRESHED = ("Completed", "Unknown")
# How long a refresh may take, in seconds.
REFRESH_TIMEOUT = 3600
# What Power BI Desktop saves of a semantic model but the service does not
# keep, so that no reconciliation would ever find it in sync.
UNKEPT = ("diagramLayout.json",)
# An expression of expressions.tmdl starts a line.
EXPRESSION = re.compile(
    r"^expression\s+('(?:[^']|'')+'|[^\s=]+)", re.MULTILINE
)
PARAMETER = re.compile(
    r"meta\s*\[\s*IsParameterQuery\s*=\s*true", re.IGNORECASE
)
# The quoted value of a text parameter, right before its meta record.
TEXT_VALUE = re.compile(
    r'"((?:[^"]|"")*)"(?=\s*meta\s*\[\s*IsParameterQuery\s*=\s*true)',
    re.IGNORECASE,
)
# The count of unmanaged items in the summary of a reconciliation.
UNMANAGED = re.compile(r"\b\d+ unmanaged\b")
# A partition in Direct Lake, in the file of its table.
DIRECT_LAKE = re.compile(
    r"^\s*mode:\s*directLake\b", re.MULTILINE | re.IGNORECASE
)


def label(key: ItemKey) -> str:
    """An item as Desktop and Git integration name its folder."""
    return f"{key[1]}.{key[0]}"


@dataclass(frozen=True)
class SourceItem:
    """An item of the repository, as its .platform describes it."""

    item_type: str
    name: str
    logical_id: str | None
    folder: Path

    @property
    def key(self) -> ItemKey:
        """The identity of the item: its type and display name."""
        return (self.item_type, self.name)


def read_items(staging: Path) -> list[SourceItem]:
    """The items of the staging folder, from their .platform."""
    items: list[SourceItem] = []
    for platform in sorted(staging.rglob(".platform")):
        content = json.loads(platform.read_text(encoding="utf-8-sig"))
        metadata = content["metadata"]
        items.append(
            SourceItem(
                item_type=metadata["type"],
                name=metadata["displayName"],
                logical_id=content.get("config", {}).get("logicalId"),
                folder=platform.parent,
            )
        )
    return items


def models(items: Sequence[SourceItem]) -> list[SourceItem]:
    """The semantic models among the items."""
    return [item for item in items if item.item_type == "SemanticModel"]


def libraries(items: Sequence[SourceItem]) -> list[SourceItem]:
    """The variable libraries among the items."""
    return [item for item in items if item.item_type == "VariableLibrary"]


def value_sets(library: SourceItem) -> set[str]:
    """The value sets of a variable library, by name, but the default."""
    return {
        str(json.loads(file.read_text(encoding="utf-8-sig")).get("name"))
        for file in sorted((library.folder / "valueSets").glob("*.json"))
    }


def direct_lake(model: SourceItem) -> bool:
    """Whether a semantic model has a table in Direct Lake."""
    return any(
        DIRECT_LAKE.search(table.read_text(encoding="utf-8-sig"))
        for table in sorted(model.folder.glob("definition/tables/*.tmdl"))
    )


def by_hand(items: Sequence[SourceItem]) -> list[SourceItem]:
    """The items of a type the script does not deploy, made by hand."""
    return [
        item
        for item in items
        if item.item_type not in ITEM_TYPES and item.item_type not in APP_TYPES
    ]


def fabric_apps(
    items: Sequence[SourceItem], left: Collection[str] = ()
) -> list[SourceItem]:
    """
    The Fabric Apps among the items, as Fabric Git integration writes them
    for a workspace connected to Git, with their built frontend, but those
    whose names are ``left``, to pyfabricops deploy-app.
    """
    return [
        item
        for item in items
        if item.item_type == "AppBackend" and item.name not in left
    ]


def deploy_app_items(environment: Environment) -> set[str]:
    """
    The names of the Fabric Apps pyfabricops deploy-app makes in the
    workspace of the environment, from the apps of apps/ it lists.
    """
    return {
        app.item
        for app in environment.apps.values()
        if app.workspace == environment.workspace and app.present
    }


def app_definition(app: SourceItem, ids: Any) -> dict[str, Any]:
    """
    The definition of a Fabric App, from its folder in the staging copy.

    The frontend is built once, in dev. It reads its backend at run time,
    from the rayfin.config.json of the app it is served by, but an ID the
    code of the app holds, as that of a semantic model, is the one of dev:
    with ids, the pf.WorkspaceIdMap from dev to the target, the files of
    static-app.zip are translated too.
    """
    parts = []
    for file in sorted(p for p in app.folder.rglob("*") if p.is_file()):
        data = file.read_bytes()
        if ids is not None and file.suffix == ".zip":
            data = translated_zip(file, ids)
        parts.append(
            {
                "path": file.relative_to(app.folder).as_posix(),
                "payload": base64.b64encode(data).decode(),
                "payloadType": "InlineBase64",
            }
        )
    return {"parts": parts}


def translated_zip(file: Path, ids: Any) -> bytes:
    """A zip file, with the IDs of dev in its files put as the target's."""
    with tempfile.TemporaryDirectory(prefix="app-") as folder:
        with zipfile.ZipFile(file) as archive:
            archive.extractall(folder)
        ids.translate(folder)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(Path(folder).rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(folder).as_posix())
        return out.getvalue()


def deploy_fabric_apps(
    workspace_id: str,
    items: Sequence[SourceItem],
    ids: Any,
    left: Collection[str] = (),
) -> bool:
    """
    Create or update each Fabric App of the repository from its definition;
    True when all went well. Fabric makes the database and the functions of
    its backend with it. It goes after the other items, as it refers to
    them, such as the semantic model of a connector.
    """
    apps = fabric_apps(items, left)
    if not apps:
        return True
    if ids is not None:
        ids.reload_target()
        for app in apps:
            ids.translate(app.folder)
    target = list_workspace(workspace_id)
    ok = True
    for app in apps:
        print(f"-- {label(app.key)}...")
        definition = app_definition(app, ids)
        existing = target.get(app.key)
        if existing is None:
            result = pf.api_request(
                f"/workspaces/{workspace_id}/items",
                method="post",
                payload={
                    "displayName": app.name,
                    "type": "AppBackend",
                    "definition": definition,
                },
                support_lro=True,
                return_result=True,
            )
            done = "created"
        else:
            result = pf.api_request(
                f"/workspaces/{workspace_id}/items/{existing['id']}"
                "/updateDefinition",
                method="post",
                payload={"definition": definition},
                params={"updateMetadata": True},
                support_lro=True,
                return_result=True,
            )
            done = "updated"
        if result.success:
            print(f"{label(app.key)}: {done}.")
        else:
            print(hide(f"{label(app.key)}: {result.error}"))
            ok = False
    return ok


def unsupported(
    items: Sequence[SourceItem],
    *,
    translated: bool,
    target: Mapping[ItemKey, Any],
    environment: str,
) -> list[str]:
    """
    What among the staged items the script cannot deploy as it should.

    An item of a type it does not deploy that the target lacks, as the
    items referring to it would point nowhere, and a model saved as
    model.bim, whose parameters would keep the values of dev. Unless the
    IDs of dev are translated, also any item but a variable library, a
    semantic model or a report, and a Direct Lake model, which would still
    refer to dev. target is the listing of the target workspace.
    """
    problems = [
        f"{label(item.key)}: pyfabricops deploy deploys no {item.item_type}; make it "
        f"in {environment} by hand, with the same name."
        for item in by_hand(items)
        if item.key not in target
    ]
    for item in items:
        if item.item_type not in ITEM_TYPES:
            continue
        if not translated and item.item_type not in WITHOUT_GIT:
            problems.append(
                f"{label(item.key)}: pyfabricops deploy deploys a {item.item_type} "
                "only with an environment connected to Git, whose IDs it "
                "translates."
            )
    for model in models(items):
        if (model.folder / "model.bim").is_file():
            problems.append(
                f"{label(model.key)}: saved as model.bim; pyfabricops deploy reads "
                "the parameters of TMDL only."
            )
        if not translated and direct_lake(model):
            problems.append(
                f"{label(model.key)}: Direct Lake, whose source is a Fabric "
                "item by ID, which pyfabricops deploy translates only with an "
                "environment connected to Git."
            )
    return problems


def require_workspace(name: str, environment: str) -> str:
    """
    The ID of a workspace; exits when the principal cannot see it.

    The log of the run writes the environment, such as prod, in place of
    the ID: the name of the workspace is the data of a client.
    """
    workspace_id = pf.resolve_workspace(name)
    if workspace_id is None:
        raise SystemExit(
            f"Workspace {name} not found, or the service principal has no "
            "access to it."
        )
    keep_name(str(workspace_id), environment)
    return str(workspace_id)


def without_capacity(
    workspace_id: str, items: Sequence[SourceItem]
) -> list[str]:
    """
    The items a workspace cannot hold, when it has no capacity.

    A Pro workspace holds semantic models and reports only. The workspace
    is read only when an item needs a capacity.
    """
    needing = [
        item
        for item in items
        if item.item_type in ITEM_TYPES and item.item_type not in ANY_WORKSPACE
    ]
    if not needing:
        return []
    workspace = pf.get_workspace(workspace_id, df=False)
    if not isinstance(workspace, dict):
        raise SystemExit(hide(f"Could not read workspace {workspace_id}."))
    if workspace.get("capacityId"):
        return []
    return [
        f"{label(item.key)}: a workspace without a capacity holds no "
        f"{item.item_type}."
        for item in needing
    ]


def list_workspace(workspace_id: str) -> dict[ItemKey, dict[str, Any]]:
    """The items of a workspace, by type and display name."""
    items = pf.list_items(workspace_id, df=False)
    if items is None:
        raise SystemExit(
            hide(f"Could not list the items of workspace {workspace_id}.")
        )
    return {(item["type"], item["displayName"]): item for item in items}


def power_bi(endpoint: str, **kwargs: Any) -> Any:
    """A call to the Power BI REST API, as an ApiResult."""
    return pf.api_request(
        endpoint, audience="powerbi", return_result=True, **kwargs
    )


class Expressions:
    """
    The text parameters of a semantic model, in its expressions.tmdl.

    A parameter is an expression whose value has the meta record
    ``IsParameterQuery = true``, inline or inside a ``let``, as Power BI
    Desktop writes either. A parameter whose value is not text, such as a
    date or a number, cannot be told by a text value: it keeps the value
    of the repository, and the file of an environment that gives it one
    stops the run.

    Args:
        model (SourceItem): The staged semantic model.
    """

    def __init__(self, model: SourceItem) -> None:
        self.model = model
        self.path = model.folder / "definition" / "expressions.tmdl"
        # Read and written as bytes, so that the line endings stay.
        self.text = (
            self.path.read_bytes().decode("utf-8-sig")
            if self.path.exists()
            else ""
        )

    def blocks(self) -> list[tuple[str, int, int]]:
        """Each expression: its name, start and end in the text."""
        starts = list(EXPRESSION.finditer(self.text))
        if not starts:
            return []
        ends = [match.start() for match in starts[1:]] + [len(self.text)]
        return [
            (match.group(1).strip("'").replace("''", "'"), match.start(), end)
            for match, end in zip(starts, ends, strict=True)
        ]

    def values(self) -> dict[str, str]:
        """The value of each text parameter, by name."""
        found: dict[str, str] = {}
        for name, start, end in self.blocks():
            block = self.text[start:end]
            if not PARAMETER.search(block):
                continue
            value = TEXT_VALUE.search(block)
            if value is not None:
                found[name] = value.group(1).replace('""', '"')
        return found

    def not_text(self) -> set[str]:
        """The parameters whose value is not text, such as a date."""
        return {
            name
            for name, start, end in self.blocks()
            if PARAMETER.search(self.text[start:end])
            and TEXT_VALUE.search(self.text[start:end]) is None
        }

    def set(self, values: Mapping[str, str]) -> None:
        """Give the parameters these values, and write the file."""
        parts: list[str] = []
        last = 0
        for name, start, end in self.blocks():
            value = TEXT_VALUE.search(self.text, start, end)
            if name not in values or value is None:
                continue
            parts += [
                self.text[last : value.start(1)],
                values[name].replace('"', '""'),
            ]
            last = value.end(1)
        self.text = "".join(parts) + self.text[last:]
        self.path.write_bytes(self.text.encode("utf-8"))


def read_parameters(
    environment: Environment, items: Sequence[SourceItem]
) -> Parameters:
    """
    The parameters the file of the environment gives each semantic model.

    A parameter it does not give keeps the value of the repository, the one
    dev opens with. A model or a parameter the repository does not have
    stops the run, as a misspelled name would leave that value unnoticed,
    and so does a value for a parameter that is not text, such as a date,
    which the file cannot set.
    """
    where = environment.where
    given = environment.parameters
    names = {model.name for model in models(items)}
    problems = [
        f"{where}: no semantic model {name} in the repository."
        for name in sorted(set(given) - names)
    ]
    parameters: Parameters = {}
    for model in models(items):
        expressions = Expressions(model)
        defined = set(expressions.values())
        not_text = expressions.not_text()
        values = {str(k): str(v) for k, v in given.get(model.name, {}).items()}
        problems += [
            f"{where}: {label(model.key)} has no parameter {name}."
            for name in sorted(set(values) - defined - not_text)
        ]
        problems += [
            f"{where}: {label(model.key)} parameter {name} is not text, "
            "which the file cannot set."
            for name in sorted(set(values) & not_text)
        ]
        parameters[model.name] = values
    if problems:
        raise SystemExit("\n".join(problems))
    return parameters


def read_value_set(
    environment: Environment, items: Sequence[SourceItem]
) -> str | None:
    """
    The value set to make active in each variable library, or None.

    It must be one of every library of the repository, which is checked
    before anything is deployed. An environment without one keeps the
    default values; a repository without a library takes none.
    """
    where = environment.where
    value_set = environment.value_set
    if value_set is None:
        return None
    found = libraries(items)
    if not found:
        raise SystemExit(
            f"{where}: valueSet {value_set}, but the repository has no "
            "variable library."
        )
    problems = [
        f"{where}: {label(library.key)} has no value set {value_set}."
        for library in found
        if value_set not in value_sets(library)
    ]
    if problems:
        raise SystemExit("\n".join(problems))
    return value_set


def apply_parameters(
    items: Sequence[SourceItem], parameters: Parameters
) -> Parameters:
    """
    Put the values the file gives in the staged models.

    Returns:
        Parameters: The value each parameter of each model is deployed with:
            the one of the file, or else the one of the repository.
    """
    deployed: Parameters = {}
    for model in models(items):
        given = parameters[model.name]
        expressions = Expressions(model)
        expressions.set(given)
        values = expressions.values()
        if any(values[name] != value for name, value in given.items()):
            raise SystemExit(
                f"{label(model.key)}: its parameters did not take the values "
                "given."
            )
        kept = sorted((set(values) | expressions.not_text()) - set(given))
        if kept:
            print(
                f"{label(model.key)} keeps the values of the repository for "
                f"{', '.join(kept)}."
            )
        deployed[model.name] = values
    return deployed


def to_send(reconciliation: Any) -> set[str]:
    """
    The item types a run sends: those with an item the target lacks, one
    that differs, or one whose definition could not be compared.
    """
    types = {action.item_type for action in reconciliation.plan.actions}
    return types | {item_type for item_type, _ in reconciliation.unchecked}


def orphans(
    reconciliation: Any, managed: Sequence[str], environment: Environment
) -> tuple[list[ItemKey], list[ItemKey]]:
    """
    The items the target holds and the repository does not, of the types
    the run manages: those --allow-deletions deletes, and those it keeps,
    as they hold data or the environment keeps their name. The items to
    delete go in the reverse of the deployment order, so that an item goes
    before what it refers to, as a report before its model.
    """
    found = [
        (item.item_type, item.display_name)
        for item in reconciliation.unmanaged
        if item.item_type in managed
    ]
    kept = [
        key
        for key in found
        if key[0] in HOLDS_DATA or environment.keeps(key[1])
    ]
    order = {item_type: n for n, item_type in enumerate(ITEM_TYPES)}
    deleted = sorted(
        (key for key in found if key not in kept),
        key=lambda key: (-order[key[0]], key[1]),
    )
    return deleted, kept


def app_items(
    reconciliation: Any,
    environment: Environment,
    items: Sequence[SourceItem],
) -> set[ItemKey]:
    """
    The items of the workspace that belong to Fabric Apps: the item of each
    app of the environment whose workspace is this one, and of each app of
    the repository, and, with one, the databases and functions rayfin up
    makes for them.
    """
    names = {
        app.item
        for app in environment.apps.values()
        if app.workspace == environment.workspace
    } | {item.name for item in fabric_apps(items)}
    if not names:
        return set()
    return {
        (u.item_type, u.display_name)
        for u in reconciliation.unmanaged
        if (u.item_type == "AppBackend" and u.display_name in names)
        or u.item_type in APP_TYPES[1:]
    }


def delete_orphans(workspace_id: str, orphaned: Sequence[ItemKey]) -> bool:
    """
    Delete items from the workspace; True when all were deleted.

    Each is deleted by its ID, as a report and its model may share a name.
    """
    target = list_workspace(workspace_id)
    ok = True
    for key in orphaned:
        existing = target.get(key)
        if existing is None:
            continue
        result = pf.api_request(
            f"/workspaces/{workspace_id}/items/{existing['id']}",
            method="delete",
            return_result=True,
        )
        if result.success:
            print(f"{label(key)}: deleted.")
        else:
            print(hide(f"{label(key)}: could not delete it: {result.error}"))
            ok = False
    return ok


def drop_local_files(
    source: Path, staging: Path, items: Sequence[SourceItem]
) -> None:
    """
    Remove from the staging folder what is no part of the definitions.

    That is what Git ignores, such as the data cache and the local settings
    Power BI Desktop leaves in .pbi, which a run from a working copy would
    send otherwise, and what the service does not keep of a model.
    """
    ignored = subprocess.run(
        ["git", "ls-files", "--others", "--ignored", "--exclude-standard"]
        + ["-z", "--", "."],
        cwd=source,
        capture_output=True,
        text=True,
        check=True,
    )
    for path in filter(None, ignored.stdout.split("\0")):
        (staging / path).unlink(missing_ok=True)
    for model in models(items):
        for name in UNKEPT:
            (model.folder / name).unlink(missing_ok=True)


def subset(staging: Path, items: Sequence[SourceItem], folder: Path) -> Path:
    """
    A copy of some staged items, in their folders, for a run of their own.

    An item nested in another, as a KQL database in the .children folder of
    its eventhouse, takes the .platform of that item along, which names the
    item it belongs to.
    """
    root = folder / staging.name
    for item in items:
        shutil.copytree(item.folder, root / item.folder.relative_to(staging))
        parent = item.folder.parent
        if parent.name == ".children":
            platform = parent.parent / ".platform"
            copy = root / platform.relative_to(staging)
            if platform.is_file() and not copy.exists():
                shutil.copyfile(platform, copy)
    return root


def publish_data_agents(workspace_id: str, results: Sequence[Any]) -> bool:
    """
    Publish each data agent the run sent; True when all were published.

    A data agent keeps a draft and a published configuration, and its
    users get only the published one, which deploying its definition does
    not set for sure.
    """
    ok = True
    for result in results:
        if result.item_type != "DataAgent" or result.action not in SENT:
            continue
        try:
            pf.publish_data_agent(
                workspace_id,
                result.item_id or result.display_name,
                "Deployed by pyfabricops",
            )
        except (pf.RequestError, pf.ResourceNotFoundError) as error:
            print(hide(f"{result.display_name}.DataAgent: {error}"))
            ok = False
    return ok


def report(result: Any, title: str) -> bool:
    """Print what a run did; True when every item succeeded."""
    if result.results:
        print(f"== {title}")
        print(result.describe())
    return bool(result.ok)


def run_type(
    item_type: str,
    operation: Operation,
    workspace_id: str,
    staging: Path,
    arguments: Mapping[str, Any],
    ids: Any,
    sources: Sequence[SourceItem],
) -> list[Any] | None:
    """
    Send the items of a type: what was done to each, or None when an item
    failed.

    With the IDs of dev to translate, the items the others refer to by ID
    are created first, in runs of their own, before the run of the whole
    type. ids is the pf.WorkspaceIdMap from dev to the target, and sources
    the items of the repository.
    """
    run = {**arguments, "item_types": [item_type]}
    if ids is None:
        result = operation(workspace_id, str(staging), **run)
        return list(result.results) if report(result, item_type) else None
    items = [item for item in sources if item.item_type == item_type]
    repository = {item.key for item in sources}
    created: set[ItemKey] = set()
    done: list[Any] = []
    while True:
        ids.reload_target()
        ids.translate(staging)
        waiting: dict[SourceItem, set[ItemKey]] = {}
        problems: list[str] = []
        for item in items:
            references = ids.references(item.key, item.folder)
            found = set(references.missing)
            if references.source_workspace:
                problems.append(
                    f"{label(item.key)} refers to the source workspace."
                )
            problems.extend(
                f"{label(item.key)} refers by ID to {label(key)}, which the "
                "target lacks and this run cannot create before it."
                for key in sorted(found)
                if key[0] != item_type or key not in repository
            )
            if found:
                waiting[item] = found
        if problems:
            print("\n".join(problems))
            return None
        if not waiting:
            result = operation(workspace_id, str(staging), **run)
            if not report(result, item_type):
                return None
            return done + list(result.results)
        # Each wave creates at least one item, so the waves come to an end.
        first = [
            item
            for item in items
            if item not in waiting
            and item.key not in ids.target_items
            and item.key not in created
        ]
        if not first:
            print(
                "\n".join(
                    f"{label(item.key)} waits for "
                    + ", ".join(map(label, sorted(keys)))
                    for item, keys in waiting.items()
                )
            )
            return None
        created |= {item.key for item in first}
        folder = staging.parent / f"{item_type}-{len(created)}"
        root = subset(staging, first, folder)
        names = ", ".join(label(item.key) for item in first)
        wave = {"start_path": str(root), "item_types": [item_type]}
        result = operation(workspace_id, str(root), **wave)
        if not report(result, f"{item_type}, first {names}"):
            return None
        done += result.results


def all_connections() -> list[dict[str, Any]]:
    """The connections the service principal may use."""
    connections = pf.list_connections(df=False)
    if connections is None:
        raise SystemExit("Could not list the connections.")
    return list(connections)


def mirrors(items: Sequence[SourceItem]) -> list[SourceItem]:
    """The mirrored databases among the items."""
    return [item for item in items if item.item_type == "MirroredDatabase"]


def mirror_source(mirror: SourceItem) -> dict[str, Any]:
    """The typeProperties of the source of a mirrored database."""
    content = json.loads(
        (mirror.folder / "mirroring.json").read_text(encoding="utf-8-sig")
    )
    source = content.get("properties", {}).get("source", {})
    return dict(source.get("typeProperties") or {})


def map_connections(
    staging: Path, items: Sequence[SourceItem], environment: Environment
) -> None:
    """
    Put the connections of the environment in place of those of dev.

    Each ID of a connection of dev that ``connections`` names, by name or
    ID, becomes the ID of the connection of the environment, in every file
    of the staging copy. A mirrored database also gets the database of its
    new connection, when the connection names one. A mirrored database
    still on a connection of dev is told: it would replicate the source of
    dev. A name the service principal cannot see stops the run.
    """
    if not environment.connections and not mirrors(items):
        return
    known = all_connections()
    by_name = {str(c.get("displayName")): c for c in known}
    by_id = {str(c["id"]).lower(): c for c in known}

    def find(reference: str) -> dict[str, Any] | None:
        if GUID.fullmatch(reference):
            return by_id.get(reference.lower(), {"id": reference})
        return by_name.get(reference)

    mapping: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for old, new in environment.connections.items():
        source, replacement = find(old), find(new)
        for reference, found in ((old, source), (new, replacement)):
            if found is None:
                problems.append(
                    f"{environment.where}: no connection {reference} "
                    "that the service principal may use."
                )
        if source is not None and replacement is not None:
            mapping[str(source["id"]).lower()] = replacement
    if problems:
        raise SystemExit("\n".join(problems))

    for path in sorted(p for p in staging.rglob("*") if p.is_file()):
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            continue
        changed = GUID.sub(
            lambda m: (
                str(mapping[m.group(0).lower()]["id"])
                if m.group(0).lower() in mapping
                else m.group(0)
            ),
            text,
        )
        if changed != text:
            path.write_text(changed, encoding="utf-8")
    for old, new in environment.connections.items():
        print(f"Connection {old} becomes {new}.")

    targets = {str(c["id"]).lower(): c for c in mapping.values()}
    # The connection of dev each connection of the environment replaces.
    replaced = {str(new["id"]).lower(): old for old, new in mapping.items()}
    shared = (
        "a database feeds one mirrored database only, so give "
        f"{environment.name} a database and a connection of its own"
    )
    for mirror in mirrors(items):
        connection = str(mirror_source(mirror).get("connection", "")).lower()
        if connection in targets:
            path_ = connection_path(targets[connection])
            database = path_.split(";")[1] if ";" in path_ else ""
            before = connection_path(by_id.get(replaced[connection], {}))
            if path_ and path_.lower() == before.lower():
                print(
                    f"{label(mirror.key)}: the connection of "
                    f"{environment.name} reaches {path_}, as the one of dev "
                    f"does; {shared}."
                )
            if not database:
                print(
                    f"{label(mirror.key)}: the service principal cannot read "
                    "the database of its new connection, so it keeps "
                    f"database {mirror_source(mirror).get('database')}: make "
                    "it a user of the connection, or give the connection by "
                    "name."
                )
            else:
                file = mirror.folder / "mirroring.json"
                content = json.loads(file.read_text(encoding="utf-8-sig"))
                content["properties"]["source"]["typeProperties"][
                    "database"
                ] = database
                file.write_text(
                    json.dumps(content, indent=2), encoding="utf-8"
                )
                print(f"{label(mirror.key)} replicates database {database}.")
        else:
            name = by_id.get(connection, {}).get("displayName", connection)
            print(
                f"{label(mirror.key)} keeps connection {name}, the one of "
                f"its source in dev, and would replicate it too; {shared}, in "
                f"connections of {environment.where}."
            )


def connection_path(connection: Mapping[str, Any]) -> str:
    """The ``server;database`` path of a connection, or empty."""
    details = connection.get("connectionDetails") or {}
    return str(details.get("path") or "")


def mirroring_in_place(
    workspace_id: str, items: Sequence[SourceItem], *, start: bool
) -> bool:
    """
    Whether each mirrored database replicates.

    With ``start``, the replication is started where it does not run, and
    waited for. It fails while the source refuses the replication, such as
    when the identity of its connection has no access there, which is
    granted at the source.
    """
    ok = True
    for mirror in mirrors(items):
        try:
            if start:
                print(
                    f"{label(mirror.key)}: checking that its mirroring "
                    "runs, and starting it if not, waiting up to "
                    f"{MIRRORING_TIMEOUT // 60} minutes..."
                )
                status = pf.start_mirroring_and_wait(
                    workspace_id, mirror.name, timeout=MIRRORING_TIMEOUT
                )
            else:
                status = pf.get_mirroring_status(workspace_id, mirror.name)
        except (
            pf.RequestError,
            pf.ResourceNotFoundError,
            TimeoutError,
        ) as error:
            print(
                f"{label(mirror.key)}: {error} Fix what the error on the "
                "mirrored database in Fabric tells, at its connection or its "
                "source, then run again."
            )
            ok = False
            continue
        print(f"{label(mirror.key)}: mirroring {status}.")
        ok = ok and status == pf.MIRRORING_RUNNING
    return ok


@dataclass(frozen=True)
class GitChange:
    """An item a Git status says changed, in the workspace, in Git or both."""

    name: str
    item_type: str
    # Added, Modified or Deleted, when the side changed it.
    local: str | None
    remote: str | None

    def describe(self, side: str | None) -> str:
        """The item, as a line names it, with the change of one side."""
        return f"{self.name}.{self.item_type} ({side})"


def git_change_items(status: Mapping[str, Any]) -> list[GitChange]:
    """The items a Git status says changed, with the change of each side."""
    changes: list[GitChange] = []
    for change in status.get("changes") or []:
        metadata = change.get("itemMetadata") or {}
        identifier = metadata.get("itemIdentifier") or {}
        changes.append(
            GitChange(
                name=str(
                    metadata.get("displayName") or identifier.get("logicalId")
                ),
                item_type=str(metadata.get("itemType")),
                local=change.get("workspaceChange") or None,
                remote=change.get("remoteChange") or None,
            )
        )
    return changes


def git_changes(status: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """
    The items a Git status says changed: those changed in the workspace
    and not committed yet, and those changed in Git and not in the
    workspace yet.
    """
    changes = git_change_items(status)
    local = [c.describe(c.local) for c in changes if c.local]
    remote = [c.describe(c.remote) for c in changes if c.remote]
    return local, remote


def update_from_git(
    workspace_id: str,
    environment: str,
    *,
    apply: bool,
    strict: bool,
    deployed_apps: Collection[str] = (),
) -> int:
    """
    Bring the workspace connected to Git to the commit of its branch.

    Nothing is sent when it is on that commit already, as when the commit
    came from the workspace itself. An update touches only the items the
    new commits changed, so a change of the workspace to another item is
    named and left as it is, uncommitted. An item changed both in the
    workspace and in Git is a conflict, which the update would resolve for
    Git, discarding the change of the workspace: then nothing is updated.
    Without ``apply``, it only tells what an update would do.

    Args:
        deployed_apps: the names of the Fabric Apps that pyfabricops
            deploy-app makes in this workspace, from apps/: such an app,
            added to the workspace and not committed, is no change to
            name, as it is never meant to be committed.

    Returns:
        int: 0 when the workspace is, or was brought, on the commit of its
            branch, and without ``strict`` whatever it found; 1 otherwise.
    """
    result = pf.api_request(
        f"/workspaces/{workspace_id}/git/status",
        support_lro=True,
        return_result=True,
    )
    if not result.success:
        print(
            f"{environment}: could not read its Git status: {result.error}. "
            "Connect the workspace to Git, or give the service principal Git "
            "credentials of its own on it: run pyfabricops git-connect once, "
            "with its credentials (see Before the first deploy in the CI/CD "
            "docs)."
        )
        return 1
    status = result.data or {}
    remote = status.get("remoteCommitHash")
    head = status.get("workspaceHead")
    changes = git_change_items(status)
    print(
        f"{environment} is connected to Git: its workspace is on commit "
        f"{str(head or 'none')[:12]}, its branch on {str(remote)[:12]}."
    )
    deployed = [
        c
        for c in changes
        if c.item_type == "AppBackend"
        and c.name in deployed_apps
        and c.local == "Added"
        and not c.remote
    ]
    for change in deployed:
        print(
            f"{change.name}.AppBackend: a Fabric App of apps/ that "
            "pyfabricops deploy-app made, not committed: not counted."
        )
    local = [
        c for c in changes if c.local and not c.remote and c not in deployed
    ]
    conflicts = [c for c in changes if c.local and c.remote]
    incoming = [c for c in changes if c.remote and not c.local]
    if local:
        print(
            f"{environment} has changes not committed to Git, which an "
            "update leaves as they are; commit them in Source control:"
        )
        print("\n".join(f"  {c.describe(c.local)}" for c in local))
        # --reconcile: the workspace differs from its branch.
        if strict and not apply:
            return 1
    if conflicts:
        print(
            f"{environment} has items changed both in the workspace and in "
            "Git, whose changes in the workspace an update would discard; "
            "commit or undo them in Source control:"
        )
        print(
            "\n".join(
                f"  {c.describe(c.local)}, in Git {c.remote}"
                for c in conflicts
            )
        )
        return 1 if strict else 0
    if remote and remote == head:
        print(f"{environment} is up to date with its branch.")
        return 0
    if incoming:
        print(f"An update from Git brings {len(incoming)} item(s):")
        print("\n".join(f"  {c.describe(c.remote)}" for c in incoming))
    else:
        # The new commits changed files outside the folder of the workspace
        # only, such as apps/ or the pipelines: no item differs.
        print(
            "An update from Git brings no item: the new commits change none "
            "of the workspace's."
        )
    if not apply:
        return 1 if strict and incoming else 0
    updated = pf.api_request(
        f"/workspaces/{workspace_id}/git/updateFromGit",
        method="post",
        payload={
            "remoteCommitHash": remote,
            "workspaceHead": head,
            # No item changed on both sides, so the policy discards nothing:
            # an update touches only the items the new commits changed.
            "conflictResolution": {
                "conflictResolutionType": "Workspace",
                "conflictResolutionPolicy": "PreferRemote",
            },
            "options": {"allowOverrideItems": True},
        },
        support_lro=True,
        return_result=True,
    )
    if not updated.success:
        print(
            hide(f"{environment}: the update from Git failed: {updated.error}")
        )
        if "Build permission" in str(updated.error):
            print(
                "Fabric does not update a Fabric App whose connectors read "
                "semantic models from Git as a service principal, even one "
                "with Build on them. When the app came from "
                "pyfabricops export-apps, the workspace has it already: "
                f"select Update all in Source control of {environment}, "
                "as a user with Build on those models, such as the owner "
                "of the app, and run this again."
            )
        return 1
    print(f"{environment} is updated to commit {str(remote)[:12]}.")
    return 0


def cloud_connections() -> dict[str, dict[str, Any]]:
    """
    The shareable cloud SQL connections the service principal may use, by
    their ``server;database`` path in lowercase.
    """
    found: dict[str, dict[str, Any]] = {}
    for connection in all_connections():
        details = connection.get("connectionDetails") or {}
        if (
            connection.get("connectivityType") == "ShareableCloud"
            and details.get("type") == "SQL"
        ):
            found[str(details.get("path", "")).lower()] = connection
    return found


def latest_refresh(endpoint: str) -> dict[str, Any] | None:
    """The last refresh of a semantic model, or None."""
    result = power_bi(f"{endpoint}/refreshes", params={"$top": 1})
    history = (result.data or {}).get("value", []) if result.success else []
    return dict(history[0]) if history else None


def refresh(workspace_id: str, model_id: str, name: str) -> bool:
    """Refresh a semantic model and wait for it; True when it completed."""
    # A workspace without a capacity takes no option of an enhanced refresh,
    # and the plain refresh serves any workspace.
    try:
        ended: dict[str, Any] = pf.refresh_semantic_model_and_wait(
            workspace_id, model_id, timeout=REFRESH_TIMEOUT
        )
    except (pf.RequestError, TimeoutError) as error:
        print(hide(f"{name}: {error}"))
        return False
    status = ended.get("status")
    print(f"{name}: refresh {status}.")
    if status != "Completed":
        print(ended.get("serviceExceptionJson", ""))
    return status == "Completed"


def prepare_model(
    workspace_id: str,
    model_id: str,
    name: str,
    connections: Mapping[str, dict[str, Any]],
    *,
    refreshed: bool,
) -> bool:
    """
    Take a semantic model over, bind its data sources and refresh it.

    The service principal takes the model over, so that it can bind and
    refresh it, as a model published from Power BI Desktop is another's.
    Each SQL data source is bound to the shareable cloud connection of the
    same server and database; any other kind stops the model.
    """
    endpoint = f"/groups/{workspace_id}/datasets/{model_id}"
    taken = power_bi(f"{endpoint}/Default.TakeOver", method="post")
    if not taken.success:
        print(hide(f"{name}: could not take it over: {taken.error}"))
        return False
    sources = power_bi(f"{endpoint}/datasources")
    if not sources.success:
        print(
            hide(f"{name}: could not read its data sources: {sources.error}")
        )
        return False
    for source in (sources.data or {}).get("value", []):
        details = source.get("connectionDetails") or {}
        if source.get("datasourceType") != "Sql":
            print(
                f"{name}: a {source.get('datasourceType')} data source, which "
                "this script does not bind."
            )
            return False
        path = f"{details.get('server')};{details.get('database')}"
        connection = connections.get(path.lower())
        if connection is None:
            print(
                f"{name}: no shareable cloud connection to {path} that the "
                "service principal may use."
            )
            return False
        bound = pf.api_request(
            f"/workspaces/{workspace_id}/semanticModels/{model_id}"
            "/bindConnection",
            method="post",
            payload={
                "connectionBinding": {
                    "id": connection["id"],
                    "connectivityType": "ShareableCloud",
                    "connectionDetails": connection["connectionDetails"],
                }
            },
            return_result=True,
        )
        if not bound.success:
            print(hide(f"{name}: could not bind {path}: {bound.error}"))
            return False
        print(f"{name}: {path} bound to {connection['displayName']}.")
    return not refreshed or refresh(workspace_id, model_id, name)


def prepare_models(
    workspace_id: str,
    items: Sequence[SourceItem],
    results: Sequence[Any],
    *,
    refreshed: bool,
) -> bool:
    """
    Bind and refresh the import models just deployed, and those never
    refreshed or whose last refresh failed, so that a run that stopped after
    deploying is finished by the next one.
    """
    target = list_workspace(workspace_id)
    sent = {(r.item_type, r.display_name) for r in results if r.action in SENT}
    connections: dict[str, dict[str, Any]] | None = None
    ok = True
    for model in models(items):
        existing = target.get(model.key)
        # A Direct Lake model is left alone: it reads the tables of its
        # source as they are loaded.
        if existing is None or direct_lake(model):
            continue
        if model.key not in sent:
            latest = latest_refresh(
                f"/groups/{workspace_id}/datasets/{existing['id']}"
            )
            if latest is not None and latest.get("status") in REFRESHED:
                continue
            print(
                f"{label(model.key)}: never refreshed, or its last refresh "
                "failed."
            )
        if connections is None:
            connections = cloud_connections()
        ok = (
            prepare_model(
                workspace_id,
                str(existing["id"]),
                label(model.key),
                connections,
                refreshed=refreshed,
            )
            and ok
        )
    return ok


def value_set_in_place(
    workspace_id: str,
    items: Sequence[SourceItem],
    value_set: str | None,
    *,
    change: bool,
) -> bool:
    """
    Whether each variable library has the value set active.

    The active value set is no part of the definition, so a deployment does
    not set it. With ``change``, it is made active where it is not, and read
    back. Without a value set, the environment keeps the default values, and
    there is nothing to check.
    """
    if value_set is None:
        return True
    target = list_workspace(workspace_id)
    ok = True
    for library in libraries(items):
        existing = target.get(library.key)
        if existing is None:
            print(f"{label(library.key)}: not in the workspace.")
            ok = False
            continue
        try:
            if change:
                active = pf.set_active_value_set(
                    workspace_id, str(existing["id"]), value_set
                )
            else:
                active = pf.get_active_value_set(
                    workspace_id, str(existing["id"])
                )
        except pf.RequestError as error:
            print(hide(f"{label(library.key)}: {error}"))
            ok = False
            continue
        print(f"{label(library.key)}: the active value set is {active}.")
        ok = ok and active == value_set
    return ok


def parse_args(
    argv: Sequence[str] | None, prog: str | None = None
) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Deploy the items of a Git repository to a workspace, on "
        "a Fabric capacity or not.",
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument(
        "--environment",
        help="The environment to deploy to, such as prod: its entry of "
        "environments.yml gives its workspace, tenant, value set, "
        "parameters and the orphans it keeps.",
    )
    target.add_argument(
        "--branch",
        help="Deploy to the environment this branch deploys to, by its "
        "branch key, such as main or refs/heads/main, when only one is.",
    )
    parser.add_argument(
        "--workspace",
        help="The workspace to deploy to, by name or ID, instead of the one "
        "of the environment.",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="The folder of the items, in the repository. Default: the "
        "fabric-workspace folder of the repository.",
    )
    parser.add_argument(
        "--allow-deletions",
        action="store_true",
        help="Delete from the workspace the items the repository does not "
        "have, of the types the run manages, but those that hold data and "
        "those the environment keeps.",
    )
    parser.add_argument(
        "--no-refresh",
        dest="refresh",
        action="store_false",
        help="Bind the semantic models, but do not refresh them.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="How much pyfabricops logs as it goes. Defaults to INFO; "
        "DEBUG shows each API call.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--plan",
        action="store_true",
        help="Print what a run would send and delete, and change nothing.",
    )
    mode.add_argument(
        "--reconcile",
        action="store_true",
        help="Report how the target stands against the repository, and "
        "change nothing.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Deploy, plan or reconcile; 0 when all went well."""
    args = parse_args(argv, prog)
    if args.source is None:
        args.source = source_folder()
    # A pipeline gives no terminal, and Python would hold the output back
    # until the end; each line goes out as it is written instead.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)
    # No symbols: a console that is not UTF-8 cannot write them.
    pf.setup_logging(
        level=args.log_level, include_module=False, include_symbols=False
    )
    # pyfabricops logs the workspace by the ID the run gives it.
    public_log()
    if args.branch:
        matched = for_branch(args.branch)
        if len(matched) != 1:
            listed = ", ".join(e.name for e in matched) or "none"
            raise SystemExit(
                f"Branch {args.branch} deploys to {listed}; name one with "
                "--environment."
            )
        environment = matched[0]
    else:
        environment = read_environment(args.environment)
    connected = git_environment()
    if not environment.git_connected and not any(
        Path(args.source).rglob(".platform")
    ):
        print(f"{args.source.name} has no item: nothing to deploy.")
        return 0
    # In another tenant than the one connected to Git, whose workspace its
    # service principal cannot read: the IDs of dev come from the record.
    record: Mapping[str, Any] | None = None
    if connected is not None and environment.name in {
        e.name for e in across_tenants()
    }:
        record = load_record(connected)
    load_credentials(environment.name)
    check_tenant(environment)
    pf.set_auth_provider("env")
    if environment.git_connected:
        workspace = require_workspace(
            args.workspace or environment.workspace, environment.name
        )
        code = update_from_git(
            workspace,
            environment.name,
            apply=not (args.plan or args.reconcile),
            strict=not args.plan,
            deployed_apps=deploy_app_items(environment),
        )
        # The environments of another tenant would stop on it: said now,
        # before the pull request that reaches them.
        for problem in record_problems():
            print(f"Warning: {problem}")
        return code
    print(f"Reading the workspace of {environment.name}...")
    target = require_workspace(
        args.workspace or environment.workspace, environment.name
    )
    source: str | None = None
    if record is not None and connected is not None:
        source = str(record["workspace"])
        print(
            f"The IDs of {connected.name} are those of {IDS_NAME}: "
            f"{environment.name} is in another tenant."
        )
    elif connected is not None:
        source = require_workspace(connected.workspace, connected.name)
    if connected is not None and source is not None:
        if source.lower() == target.lower():
            raise SystemExit(
                f"The workspace to deploy to is that of {connected.name}, "
                "which is connected to Git."
            )

    with tempfile.TemporaryDirectory(prefix="pyfabricops-") as staging_dir:
        staging = Path(
            pf.copy_to_staging(str(args.source), staging_dir=staging_dir)
        )
        items = read_items(staging)
        print(f"{len(items)} item(s) in the repository.")
        drop_local_files(args.source, staging, items)
        problems = unsupported(
            items,
            translated=source is not None,
            target=list_workspace(target),
            environment=environment.name,
        )
        problems += without_capacity(target, items)
        if problems:
            raise SystemExit("\n".join(problems))
        for item in by_hand(items):
            print(
                f"{label(item.key)}: not deployed; the one made by hand in "
                f"{environment.name} is used."
            )
        given = read_parameters(environment, items)
        value_set = read_value_set(environment, items)
        # Those of the file, and of the repository for the others.
        apply_parameters(items, given)
        map_connections(staging, items, environment)
        ids = None
        if source is not None:
            print(
                f"Translating the IDs of {connected.name if connected else ''}"
                f" into those of {environment.name}..."
            )
            ids = (
                pf.WorkspaceIdMap.from_snapshot(record, target, staging)
                if record is not None
                else pf.WorkspaceIdMap.load(source, target, staging)
            )
            ids.translate(staging)
        # The types a run manages: those that hold no ID of a workspace,
        # unless the IDs of dev are translated.
        managed = [
            t for t in ITEM_TYPES if ids is not None or t in WITHOUT_GIT
        ]
        # The workspace is the state: what differs from it is what to send.
        print(
            f"Comparing {len(items)} item(s) with {environment.name}: Fabric "
            "returns the definition of each one, which takes a while..."
        )
        reconciliation = pf.reconcile_items(
            target, str(staging), str(staging), item_types=managed
        )
        # pyfabricops reads the items made by hand as unmanaged, though
        # the repository has them: no line, and no difference, for them.
        # Nor for the items of the Fabric Apps, which go apart.
        apps = app_items(reconciliation, environment, items)
        made = {f"UNMANAGED {i.name}.{i.item_type}:" for i in by_hand(items)}
        made |= {f"UNMANAGED {name}.{item_type}:" for item_type, name in apps}
        keys = {item.key for item in items} | apps
        unmanaged = [
            u
            for u in reconciliation.unmanaged
            if (u.item_type, u.display_name) not in keys
        ]
        print("== Reconciliation")
        # The count of pyfabricops has the items it reads as unmanaged.
        print(
            UNMANAGED.sub(
                f"{len(unmanaged)} unmanaged",
                "\n".join(
                    line
                    for line in reconciliation.describe().splitlines()
                    if not line.startswith(tuple(made))
                ),
            )
        )
        deleted, kept = orphans(reconciliation, managed, environment)
        for key in kept:
            print(f"{label(key)}: an orphan this script never deletes.")

        if args.reconcile:
            in_place = value_set_in_place(
                target, items, value_set, change=False
            )
            in_place = (
                mirroring_in_place(target, items, start=False) and in_place
            )
            ok = not reconciliation.plan.actions and not unmanaged
            return 0 if ok and in_place else 1

        for item in items:
            if item.item_type in APP_TYPES:
                continue
            found = (
                ids.references(item.key, item.folder).missing
                if ids is not None
                else set()
            )
            if found:
                names = ", ".join(map(label, sorted(found)))
                print(f"{label(item.key)} refers to {names}, not there yet.")
        verb = "deletes" if args.allow_deletions else "would delete"
        for key in deleted:
            print(f"{label(key)}: an orphan --allow-deletions {verb}.")
        # An app of apps/ that dev committed too: deploy-app deploys it, and
        # its definition, the build of dev when it was committed, would
        # undo what deploy-app sent.
        left = deploy_app_items(environment)
        for item in fabric_apps(items):
            if item.name in left:
                print(
                    f"{label(item.key)}: a Fabric App of apps/, left to "
                    "pyfabricops deploy-app."
                )
            else:
                print(
                    f"{label(item.key)}: a Fabric App, created or updated "
                    "from its definition after the other items."
                )
        if args.plan:
            return 0

        sending = to_send(reconciliation)
        results: list[Any] = []
        for item_type in managed:
            if item_type in sending:
                print(f"-- {item_type}...")
                # An item that could not be compared goes with its whole type.
                unchecked = any(
                    t == item_type for t, _ in reconciliation.unchecked
                )
                operation: Operation = (
                    pf.deploy_all_items if unchecked else pf.restore_items
                )
                arguments: dict[str, Any] = {"start_path": str(staging)}
                if not unchecked:
                    # Applied as it is, so each definition is read once.
                    arguments["reconciliation"] = reconciliation
                done = run_type(
                    item_type,
                    operation,
                    target,
                    staging,
                    arguments,
                    ids,
                    items,
                )
                if done is None:
                    return 1
                results += done
            # The value set is checked even when no library differs.
            if item_type == "VariableLibrary" and not value_set_in_place(
                target, items, value_set, change=True
            ):
                return 1
            # The lakehouses may have shortcuts to the replicated tables.
            if item_type == "MirroredDatabase" and not mirroring_in_place(
                target, items, start=True
            ):
                return 1
        if not deploy_fabric_apps(target, items, ids, left):
            return 1
        if args.allow_deletions and not delete_orphans(target, deleted):
            return 1
        published = publish_data_agents(target, results)
        ready = prepare_models(target, items, results, refreshed=args.refresh)
        return 0 if ready and published else 1
