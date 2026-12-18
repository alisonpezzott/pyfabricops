"""Tests of credentials.py: the tenant of a run, and logs without secrets."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

import pyfabricops as pf
from pyfabricops.cicd import config
from pyfabricops.cicd import credentials as common
from pyfabricops.cicd.config import Environment, parse
from pyfabricops.utils.logging import SUCCESS_LEVEL

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"

CONFIG = f"""
environments:
  dev: {{ workspace: d, gitConnected: true, tenant: {TENANT_A} }}
  prod: {{ workspace: p, branch: main, tenant: {TENANT_B.upper()} }}
  test: {{ workspace: t, branch: test }}
"""


def environments() -> dict[str, Environment]:
    return {e.name: e for e in parse(CONFIG)}


def test_credentials_of_another_tenant_stop_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_A)
    with pytest.raises(SystemExit) as error:
        common.check_tenant(environments()["prod"])
    assert "another tenant" in str(error.value)


def test_the_tenant_is_compared_without_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_B)
    common.check_tenant(environments()["prod"])


def test_an_environment_without_tenant_takes_any(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_A)
    common.check_tenant(environments()["test"])


def test_only_an_environment_of_a_known_other_tenant_is_across() -> None:
    # prod gives another tenant than dev; test gives none, so it is read
    # as being in the tenant of dev, as before.
    assert [e.name for e in config.across_tenants(parse(CONFIG))] == ["prod"]


def test_nothing_is_across_tenants_without_the_tenant_of_dev() -> None:
    text = CONFIG.replace(f", tenant: {TENANT_A}", "")
    assert config.across_tenants(parse(text)) == []


def test_hide_removes_secrets_and_ids() -> None:
    common._SECRETS.add("s3cret")
    text = common.hide(f"s3cret for {TENANT_A}")
    assert text == "*** for <id>"


def test_hide_writes_the_name_of_a_kept_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(common, "_NAMES", {})
    common.keep_name(TENANT_A.upper(), "prod")
    text = common.hide(f"Workspace '{TENANT_A}', not '{TENANT_B}'.")
    assert text == "Workspace 'prod', not '<id>'."


def test_the_log_of_a_run_writes_names_not_ids(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """pyfabricops logs the workspace by the ID a run gives it."""
    monkeypatch.setattr(common, "_NAMES", {})
    monkeypatch.setattr(common, "_SECRETS", {"s3cret"})
    pf.setup_logging(include_module=False, include_symbols=False)
    try:
        common.public_log()
        common.keep_name(TENANT_A, "prod")
        logger = logging.getLogger("pyfabricops.helpers.deployment")
        logger.log(
            SUCCESS_LEVEL, "1 item(s) deployed to workspace '%s'.", TENANT_A
        )
        logger.warning(f"Request {TENANT_B} failed with s3cret.")
        escaped = TENANT_B.replace("-", "\\-")
        logger.info(f"Find & replace with regex '(?i){escaped}'")
    finally:
        pf.reset_logging()
    out = capsys.readouterr().out
    assert "deployed to workspace 'prod'." in out
    assert "Request <id> failed with ***." in out
    assert "with regex '(?i)<id>'" in out
    assert TENANT_A not in out
    assert TENANT_B not in out
    assert TENANT_B[:8] not in out


def test_the_env_file_of_the_environment_comes_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in common.CREDENTIALS:
        # Set, then removed: monkeypatch takes away what load_dotenv sets.
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    (tmp_path / ".env").write_text(
        "FAB_TENANT_ID=from-env\nFAB_CLIENT_ID=c\nFAB_CLIENT_SECRET=s\n",
        encoding="utf-8",
    )
    (tmp_path / ".env.prod").write_text(
        "FAB_TENANT_ID=from-prod\n", encoding="utf-8"
    )
    monkeypatch.setattr(common, "_SECRETS", set())
    config.set_root(tmp_path)
    try:
        common.load_credentials("prod")
    finally:
        config.set_root(None)
    assert os.environ["FAB_TENANT_ID"] == "from-prod"
    assert os.environ["FAB_CLIENT_ID"] == "c"


@pytest.mark.parametrize(
    "secret", ["$(FAB-CLIENT-SECRET)", "$(FAB_CLIENT_SECRET)", " $(x) "]
)
def test_a_variable_azure_devops_did_not_expand_is_told(secret: str) -> None:
    values = {
        "FAB_TENANT_ID": TENANT_A,
        "FAB_CLIENT_ID": "client",
        "FAB_CLIENT_SECRET": secret,
    }
    with pytest.raises(SystemExit, match="with hyphens") as stop:
        common.check_expanded(values)
    assert "FAB_CLIENT_SECRET is" in str(stop.value)
    assert "FAB_CLIENT_ID" not in str(stop.value).split(":")[0]


def test_a_secret_with_a_dollar_inside_is_not_a_macro() -> None:
    common.check_expanded(
        {
            "FAB_TENANT_ID": TENANT_A,
            "FAB_CLIENT_ID": "client",
            "FAB_CLIENT_SECRET": "a$(b)c",
        }
    )


def test_load_credentials_stops_on_an_unexpanded_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config.set_root(tmp_path)
    monkeypatch.setenv("FAB_TENANT_ID", TENANT_A)
    monkeypatch.setenv("FAB_CLIENT_ID", "$(FAB-CLIENT-ID)")
    monkeypatch.setenv("FAB_CLIENT_SECRET", "secret")
    try:
        with pytest.raises(SystemExit, match="FAB_CLIENT_ID is"):
            common.load_credentials("prod")
    finally:
        config.set_root(None)


REFUSED = (
    "Failed to retrieve token: Token request failed: 401 - "
    '{"error":"invalid_client","error_description":"AADSTS7000215: Invalid '
    "client secret provided. Ensure the secret being sent in the request is "
    "the client secret value, not the client secret ID, for a secret added "
    f"to app '{TENANT_B}'. Trace ID: 1 Correlation ID: 2 Timestamp: 3\","
    '"error_codes":[7000215]}'
)


def test_a_refused_token_is_told_in_a_line_without_the_application() -> None:
    message = common.token_failure(pf.AuthenticationError(REFUSED))
    assert message.startswith(
        "Could not get a token for the service principal: AADSTS7000215"
    )
    assert TENANT_B not in message
    assert "Trace ID" not in message
    assert "error_codes" not in message


def test_any_other_token_failure_is_still_told_without_ids() -> None:
    message = common.token_failure(
        pf.AuthenticationError(f"Failed to retrieve token: {TENANT_B} down")
    )
    assert TENANT_B not in message and "down" in message
