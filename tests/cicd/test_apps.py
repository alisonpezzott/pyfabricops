"""Tests of apps.py: the secret never reaches the Rayfin CLI."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pyfabricops.cicd import apps as deploy_app
from pyfabricops.cicd import config
from pyfabricops.cicd import credentials as common
from pyfabricops.cicd.config import App

SECRET = "the-client-secret"
TOKEN = "eyJ.the-access-token"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> App:
    """An app in a temporary apps/, with a service principal set."""
    monkeypatch.setattr(config, "apps_folder", lambda: tmp_path)
    folder = tmp_path / "sales" / "rayfin"
    folder.mkdir(parents=True)
    (folder / "rayfin.yml").write_text("id: sales\n")
    monkeypatch.setenv("FAB_TENANT_ID", "tenant")
    monkeypatch.setenv("FAB_CLIENT_ID", "client")
    monkeypatch.setenv("FAB_CLIENT_SECRET", SECRET)
    monkeypatch.setattr(
        deploy_app, "fabric_token", lambda: common.Token(TOKEN, 3600)
    )
    monkeypatch.setattr(shutil, "which", lambda _: "npx")
    return App("sales", "Sales App", "ws", {})


def test_rayfin_up_gets_a_token_and_never_the_secret(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        calls.append({"args": args, **kwargs})
        # rayfin up rewrites rayfin.yml; the script puts it back.
        (app.folder / "rayfin" / "rayfin.yml").write_text("changed\n")
        return subprocess.CompletedProcess(
            args, 0, stdout='{"status": "success"}\n', stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    deploy_app.up(app, "workspace-id", force=False)

    (call,) = calls
    assert SECRET not in " ".join(call["args"])
    assert "login" not in call["args"]
    environment = call["env"]
    assert not {"FAB_CLIENT_SECRET", "FAB_CLIENT_ID"} & set(environment)
    assert environment["RAYFIN_TOKEN"] == TOKEN
    assert environment["RAYFIN_WORKSPACE_ID"] == "workspace-id"
    assert environment["RAYFIN_TENANT_ID"] == "tenant"
    assert call["cwd"] == app.folder
    assert (app.folder / "rayfin" / "rayfin.yml").read_text() == "id: sales\n"


def test_a_failed_deployment_exits_with_no_secret(
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    common._SECRETS.update({SECRET, TOKEN})

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        message = (
            f"failed with {TOKEN} for 11111111-1111-1111-1111-111111111111"
        )
        return subprocess.CompletedProcess(args, 1, stdout="", stderr=message)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(SystemExit):
        deploy_app.up(app, "workspace-id", force=False)
    printed = capsys.readouterr().err
    assert TOKEN not in printed and "11111111" not in printed


DEV_WS = "11111111-1111-1111-1111-111111111111"
DEV_MODEL = "22222222-2222-2222-2222-222222222222"


def test_an_alias_gives_its_variables() -> None:
    assert deploy_app.variables("sales") == (
        "SALES_WORKSPACE_ID",
        "SALES_ITEM_ID",
    )
    assert deploy_app.variables("sm-teste") == (
        "SM_TESTE_WORKSPACE_ID",
        "SM_TESTE_ITEM_ID",
    )


def test_rayfin_up_gets_the_ids_of_each_model_as_variables(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        calls.append(kwargs)
        return subprocess.CompletedProcess(
            args, 0, stdout='{"status": "success"}\n', stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    deploy_app.up(
        app, "ws", force=False, models={"teste": (DEV_WS, DEV_MODEL)}
    )

    environment = calls[0]["env"]
    assert environment["TESTE_WORKSPACE_ID"] == DEV_WS
    assert environment["TESTE_ITEM_ID"] == DEV_MODEL


def test_rayfin_up_status_gets_the_same_variables(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    # rayfin up status reads rayfin.yml too, and stops, without a word in
    # --json, on a variable it references that is not set.
    calls: list[dict[str, Any]] = []

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        calls.append(kwargs)
        return subprocess.CompletedProcess(
            args,
            0,
            stdout='{"endpointHealth": {"httpStatus": 200}}',
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    deploy_app.status(app, "ws", models={"teste": (DEV_WS, DEV_MODEL)})

    environment = calls[0]["env"]
    assert environment["TESTE_WORKSPACE_ID"] == DEV_WS
    assert environment["TESTE_ITEM_ID"] == DEV_MODEL


def test_an_app_with_rayfin_connectors_needs_no_fabric_app_data(
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (app.folder / "package.json").write_text('{"dependencies": {}}')

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        raise AssertionError(f"ran {args}")

    monkeypatch.setattr(subprocess, "run", fake_run)
    deploy_app.bind(app, "prod", {"teste": (DEV_WS, DEV_MODEL)})
    out = capsys.readouterr().out
    assert "through Rayfin connectors" in out
    assert "TESTE_WORKSPACE_ID" in out
    # A deployment gives them to rayfin up, and writes no file.
    assert not (app.folder / "rayfin" / ".env").exists()


def test_bind_only_writes_the_variables_to_rayfin_env(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    # rayfin env, before the build, resolves rayfin.yml too.
    (app.folder / "package.json").write_text('{"dependencies": {}}')
    env = app.folder / "rayfin" / ".env"
    env.write_text(
        "# Rayfin environment configuration\n"
        "RAYFIN_PUBLIC_API_URL=https://example\n"
        "TESTE_ITEM_ID=old\n"
    )
    deploy_app.bind(app, "dev", {"teste": (DEV_WS, DEV_MODEL)}, write_env=True)
    assert env.read_text().splitlines() == [
        "# Rayfin environment configuration",
        "RAYFIN_PUBLIC_API_URL=https://example",
        f"TESTE_ITEM_ID={DEV_MODEL}",
        f"TESTE_WORKSPACE_ID={DEV_WS}",
    ]
    out = capsys.readouterr().out
    assert "written to rayfin/.env" in out
    assert DEV_WS not in out


def test_placeholder_writes_a_rayfin_env_for_the_build_of_the_ci(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    (app.folder / "package.json").write_text('{"dependencies": {}}')
    env = app.folder / "rayfin" / ".env"
    assert not env.exists()
    deploy_app.bind(
        app,
        "ci",
        {"teste": (deploy_app.PLACEHOLDER, deploy_app.PLACEHOLDER)},
        write_env=True,
    )
    assert env.read_text() == (
        f"TESTE_WORKSPACE_ID={deploy_app.PLACEHOLDER}\n"
        f"TESTE_ITEM_ID={deploy_app.PLACEHOLDER}\n"
    )


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"fabric.yaml": "profiles: {}\n"}, True),
        (
            {
                "packages/frontend/package.json": (
                    '{"dependencies": {"@microsoft/fabric-app-data": "1"}}'
                )
            },
            True,
        ),
        ({"package.json": '{"dependencies": {"react": "19"}}'}, False),
    ],
)
def test_fabric_app_data_is_found_by_its_file_or_its_package(
    app: App, files: dict[str, str], expected: bool
) -> None:
    for name, text in files.items():
        path = app.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    assert deploy_app.uses_fabric_app_data(app) is expected


def connector(workspace: str, item: str) -> str:
    return (
        "id: sales\n"
        "connectors:\n"
        "  - name: teste\n"
        "    type: fabric-semanticmodel\n"
        "    config:\n"
        f"      workspaceId: {workspace}\n"
        f"      itemId: {item}\n"
    )


def test_a_bound_connector_must_read_its_ids_from_variables(app: App) -> None:
    rayfin_yml = app.folder / "rayfin" / "rayfin.yml"
    rayfin_yml.write_text(connector(DEV_WS, DEV_MODEL))
    models = {"teste": (DEV_WS, DEV_MODEL)}
    with pytest.raises(SystemExit, match=r"\$\{TESTE_WORKSPACE_ID\}"):
        deploy_app.check_connectors(app, models)

    rayfin_yml.write_text(
        connector("${TESTE_WORKSPACE_ID}", "${TESTE_ITEM_ID}")
    )
    deploy_app.check_connectors(app, models)


def test_an_unbound_connector_with_ids_reads_one_model_everywhere(
    app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    (app.folder / "rayfin" / "rayfin.yml").write_text(
        connector(DEV_WS, DEV_MODEL)
    )
    deploy_app.check_connectors(app, {})
    assert "every environment reads that same model" in capsys.readouterr().out


def test_a_healthy_endpoint_passes(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = '{"endpointHealth": {"httpStatus": 200, "reachable": true}}'
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: subprocess.CompletedProcess(
            args, 0, stdout=answer, stderr=""
        ),
    )
    deploy_app.status(app, "ws")


def test_a_healthy_endpoint_passes_after_the_token_notice(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Signed in with RAYFIN_TOKEN, Rayfin writes a line before the JSON.
    answer = (
        "[rayfin] using ambient token from RAYFIN_TOKEN\n"
        '{"deployed": true, "endpointHealth": {"httpStatus": 200}}\n'
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: subprocess.CompletedProcess(
            args, 0, stdout=answer, stderr=""
        ),
    )
    deploy_app.status(app, "ws")


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ('{"status": "success"}', {"status": "success"}),
        ('notice\n{"status": "success"}\n', {"status": "success"}),
        ('notice\n{\n  "a": {\n    "b": 1\n  }\n}\n', {"a": {"b": 1}}),
        ("Project has not been deployed\n", {}),
        ("", {}),
        ("[1, 2]", {}),
    ],
)
def test_the_outcome_is_the_last_json_object(
    output: str, expected: dict[str, Any]
) -> None:
    assert deploy_app.outcome_of(output) == expected


def test_a_silent_status_is_asked_again_in_words(
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: Any) -> Any:
        calls.append(args)
        if "--json" in args:
            # What rayfin up status --json writes when it finds no
            # deployment of the workspace: nothing.
            return subprocess.CompletedProcess(args, 3, stdout="", stderr="")
        return subprocess.CompletedProcess(
            args,
            3,
            stdout=f"Project has not been deployed to {DEV_WS}\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="gave no endpoint health"):
        deploy_app.status(app, "ws")
    err = capsys.readouterr().err
    assert "Project has not been deployed" in err
    assert DEV_WS not in err
    assert "--verbose" in calls[-1]


def test_the_error_of_status_is_printed(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = (
        '{"status": "error", "error": {"code": "deployment-not-found", '
        '"message": "No deployment found."}}'
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: subprocess.CompletedProcess(
            args, 1, stdout=answer, stderr=""
        ),
    )
    with pytest.raises(SystemExit, match="No deployment found"):
        deploy_app.status(app, "ws")
