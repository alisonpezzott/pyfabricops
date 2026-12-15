"""Tests of config.py: the schema of environments.yml."""

from __future__ import annotations

import pytest

from pyfabricops.cicd.config import parse

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"

BASE = """
apps:
  sales:
    item: Sales App
defaults:
  valueSet: Production
  tenant: 11111111-1111-1111-1111-111111111111
environments:
  dev:
    workspace: ws-dev
    branch: develop
    gitConnected: true
  prod:
    workspace: ws-prod
    branch: main
    parameters:
      Sales:
        Server: "server"
    apps:
      sales:
        semanticModels:
          sales: Sales Model
          finance: { workspace: shared, model: Finance }
"""


def test_reads_the_template_file() -> None:
    environments = {e.name: e for e in parse(BASE)}
    assert set(environments) == {"dev", "prod"}
    dev, prod = environments["dev"], environments["prod"]
    assert dev.git_connected and dev.branches == ("develop",)
    # Only the tenant of the defaults reaches the environment of Git.
    assert dev.tenant == TENANT_A and dev.value_set is None
    assert prod.value_set == "Production" and prod.tenant == TENANT_A
    assert prod.parameters == {"Sales": {"Server": "server"}}
    app = prod.apps["sales"]
    assert app.item == "Sales App" and app.workspace == "ws-prod"
    assert app.semantic_models["sales"].workspace == "ws-prod"
    assert app.semantic_models["finance"].workspace == "shared"


def test_a_branch_fans_out_to_every_environment_of_it() -> None:
    text = f"""
environments:
  prod-a: {{ workspace: a, branch: main, tenant: {TENANT_A} }}
  prod-b: {{ workspace: b, branch: [main, "release/*"], tenant: {TENANT_B} }}
"""
    environments = parse(text)
    assert [e.name for e in environments if e.deploys("main")] == [
        "prod-a",
        "prod-b",
    ]
    assert [e.name for e in environments if e.deploys("release/1")] == [
        "prod-b"
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("environments: {}", "no environments"),
        ("environments: { Prod: { workspace: w } }", "lowercase"),
        ("environments: { prod: { branch: main } }", "no workspace"),
        ("environments: { prod: { workspace: w, other: 1 } }", "unknown key"),
        ("environments: { prod: { workspace: w, tenant: x } }", "tenant"),
        (
            "environments: { prod: { workspace: w, parameters: "
            "{ M: { Port: 5432 } } } }",
            "not text",
        ),
        (
            "environments: { a: { workspace: w, gitConnected: true }, "
            "b: { workspace: v, gitConnected: true } }",
            "One environment at most",
        ),
        (
            "environments: { dev: { workspace: w, gitConnected: true, "
            "valueSet: P } }",
            "connected to Git",
        ),
        (
            "defaults: { workspace: w }\n"
            "environments: { p: { workspace: w } }",
            "defaults cannot give workspace",
        ),
        (
            "environments: { p: { workspace: w, apps: { sales: {} } } }",
            "not one of the apps",
        ),
        (
            "apps: { Sales: { item: S } }\n"
            "environments: { p: { workspace: w } }",
            "lowercase",
        ),
        (
            "apps: { sales: {} }\nenvironments: { p: { workspace: w } }",
            "give item",
        ),
    ],
)
def test_rejects_a_wrong_file(text: str, message: str) -> None:
    with pytest.raises(SystemExit) as error:
        parse(text)
    assert message in str(error.value)


def test_every_environment_of_an_app_binds_the_same_aliases() -> None:
    text = """
apps: { sales: { item: S } }
environments:
  dev:
    workspace: d
    apps: { sales: { semanticModels: { sales: M } } }
  prod:
    workspace: p
    apps: { sales: { semanticModels: { other: M } } }
"""
    with pytest.raises(SystemExit) as error:
        parse(text)
    assert "same semantic model aliases" in str(error.value)


def test_an_app_may_have_its_own_item_name_and_workspace() -> None:
    text = """
apps: { sales: { item: Sales App } }
environments:
  prod:
    workspace: p
    apps: { sales: { item: Sales, workspace: apps-ws } }
"""
    app = parse(text)[0].apps["sales"]
    assert (app.item, app.workspace) == ("Sales", "apps-ws")
