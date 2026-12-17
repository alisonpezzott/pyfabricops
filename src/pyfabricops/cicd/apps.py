"""
Deploy the Fabric Apps of apps/ to an environment of environments.yml.

Fabric Apps have no item definition to export or import yet, so the Rayfin
CLI is the only way in. This command wraps it the same way locally and in a
pipeline, for each app of the environment whose folder holds an app:

1. looks up the workspace of the app and the semantic models it reads, by
   name, with the service principal of .env or of the pipeline;
2. binds the app to those models: an app that reads them through
   ``fabric-app-data`` gets their IDs in the bundle at build time, so each
   environment gets its own build; an app that reads them through Rayfin
   connectors gets them as environment variables of ``rayfin up``,
   ``<ALIAS>_WORKSPACE_ID`` and ``<ALIAS>_ITEM_ID``, which its rayfin.yml
   names in the connector of that alias (``workspaceId:
   ${SALES_WORKSPACE_ID}``); with --bind-only they are written to its
   rayfin/.env instead, which Git ignores, for the build of the CI and a
   local ``rayfin dev``, as Rayfin reads rayfin.yml there too;
3. runs ``rayfin up`` with an access token of the service principal in
   RAYFIN_TOKEN, which builds, applies the schema and uploads the bundle;
4. checks the deployed endpoint, and prints what ``rayfin up status`` says
   when it gives no answer.

::

    pyfabricops deploy-app --environment dev
    pyfabricops deploy-app --environment prod --apps sales
    pyfabricops deploy-app --environment prod --force     # drops data
    pyfabricops deploy-app --environment prod --bind-only --placeholder

Only the owner of a Fabric App can deploy to it, so each environment has a
service principal of its own, the one that first deployed its apps. Its
secret never reaches the Rayfin CLI nor the build of an app: they get an
access token, which lasts an hour and is hidden in the logs. Nothing the
command prints holds an ID: the logs of a public repository are public.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from typing import Any

import yaml

from .config import App, Environment, read_all, read_environment
from .credentials import (
    CREDENTIALS,
    GUID,
    check_tenant,
    fabric_token,
    hide,
    load_credentials,
)

GENERATED = "src/fabric.generated.ts"
PLACEHOLDER = "00000000-0000-0000-0000-000000000000"
# A workspace and a semantic model ID, by the alias of the model.
Models = Mapping[str, tuple[str, str]]


def child_environment(
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """
    The environment of a command of an app: that of this one without the
    credentials of the service principal, which neither the Rayfin CLI nor
    the build of the app needs, plus what is given.
    """
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in CREDENTIALS
    }
    environment.update(extra or {})
    return environment


def npx(
    app: App, *args: str, extra: Mapping[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run an npm package binary of an app, from its folder."""
    executable = shutil.which("npx")
    if executable is None:
        raise SystemExit("npx not found: install Node.js 20, 22 or 24.")
    return subprocess.run(
        [executable, *args],
        cwd=app.folder,
        env=child_environment(extra),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def run(app: App, *args: str) -> str:
    """Run npx and return its output; exit, hiding IDs, when it fails."""
    result = npx(app, *args)
    if result.returncode != 0:
        print(hide(result.stdout + result.stderr).strip(), file=sys.stderr)
        raise SystemExit(f"{app.name}: npx {args[0]} {args[1]} failed.")
    return result.stdout


def resolve(app: App) -> tuple[str, dict[str, tuple[str, str]]]:
    """The workspace ID of the app and, by alias, its models' IDs."""
    import pyfabricops as pf

    pf.set_auth_provider("env")
    workspace_id = pf.resolve_workspace(app.workspace)
    if workspace_id is None:
        raise SystemExit(
            f"{app.name}: workspace {app.workspace} not found, or the "
            "service principal is not a member of it."
        )
    models: dict[str, tuple[str, str]] = {}
    for alias, model in app.semantic_models.items():
        model_workspace = pf.resolve_workspace(model.workspace)
        if model_workspace is None:
            raise SystemExit(
                f"{app.name}, {alias}: workspace {model.workspace} not "
                "found, or the service principal is not a member of it."
            )
        model_id = (
            model.model
            if GUID.fullmatch(model.model)
            else pf.get_semantic_model_id(model_workspace, model.model)
        )
        if model_id is None:
            raise SystemExit(
                f"{app.name}, {alias}: semantic model {model.model} not "
                f"found in {model.workspace}."
            )
        models[alias] = (str(model_workspace), str(model_id))
    return str(workspace_id), models


def variables(alias: str) -> tuple[str, str]:
    """
    The environment variables that give a Rayfin connector the workspace
    and the item of the model of an alias: SALES_WORKSPACE_ID and
    SALES_ITEM_ID for sales, any character but a letter or a digit as _.
    """
    name = re.sub(r"[^0-9A-Za-z]+", "_", alias).strip("_").upper()
    return f"{name}_WORKSPACE_ID", f"{name}_ITEM_ID"


def model_variables(models: Models) -> dict[str, str]:
    """The workspace and item IDs of each alias, by environment variable."""
    found: dict[str, str] = {}
    for alias, (workspace_id, model_id) in models.items():
        workspace_variable, item_variable = variables(alias)
        found[workspace_variable] = workspace_id
        found[item_variable] = model_id
    return found


def uses_fabric_app_data(app: App) -> bool:
    """
    Whether the app reads its semantic models through fabric-app-data, as
    the dataapp template does: it has fabric.yaml, or a package.json of it
    depends on @microsoft/fabric-app-data. Otherwise it reads them through
    Rayfin connectors, as the Universal App does.
    """
    if (app.folder / "fabric.yaml").is_file():
        return True
    manifests = [app.folder / "package.json"]
    manifests += sorted(app.folder.glob("packages/*/package.json"))
    for manifest in manifests:
        with contextlib.suppress(OSError, json.JSONDecodeError):
            content = json.loads(manifest.read_text(encoding="utf-8"))
            for key in ("dependencies", "devDependencies"):
                if "@microsoft/fabric-app-data" in (content.get(key) or {}):
                    return True
    return False


def connectors(app: App) -> list[dict[str, Any]]:
    """The connectors of the rayfin.yml of the app, as it declares them."""
    path = app.folder / "rayfin" / "rayfin.yml"
    try:
        content = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    found = content.get("connectors") if isinstance(content, dict) else None
    return [c for c in found or [] if isinstance(c, dict)]


def check_connectors(app: App, models: Models) -> None:
    """
    Exit when a connector of a bound alias names its workspace or its item
    in rayfin.yml, as the IDs of the environment would not reach it; say
    so of a semantic model connector of no bound alias, which reads the
    same model in every environment.
    """
    for connector in connectors(app):
        name = str(connector.get("name") or "")
        config = connector.get("config") or {}
        given = [
            key
            for key in ("workspaceId", "itemId")
            if "${" not in str(config.get(key, "${}"))
        ]
        if not given:
            continue
        workspace_variable, item_variable = variables(name)
        if name in models:
            raise SystemExit(
                f"{app.name}: the connector {name} of rayfin.yml names its "
                f"{' and '.join(given)}, so the semantic model of each "
                f"environment would not reach it. Write workspaceId: "
                f"${{{workspace_variable}}} and itemId: ${{{item_variable}}} "
                "in its config."
            )
        if connector.get("type") == "fabric-semanticmodel":
            print(
                f"{app.name}: the connector {name} names its "
                f"{' and '.join(given)} in rayfin.yml, and no environment "
                "binds it: every environment reads that same model."
            )


def write_variables(app: App, models: Models) -> None:
    """
    Set the variables of the models in rayfin/.env of the app, keeping its
    other lines, such as those rayfin up writes: rayfin env and rayfin dev
    resolve rayfin.yml too, and stop on a variable it names that is not set.
    """
    path = app.folder / "rayfin" / ".env"
    wanted = model_variables(models)
    lines = (
        path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    )
    written: set[str] = set()
    for index, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if "=" in line and key in wanted:
            lines[index] = f"{key}={wanted[key]}"
            written.add(key)
    lines += [f"{k}={v}" for k, v in wanted.items() if k not in written]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def bind(
    app: App, profile: str, models: Models, write_env: bool = False
) -> None:
    """
    Write the profile of fabric.yaml and regenerate the TS config; for an
    app with Rayfin connectors, with write_env, write the variables of the
    models to its rayfin/.env.
    """
    if not models:
        # An app that reads no semantic model has no fabric-app-data.
        print(f"{app.name}: no semantic model to bind.")
        return
    if not uses_fabric_app_data(app):
        names = ", ".join(
            f"{alias} ({', '.join(variables(alias))})" for alias in models
        )
        if write_env:
            write_variables(app, models)
            given = "written to rayfin/.env"
        else:
            given = "given to rayfin up"
        print(f"{app.name}: reads {names} through Rayfin connectors, {given}.")
        return
    if not (app.folder / "fabric.yaml").is_file():
        run(app, "fabric-app-data", "init")
    for alias, (workspace_id, model_id) in models.items():
        run(
            app,
            "fabric-app-data",
            "add",
            "semanticModel",
            alias,
            "-w",
            workspace_id,
            "-i",
            model_id,
            "-p",
            profile,
        )
    run(app, "fabric-app-data", "use", profile, "-o", GENERATED)
    print(f"{app.name}: bound {', '.join(models)} (profile {profile}).")


def outcome_of(output: str) -> dict[str, Any]:
    """
    The JSON object Rayfin writes last with --output json or --json, or {}.
    Rayfin can write lines before it on the same stream, such as "[rayfin]
    using ambient token from RAYFIN_TOKEN" when signed in with a token.
    """
    lines = output.strip().splitlines()
    for start in reversed(range(len(lines))):
        if not lines[start].lstrip().startswith("{"):
            continue
        with contextlib.suppress(json.JSONDecodeError):
            found = json.loads("\n".join(lines[start:]))
            if isinstance(found, dict):
                return found
    return {}


def signed_in(workspace_id: str) -> dict[str, str]:
    """
    What signs a Rayfin command in as the service principal: a new access
    token for each command, so that none expires during a long one.
    """
    return {
        "RAYFIN_TOKEN": fabric_token().value,
        "RAYFIN_WORKSPACE_ID": workspace_id,
        "RAYFIN_TENANT_ID": os.environ["FAB_TENANT_ID"],
    }


def up(
    app: App, workspace_id: str, force: bool, models: Models | None = None
) -> None:
    """Run rayfin up; exit with Rayfin's own message when it fails."""
    args = [
        "rayfin",
        "up",
        "--workspace-id",
        workspace_id,
        "--item-name",
        app.item,
        "--yes",
        "--output",
        "json",
    ]
    if force:
        args.append("--force")
    # rayfin up adds the hosting URL of the app to allowedRedirectUris in
    # rayfin.yml. Put the file back as it was, so that a local deployment
    # leaves no change to commit; every deployment adds it again.
    rayfin_yml = app.folder / "rayfin" / "rayfin.yml"
    original = rayfin_yml.read_bytes()
    try:
        result = npx(
            app,
            *args,
            extra={
                **signed_in(workspace_id),
                **model_variables(models or {}),
            },
        )
    finally:
        rayfin_yml.write_bytes(original)
    outcome = outcome_of(result.stdout)
    if result.returncode != 0 or outcome.get("status") != "success":
        message = outcome.get("error") or result.stdout + result.stderr
        print(hide(str(message)).strip(), file=sys.stderr)
        raise SystemExit(f"{app.name}: rayfin up failed.")
    for warning in outcome.get("warnings") or []:
        print(f"{app.name}: warning: {hide(str(warning))}")
    print(f"{app.name}: deployed {app.item}.")


def status(app: App, workspace_id: str, models: Models | None = None) -> None:
    """
    Exit when the endpoint of the app does not answer 200, with what
    stopped the check: rayfin up status --json writes nothing when it
    cannot check, such as when it finds no deployment of the workspace or a
    variable of rayfin.yml is not set, so it is asked again, in words, for
    its own message. It reads rayfin.yml as rayfin up does, so it is given
    the same variables of the semantic models.
    """
    extra = {**signed_in(workspace_id), **model_variables(models or {})}
    result = npx(
        app,
        "rayfin",
        "up",
        "status",
        "--json",
        extra=extra,
    )
    outcome = outcome_of(result.stdout)
    health = outcome.get("endpointHealth") or {}
    if health.get("httpStatus") == 200:
        print(f"{app.name}: endpoint check 200.")
        return
    failure = outcome.get("error")
    if isinstance(failure, dict):
        failure = failure.get("message") or failure.get("code")
    error = health.get("error") or health.get("errorCode") or failure
    if not error and health.get("httpStatus"):
        error = f"HTTP {health['httpStatus']}"
    if not error and outcome.get("authenticated") is False:
        error = "rayfin up status could not sign in with the token"
    if not error:
        again = npx(
            app,
            "rayfin",
            "up",
            "status",
            "--verbose",
            extra=extra,
        )
        said = hide(again.stdout + again.stderr).strip()
        if said:
            print(f"{app.name}: rayfin up status says:", file=sys.stderr)
            print("\n".join(said.splitlines()[-40:]), file=sys.stderr)
        error = (
            "rayfin up status gave no endpoint health (above, what it says)"
        )
    raise SystemExit(f"{app.name}: endpoint check failed: {hide(str(error))}.")


def chosen(environment: Environment, names: str | None) -> list[App]:
    """
    The apps to deploy: those named, or every one of the environment, but
    those whose folder holds no app yet.
    """
    wanted = [n for n in (names or "").split(",") if n]
    unknown = sorted(set(wanted) - set(environment.apps))
    if unknown:
        raise SystemExit(
            f"{environment.where}: no app {', '.join(unknown)}. Its apps: "
            f"{', '.join(environment.apps) or 'none'}."
        )
    apps: list[App] = []
    for name, app in environment.apps.items():
        if wanted and name not in wanted:
            continue
        if not app.present:
            print(f"{name}: apps/{name} holds no package.json; skipped.")
            continue
        apps.append(app)
    return apps


def main(argv: Sequence[str] | None = None, prog: str | None = None) -> int:
    """Deploy the apps of the environment given."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Deploy the Fabric Apps of apps/ to an environment of "
        "environments.yml.",
    )
    parser.add_argument(
        "--environment",
        help="the environment to deploy to; with --placeholder, optional: "
        "every app of environments.yml",
    )
    parser.add_argument(
        "--apps",
        help="the apps to deploy, by folder, comma-separated; default: all "
        "the apps of the environment",
    )
    parser.add_argument(
        "--bind-only",
        action="store_true",
        help="binds the semantic models and stops: no deployment",
    )
    parser.add_argument(
        "--placeholder",
        action="store_true",
        help="with --bind-only: placeholder IDs, no lookup, no secret (CI)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="allows schema changes that lose data (rayfin up --force)",
    )
    args = parser.parse_args(argv)
    if args.placeholder and not args.bind_only:
        parser.error("--placeholder needs --bind-only.")
    if not (args.environment or args.placeholder):
        parser.error("--environment is required.")
    environments = read_all()  # the whole file valid, the same aliases
    if args.placeholder:
        # Every environment of an app binds the same aliases, so any one
        # of them gives the app its placeholders.
        every = {
            name: app
            for environment in reversed(environments)
            for name, app in environment.apps.items()
        }
        scope = (
            read_environment(args.environment)
            if args.environment
            else Environment(
                name="ci",
                workspace="",
                branches=(),
                tenant=None,
                git_connected=False,
                value_set=None,
                parameters={},
                apps=every,
            )
        )
        for app in chosen(scope, args.apps):
            placeholders = {
                alias: (PLACEHOLDER, PLACEHOLDER)
                for alias in app.semantic_models
            }
            check_connectors(app, placeholders)
            bind(app, "ci", placeholders, write_env=True)
        return 0
    environment = read_environment(args.environment)
    apps = chosen(environment, args.apps)
    if not apps:
        print(f"{environment.name}: no app to deploy.")
        return 0
    load_credentials(environment.name)
    check_tenant(environment)
    for app in apps:
        workspace_id, models = resolve(app)
        check_connectors(app, models)
        bind(app, environment.name, models, write_env=args.bind_only)
        if args.bind_only:
            continue
        up(app, workspace_id, args.force, models)
        status(app, workspace_id, models)
    return 0
