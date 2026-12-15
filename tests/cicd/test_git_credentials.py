"""Tests of git_credentials.py: finding the connection of a repo."""

from __future__ import annotations

from typing import Any

import pytest

from pyfabricops.cicd.git_credentials import (
    choose,
    explain,
    matching,
    repository_url,
)

ADO = {
    "gitProviderType": "AzureDevOps",
    "organizationName": "contoso",
    "projectName": "Sales Project",
    "repositoryName": "sales",
}


def connection(name: str, kind: str, path: str) -> dict[str, Any]:
    return {
        "id": f"id-{name}",
        "displayName": name,
        "connectionDetails": {"type": kind, "path": path},
    }


CONNECTIONS = [
    connection(
        "ado-sales",
        "AzureDevOpsSourceControl",
        "https://dev.azure.com/contoso/Sales%20Project/_git/sales/",
    ),
    connection(
        "ado-other",
        "AzureDevOpsSourceControl",
        "https://dev.azure.com/contoso/Other/_git/other/",
    ),
    connection(
        "sql",
        "SQL",
        "https://dev.azure.com/contoso/Sales%20Project/_git/sales/",
    ),
]


def test_the_url_of_the_repository_of_a_workspace() -> None:
    assert repository_url(ADO) == (
        "https://dev.azure.com/contoso/Sales Project/_git/sales"
    )
    github = {
        "gitProviderType": "GitHub",
        "ownerName": "contoso",
        "repositoryName": "sales",
    }
    assert repository_url(github) == "https://github.com/contoso/sales"
    assert repository_url({}) is None


def test_finds_the_source_control_connection_of_the_repository() -> None:
    url = repository_url(ADO)
    assert url is not None
    assert [c["displayName"] for c in matching(CONNECTIONS, url)] == [
        "ado-sales"
    ]
    assert choose(None, CONNECTIONS, url)["displayName"] == "ado-sales"


def test_a_connection_given_by_name_or_id_wins() -> None:
    assert choose("ado-other", CONNECTIONS, None)["id"] == "id-ado-other"
    assert choose("ID-ADO-OTHER", CONNECTIONS, None)["id"] == "id-ado-other"


@pytest.mark.parametrize(
    ("given", "url", "message"),
    [
        ("missing", None, "No connection missing"),
        (None, None, "Cannot tell the repository"),
        (None, "https://github.com/contoso/none", "No source control"),
    ],
)
def test_an_unclear_connection_stops(
    given: str | None, url: str | None, message: str
) -> None:
    with pytest.raises(SystemExit) as error:
        choose(given, CONNECTIONS, url)
    assert message in str(error.value)


def test_known_errors_say_what_to_do() -> None:
    error = (
        '{"errorCode":"DMTS_UserIsNotAllowedToAccessAzureKeyVaultConnection'
        'ErrorCode","requestId":"11111111-1111-1111-1111-111111111111"}'
    )
    assert "Key Vault Secrets User" in explain(error)
    assert "11111111" not in explain(
        "failed for 11111111-1111-1111-1111-111111111111"
    )
