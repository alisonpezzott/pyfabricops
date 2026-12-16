"""Tests for the token audiences: the Fabric, Power BI and Graph APIs, and
OneLake storage."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from azure.identity import AuthenticationRecord

from pyfabricops.api.auth import (
    FabricNotebookProvider,
    OAuthProvider,
    TokenCache,
    TokenManager,
)
from pyfabricops.api.scopes import (
    AZURE_DEVOPS_SCOPE,
    FABRIC_SCOPE,
    GRAPH_SCOPE,
    POWERBI_SCOPE,
    STORAGE_SCOPE,
)
from pyfabricops.utils.exceptions import OptionNotAvailableError

_CREDENTIALS = {
    "fab_client_id": "client",
    "fab_client_secret": "not-a-secret",
    "fab_tenant_id": "tenant",
}


@pytest.mark.parametrize(
    ("audience", "scope"),
    [
        ("fabric", FABRIC_SCOPE),
        ("powerbi", POWERBI_SCOPE),
        ("graph", GRAPH_SCOPE),
        ("storage", STORAGE_SCOPE),
        ("azuredevops", AZURE_DEVOPS_SCOPE),
    ],
)
def test_each_audience_asks_for_its_scope(audience: str, scope: str) -> None:
    """A service principal's token request names the audience's scope."""
    payload = TokenManager()._build_token_payload(
        audience,  # type: ignore[arg-type]
        "spn",
        _CREDENTIALS,
    )

    assert payload["scope"] == scope


def test_a_storage_token_is_kept_apart_from_a_fabric_token(
    tmp_path: Path,
) -> None:
    """Each audience has its own cache entry, reused while it is valid."""
    manager = TokenManager()
    manager.cache = TokenCache(str(tmp_path / "token_cache.json"))
    answers = [
        {"access_token": "for-fabric", "expires_in": 3600},
        {"access_token": "for-storage", "expires_in": 3600},
    ]

    with (
        patch.object(
            manager._credential_providers["env"],
            "get_credentials",
            return_value=_CREDENTIALS,
        ),
        patch.object(
            manager, "_retrieve_token_from_api", side_effect=answers
        ) as retrieve,
    ):
        tokens = [
            manager.get_token("fabric")["access_token"],
            manager.get_token("storage")["access_token"],
            manager.get_token("storage")["access_token"],
        ]

    assert tokens == ["for-fabric", "for-storage", "for-storage"]
    assert [c.args[0] for c in retrieve.call_args_list] == [
        "fabric",
        "storage",
    ]


def test_an_interactive_storage_token_asks_for_the_storage_scope(
    tmp_path: Path,
) -> None:
    """The browser sign-in requests the scope of the audience."""
    provider = OAuthProvider(TokenCache(str(tmp_path / "token_cache.json")))
    credential = MagicMock()
    credential.get_token.return_value = SimpleNamespace(
        token="for-storage", expires_on=4_102_444_800
    )

    with patch(
        "pyfabricops.api.auth.InteractiveBrowserCredential",
        return_value=credential,
    ):
        token = provider.get_token("storage")

    credential.get_token.assert_called_once_with(STORAGE_SCOPE)
    assert token["access_token"] == "for-storage"


def test_an_unknown_audience_is_refused(tmp_path: Path) -> None:
    """The error lists the audiences there are."""
    provider = OAuthProvider(TokenCache(str(tmp_path / "token_cache.json")))

    with pytest.raises(OptionNotAvailableError, match="storage"):
        provider.get_token("onelake")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("audience", "resource"),
    [("storage", "storage"), ("fabric", "pbi"), ("powerbi", "pbi")],
)
def test_a_notebook_asks_notebookutils_for_the_matching_resource(
    tmp_path: Path, audience: str, resource: str
) -> None:
    """Inside Fabric, OneLake takes a token for "storage"."""
    provider = FabricNotebookProvider(
        TokenCache(str(tmp_path / "token_cache.json"))
    )
    credentials = MagicMock()
    credentials.getToken.return_value = "from-notebook"

    with patch.object(
        provider, "_get_notebookutils", return_value=credentials
    ):
        provider.get_token(audience)  # type: ignore[arg-type]

    credentials.getToken.assert_called_once_with(resource)


def _token_of(claims: dict) -> str:
    """An unsigned access token that carries these claims."""
    import base64
    import json

    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    return f"header.{body.rstrip('=')}.signature"


def _signed_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[object, MagicMock]:
    """A token manager of its own, and the credential the browser gives."""
    from pyfabricops.api import auth

    manager = auth.TokenManager()
    manager.cache = TokenCache(str(tmp_path / "token_cache.json"))
    manager.oauth_provider = OAuthProvider(manager.cache)
    monkeypatch.setattr(auth, "_token_manager", manager)
    credential = MagicMock()
    credential.get_token.return_value = SimpleNamespace(
        token=_token_of(
            {"tid": "TENANT", "oid": "USER", "upn": "me@contoso.com"}
        ),
        expires_on=4_102_444_800,
    )
    credential.authenticate.return_value = AuthenticationRecord(
        "tenant",
        "client",
        "login.microsoftonline.com",
        "home",
        "me@contoso.com",
    )
    return manager, credential


def test_sign_in_opens_the_browser_and_says_who(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first sign-in, whose token gives the tenant and the user."""
    from pyfabricops.api import auth

    manager, credential = _signed_in(tmp_path, monkeypatch)
    manager.cache.store_token("FABRIC_INTERACTIVE", "someone-else", 3600)
    with patch(
        "pyfabricops.api.auth.InteractiveBrowserCredential",
        return_value=credential,
    ) as browser:
        me = auth.sign_in("tenant")
        auth._get_token("graph")

    assert me == {
        "tenant_id": "tenant",
        "object_id": "user",
        "username": "me@contoso.com",
    }
    # The browser once, for every audience, kept encrypted between runs;
    # the cached token of someone else not taken.
    credential.authenticate.assert_called_once()
    assert browser.call_count == 1
    assert browser.call_args.kwargs["tenant_id"] == "tenant"
    assert browser.call_args.kwargs["cache_persistence_options"].name == (
        "pyfabricops"
    )
    assert credential.get_token.call_count == 2
    assert manager.auth_provider == "oauth"
    assert (tmp_path / "auth_record.json").is_file()


def test_a_kept_sign_in_opens_no_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next run takes the account of the record, silently."""
    from pyfabricops.api import auth

    manager, credential = _signed_in(tmp_path, monkeypatch)
    with patch(
        "pyfabricops.api.auth.InteractiveBrowserCredential",
        return_value=credential,
    ):
        auth.sign_in()
        credential.authenticate.reset_mock()
        manager.oauth_provider = OAuthProvider(manager.cache)  # a new run
        assert auth.sign_in()["username"] == "me@contoso.com"
        credential.authenticate.assert_not_called()

        # Another tenant, or fresh, opens the browser.
        auth.sign_in("another-tenant")
        auth.sign_in(fresh=True)
        assert credential.authenticate.call_count == 2


def test_an_expired_kept_sign_in_opens_the_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from azure.identity import AuthenticationRequiredError

    from pyfabricops.api import auth

    manager, credential = _signed_in(tmp_path, monkeypatch)
    silent = MagicMock()
    silent.get_token.side_effect = AuthenticationRequiredError(
        scopes=["fabric"]
    )

    def browser(**options: object) -> MagicMock:
        return (
            silent
            if options.get("disable_automatic_authentication")
            else credential
        )

    with patch(
        "pyfabricops.api.auth.InteractiveBrowserCredential",
        side_effect=browser,
    ):
        auth.sign_in()
        credential.authenticate.reset_mock()
        auth.sign_in()
    credential.authenticate.assert_called_once()


def test_clearing_the_cache_forgets_the_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pyfabricops.api import auth

    manager, credential = _signed_in(tmp_path, monkeypatch)
    with patch(
        "pyfabricops.api.auth.InteractiveBrowserCredential",
        return_value=credential,
    ):
        auth.sign_in()
    auth.clear_token_cache()
    assert manager.oauth_provider.load_record() is None


@pytest.mark.parametrize(
    ("endpoint", "url"),
    [
        (
            "/contoso/_apis/projects",
            "https://dev.azure.com/contoso/_apis/projects",
        ),
        (
            "https://vsaex.dev.azure.com/contoso/_apis/x",
            "https://vsaex.dev.azure.com/contoso/_apis/x",
        ),
    ],
)
def test_azure_devops_takes_its_other_hosts(endpoint: str, url: str) -> None:
    """An absolute URL of a host of Azure DevOps is called as it is."""
    from pyfabricops.api import api

    response = SimpleNamespace(
        ok=True, status_code=200, content=b"{}", headers={}, json=dict
    )
    with (
        patch.object(api, "_get_token", return_value={"access_token": "t"}),
        patch.object(api, "_send", return_value=response) as send,
    ):
        api.api_request(endpoint, audience="azuredevops", method="put")
    assert send.call_args.kwargs["url"] == url
    assert send.call_args.kwargs["method"] == "PUT"
