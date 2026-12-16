import base64
import contextlib
import hashlib
import json
import os
import sys
import tempfile
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from typing import Any, Literal, TypeAlias

import requests
from azure.core.exceptions import ClientAuthenticationError
from azure.identity import (
    AuthenticationRecord,
    AuthenticationRequiredError,
    InteractiveBrowserCredential,
    TokenCachePersistenceOptions,
)
from dotenv import load_dotenv

from ..utils.exceptions import (
    AuthenticationError,
    OptionNotAvailableError,
    ResourceNotFoundError,
)
from ..utils.logging import get_logger
from .scopes import (
    AZURE_DEVOPS_SCOPE,
    FABRIC_SCOPE,
    GRAPH_SCOPE,
    POWERBI_SCOPE,
    STORAGE_SCOPE,
    TOKEN_TEMPLATE,
)

logger = get_logger(__name__)

# Define what should be publicly exported from this module
__all__ = ["set_auth_provider", "sign_in", "clear_token_cache"]

# What a token is for: the Fabric, Power BI, Graph or Azure DevOps API, or
# OneLake.
Audience: TypeAlias = Literal[
    "fabric", "powerbi", "graph", "storage", "azuredevops"
]

# The scope a token of each audience is requested for.
_SCOPES: dict[str, str] = {
    "fabric": FABRIC_SCOPE,
    "powerbi": POWERBI_SCOPE,
    "graph": GRAPH_SCOPE,
    "storage": STORAGE_SCOPE,
    "azuredevops": AZURE_DEVOPS_SCOPE,
}


def _default_cache_file() -> str:
    """Return the token cache file in the cache folder of the current user."""
    home = os.path.expanduser("~")
    if os.name == "nt":
        base = os.getenv("LOCALAPPDATA") or os.path.join(
            home, "AppData", "Local"
        )
    elif sys.platform == "darwin":
        base = os.path.join(home, "Library", "Caches")
    else:
        base = os.getenv("XDG_CACHE_HOME") or os.path.join(home, ".cache")
    return os.path.join(base, "pyfabricops", "token_cache.json")


def _belongs_to_another_user(path: str) -> bool:
    """Tell whether a path exists and another user owns it (POSIX only)."""
    getuid: Callable[[], int] | None = getattr(os, "getuid", None)
    if getuid is None:
        return False
    try:
        return os.stat(path).st_uid != getuid()
    except OSError:
        # Missing or unreachable: nobody's file to refuse.
        return False


class TokenCache:
    """
    Keep access tokens in a file only the current user can read.

    By default the file is ``pyfabricops/token_cache.json`` in the cache
    folder of the user (``%LOCALAPPDATA%`` on Windows, ``~/Library/Caches``
    on macOS, ``$XDG_CACHE_HOME`` or ``~/.cache`` elsewhere), and the
    ``pyfabricops`` folder is made private to the user. The file is replaced
    atomically by one only its owner can read, and a file owned by another
    user is never used. When the file cannot be used, the tokens are kept
    in memory for the rest of the process.

    Args:
        cache_file (str, optional): The cache file. Defaults to the one in
            the cache folder of the user.
    """

    def __init__(self, cache_file: str | None = None):
        self._private_folder = cache_file is None
        self.cache_file = cache_file or _default_cache_file()
        # The tokens of this process, once the file cannot be used.
        self._memory: dict[str, Any] | None = None

    def _use_memory(self, reason: str) -> None:
        """Keep the tokens in memory for the rest of the process."""
        if self._memory is None:
            logger.warning(
                f"Token cache {self.cache_file} not used ({reason}); tokens "
                "are kept in memory for this process."
            )
            self._memory = {}

    def load_tokens(self) -> dict[str, Any]:
        """Load tokens from cache"""
        if self._memory is not None:
            return dict(self._memory)
        if _belongs_to_another_user(self.cache_file):
            self._use_memory("the file belongs to another user")
            return {}
        try:
            with open(self.cache_file, encoding="utf-8") as f:
                tokens = json.load(f)
        except (OSError, ValueError):
            return {}
        return tokens if isinstance(tokens, dict) else {}

    def save_tokens(self, tokens: dict[str, Any]) -> None:
        """Save tokens to cache"""
        if self._memory is None:
            try:
                self._write(tokens)
                return
            except OSError as e:
                self._use_memory(str(e))
        self._memory = dict(tokens)

    def _write(self, tokens: dict[str, Any]) -> None:
        """Replace the file atomically by one only its owner can read."""
        folder = os.path.dirname(os.path.abspath(self.cache_file))
        if self._private_folder:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            if _belongs_to_another_user(folder):
                raise PermissionError(f"{folder} belongs to another user")
            if hasattr(os, "getuid"):
                os.chmod(folder, 0o700)
        elif _belongs_to_another_user(self.cache_file):
            raise PermissionError("the file belongs to another user")

        # mkstemp creates the file readable and writable by its owner only.
        handle, temporary = tempfile.mkstemp(dir=folder, prefix=".tokens-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as f:
                json.dump(tokens, f)
            os.replace(temporary, self.cache_file)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(temporary)
            raise

    def get_token(self, token_key: str) -> dict | None:
        """Get a specific token from cache"""
        tokens = self.load_tokens()
        return tokens.get(token_key)

    def is_token_valid(
        self, token_key: str, buffer_seconds: int = 300
    ) -> bool:
        """Check if a token is still valid"""
        token_data = self.get_token(token_key)
        if not token_data or not token_data.get("access_token"):
            return False

        now = time.time()
        expires_at = token_data.get("expires_at", 0)
        return (expires_at - now) > buffer_seconds

    def store_token(self, token_key: str, access_token: str, expires_in: int):
        """Store a new token in cache"""
        tokens = self.load_tokens()
        tokens[token_key] = {
            "access_token": access_token,
            "expires_at": time.time() + expires_in,
        }
        self.save_tokens(tokens)

    def forget(self, which: Callable[[str], bool]) -> None:
        """Drop the tokens whose key matches, keeping the others."""
        tokens = self.load_tokens()
        kept = {k: v for k, v in tokens.items() if not which(k)}
        if kept != tokens:
            self.save_tokens(kept)

    def clear_cache(self) -> None:
        """Clear the token cache by deleting the cache file"""
        if self._memory is not None:
            self._memory = {}
        if _belongs_to_another_user(self.cache_file):
            logger.warning(
                f"Cache file {self.cache_file} belongs to another user; "
                "not removed."
            )
            return
        try:
            os.remove(self.cache_file)
        except FileNotFoundError:
            logger.warning(f"Cache file not found: {self.cache_file}")
        else:
            logger.info(f"Token cache cleared: {self.cache_file}")


def _identity_key(
    audience: str,
    credential_type: str,
    credentials: Mapping[str, str | None],
) -> str:
    """
    Name the cache entry of a token after the identity that obtains it.

    The tenant, the client ID and, for the password flow, the username are
    hashed, so the cache does not list them; secrets are never part of it.
    """
    parts = [
        credentials.get("fab_tenant_id"),
        credentials.get("fab_client_id"),
    ]
    if credential_type == "user":
        parts.append(credentials.get("fab_username"))
    identity = "\n".join(part or "" for part in parts)
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    return f"{audience.upper()}_{credential_type.upper()}_{digest}"


class CredentialProvider(ABC):
    """Abstract class for different credential providers"""

    @abstractmethod
    def get_credentials(self) -> dict[str, str]:
        """Return the necessary credentials"""
        pass


class EnvCredentialProvider(CredentialProvider):
    """Environment variable credential provider"""

    def get_credentials(self) -> dict[str, str]:
        load_dotenv()
        return {
            "fab_client_id": os.getenv("FAB_CLIENT_ID"),
            "fab_client_secret": os.getenv("FAB_CLIENT_SECRET"),
            "fab_tenant_id": os.getenv("FAB_TENANT_ID"),
            "fab_username": os.getenv("FAB_USERNAME"),
            "fab_password": os.getenv("FAB_PASSWORD"),
            "github_token": os.getenv("GH_TOKEN"),
        }


# The name of the session of the browser sign-in that MSAL keeps between
# runs, encrypted for the user (DPAPI on Windows, the Keychain on macOS,
# libsecret on Linux).
SESSION_NAME = "pyfabricops"


class OAuthProvider:
    """
    OAuth interactive authentication provider.

    The browser sign-in is kept between runs: MSAL keeps the session in a
    store encrypted for the user, and ``auth_record.json``, next to the
    token cache, names the account, so that the next run asks for a token
    without the browser. ``clear_token_cache()`` forgets both.
    """

    def __init__(self, cache: TokenCache):
        self.cache = cache
        # One browser sign-in for every audience of the process: the
        # credential asks for the next scope with the account it signed in.
        self._credential: InteractiveBrowserCredential | None = None
        self.record_file = os.path.join(
            os.path.dirname(os.path.abspath(cache.cache_file)),
            "auth_record.json",
        )

    def _persistence(self) -> dict[str, Any]:
        """The options that keep the session between runs, when they can."""
        return {
            "cache_persistence_options": TokenCachePersistenceOptions(
                name=SESSION_NAME
            )
        }

    def _new(
        self,
        record: AuthenticationRecord | None,
        tenant_id: str | None,
        silent: bool = False,
    ) -> InteractiveBrowserCredential:
        """
        A credential of the account of the record, or of whoever signs in;
        ``silent`` raises AuthenticationRequiredError instead of opening the
        browser.
        """
        options: dict[str, Any] = self._persistence()
        if record is not None:
            options["authentication_record"] = record
            options["tenant_id"] = record.tenant_id
        elif tenant_id:
            options["tenant_id"] = tenant_id
        if silent:
            options["disable_automatic_authentication"] = True
        try:
            return InteractiveBrowserCredential(**options)
        except ValueError as e:
            # No encrypted store (a Linux without libsecret): this process
            # only.
            logger.warning(f"The sign-in is not kept between runs: {e}")
            options.pop("cache_persistence_options")
            return InteractiveBrowserCredential(**options)

    def load_record(self) -> AuthenticationRecord | None:
        """The account of the last sign-in, if one is kept."""
        try:
            with open(self.record_file, encoding="utf-8") as f:
                return AuthenticationRecord.deserialize(f.read())
        except (OSError, ValueError, KeyError):
            return None

    def _save_record(self, record: AuthenticationRecord) -> None:
        """Keep the account of a sign-in, readable only by the user."""
        folder = os.path.dirname(self.record_file)
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=folder, prefix=".record-")
            with os.fdopen(handle, "w", encoding="utf-8") as f:
                f.write(record.serialize())
            os.replace(temporary, self.record_file)
        except OSError as e:
            logger.warning(f"The sign-in is not kept between runs: {e}")

    def forget_record(self) -> None:
        """Forget the account of the last sign-in."""
        with contextlib.suppress(FileNotFoundError):
            os.remove(self.record_file)
        self._credential = None

    def credential(self) -> InteractiveBrowserCredential:
        """The credential of the browser sign-in, the kept one if any."""
        if self._credential is None:
            self._credential = self._new(self.load_record(), None)
        return self._credential

    def sign_in(
        self, tenant_id: str | None = None, fresh: bool = False
    ) -> dict:
        """
        Sign in now; the Fabric token it gives. The account of the last
        sign-in is taken without the browser while its session lasts,
        unless ``fresh`` or another tenant is asked for.
        """
        self.cache.forget(lambda key: key.endswith("_INTERACTIVE"))
        record = None if fresh else self.load_record()
        if record is not None and tenant_id in (None, record.tenant_id):
            try:
                self._new(record, None, silent=True).get_token(FABRIC_SCOPE)
                self._credential = self._new(record, None)
                return self.get_token("fabric")
            except (AuthenticationRequiredError, ClientAuthenticationError):
                logger.info("The kept sign-in has expired: signing in again.")
        credential = self._new(None, tenant_id)
        self._save_record(credential.authenticate(scopes=[FABRIC_SCOPE]))
        self._credential = credential
        return self.get_token("fabric")

    def get_token(self, audience: Audience = "fabric") -> dict:
        if audience not in _SCOPES:
            raise OptionNotAvailableError(
                f"Audience not available. Available: {', '.join(_SCOPES)}. "
                f"Got: {audience}"
            )
        scope = _SCOPES[audience]
        token_key = f"{audience.upper()}_INTERACTIVE"

        # Check if cached token is still valid
        if self.cache.is_token_valid(token_key):
            return self.cache.get_token(token_key)

        logger.info("Opening browser for user authentication...")
        new_token = self.credential().get_token(scope)

        if not new_token:
            raise ResourceNotFoundError("Access token not found.")

        logger.success("Token retrieved successfully.")

        # Calculate expires_in based on expires_on
        expires_in = int(new_token.expires_on - time.time())
        self.cache.store_token(token_key, new_token.token, expires_in)

        return self.cache.get_token(token_key)


class FabricNotebookProvider:
    """Fabric Notebook authentication provider using notebookutils.credentials"""

    def __init__(self, cache: TokenCache):
        self.cache = cache
        self._notebookutils = None

    def _get_notebookutils(self):
        """Lazy load notebookutils module"""
        if self._notebookutils is None:
            try:
                from notebookutils import credentials

                self._notebookutils = credentials
            except ImportError:
                raise AuthenticationError(
                    "notebookutils is not available. "
                    "This authentication method only works inside Microsoft Fabric notebooks. "
                    'If you are running outside Fabric, use set_auth_provider("env") or set_auth_provider("oauth") instead.'
                )
        return self._notebookutils

    def get_token(self, audience: Audience = "fabric") -> dict:
        """Get token from Fabric notebook context"""
        token_key = f"{audience.upper()}_NOTEBOOK"

        # Check if cached token is still valid
        if self.cache.is_token_valid(token_key):
            return self.cache.get_token(token_key)

        logger.info("Getting token from Fabric notebook context...")
        credentials = self._get_notebookutils()

        # notebookutils names its resources: "storage" for OneLake, "pbi"
        # for the Fabric and Power BI APIs.
        resource = "storage" if audience == "storage" else "pbi"
        access_token = credentials.getToken(resource)

        if not access_token:
            raise ResourceNotFoundError(
                f"Access token not found for resource: {resource}"
            )

        logger.success("Token retrieved successfully from Fabric notebook.")

        # Store in cache with default expiration (1 hour)
        expires_in = 3600
        self.cache.store_token(token_key, access_token, expires_in)

        return self.cache.get_token(token_key)


class TokenManager:
    """Main token and authentication manager"""

    def __init__(
        self, auth_provider: Literal["env", "oauth", "fabric"] = "env"
    ):
        self.cache = TokenCache()
        self.auth_provider = auth_provider
        self.credential_type: Literal["spn", "user"] = "spn"
        self._credential_providers = {
            "env": EnvCredentialProvider(),
        }
        self.oauth_provider = OAuthProvider(self.cache)
        self.fabric_provider = FabricNotebookProvider(self.cache)

    def set_auth_provider(
        self,
        source: Literal["env", "oauth", "fabric"] = "env",
        credential_type: Literal["spn", "user"] = "spn",
    ):
        """Define the authentication provider and credential type"""
        if source not in ["env", "oauth", "fabric"]:
            raise OptionNotAvailableError(
                f"Source not available. Available: env, oauth, fabric. Got: {source}"
            )
        if credential_type not in ["spn", "user"]:
            raise OptionNotAvailableError(
                f"credential_type not available. Available: spn, user. Got: {credential_type}"
            )
        self.auth_provider = source
        self.credential_type = credential_type

    def _build_token_payload(
        self,
        audience: Audience,
        credential_type: Literal["spn", "user"],
        credentials: dict[str, str],
    ) -> dict:
        """Construct the payload for token request"""
        scope = _SCOPES[audience]

        payload = {
            "client_id": credentials["fab_client_id"],
            "client_secret": credentials["fab_client_secret"],
            "tenant_id": credentials["fab_tenant_id"],
            "grant_type": "client_credentials"
            if credential_type == "spn"
            else "password",
            "scope": scope,
        }

        if credential_type == "user":
            payload["username"] = credentials["fab_username"]
            payload["password"] = credentials["fab_password"]

        return payload

    def _retrieve_token_from_api(
        self,
        audience: Audience,
        credential_type: Literal["spn", "user"],
    ) -> dict:
        """Makes an HTTP request to retrieve the token"""
        if self.auth_provider not in self._credential_providers:
            raise OptionNotAvailableError(
                f"Invalid auth provider: {self.auth_provider}"
            )

        credentials = self._credential_providers[
            self.auth_provider
        ].get_credentials()
        tenant_id = credentials["fab_tenant_id"]
        url = TOKEN_TEMPLATE.format(tenant_id=tenant_id)

        payload = self._build_token_payload(
            audience, credential_type, credentials
        )

        try:
            resp = requests.post(url, data=payload)
            if resp.status_code == 200:
                return resp.json()
            else:
                raise AuthenticationError(
                    f"Token request failed: {resp.status_code} - {resp.text}"
                )
        except Exception as e:
            raise AuthenticationError(f"Failed to retrieve token: {str(e)}")

    def get_token(
        self,
        audience: Audience = "fabric",
        credential_type: Literal["spn", "user"] | None = None,
    ) -> dict:
        """Get a valid token, using cache when possible"""

        # Resolve credential_type: use the globally configured value when not
        # explicitly overridden by the caller.
        if credential_type is None:
            credential_type = self.credential_type

        # OAuth uses a different flow
        if self.auth_provider == "oauth":
            return self.oauth_provider.get_token(audience)

        # Fabric notebook uses notebookutils
        if self.auth_provider == "fabric":
            return self.fabric_provider.get_token(audience)

        # For env, use cache + API, with one cache entry per identity
        provider = self._credential_providers.get(self.auth_provider)
        credentials = provider.get_credentials() if provider else {}
        token_key = _identity_key(audience, credential_type, credentials)

        # Check if cached token is still valid
        if self.cache.is_token_valid(token_key):
            return self.cache.get_token(token_key)

        # Fetch new token from API
        token_response = self._retrieve_token_from_api(
            audience, credential_type
        )
        if not token_response:
            raise ResourceNotFoundError("Access token not found.")

        # Store in cache
        self.cache.store_token(
            token_key,
            token_response["access_token"],
            token_response["expires_in"],
        )

        return self.cache.get_token(token_key)


# Global instance of the token manager
# This allows the same instance to be used across the application
_token_manager = TokenManager()


def set_auth_provider(
    source: Literal["env", "oauth", "fabric"] = "env",
    *,
    credential_type: Literal["spn", "user"] = "spn",
) -> None:
    """
    Set the authentication provider for token retrieval.

    Args:
        source (str): The provider of credentials. Can be ``"env"``,
            ``"oauth"``, or ``"fabric"``.
        credential_type (str): The credential flow to use when
            ``source="env"``. ``"spn"`` (default) uses the
            ``client_credentials`` grant with ``FAB_CLIENT_ID``,
            ``FAB_CLIENT_SECRET``, and ``FAB_TENANT_ID``.
            ``"user"`` uses the ROPC ``password`` grant with
            ``FAB_USERNAME``, ``FAB_PASSWORD``, ``FAB_CLIENT_ID``, and
            ``FAB_TENANT_ID``. Ignored for ``"oauth"`` and ``"fabric"``
            providers.

    Returns:
        None

    Raises:
        OptionNotAvailableError: If the source or credential_type is not
            one of the available options.

    Examples:
        ### Service Principal (default)
        ```python
        set_auth_provider("env")
        # or explicitly:
        set_auth_provider("env", credential_type="spn")
        ```

        ### User / ROPC — useful for CI/CD without a Service Principal
        ```python
        set_auth_provider("env", credential_type="user")
        ```

        ### OAuth (Interactive)
        ```python
        set_auth_provider("oauth")
        ```

        ### Fabric Notebook (uses notebookutils.credentials)
        ```python
        set_auth_provider("fabric")
        ```
        This method is designed for use inside Microsoft Fabric notebooks where
        the user is already authenticated. It uses notebookutils.credentials.getToken()
        to retrieve the access token.
    """
    global _token_manager
    _token_manager.set_auth_provider(source, credential_type=credential_type)


def _claims(access_token: str) -> dict[str, Any]:
    """The claims of an access token, read without checking its signature."""
    try:
        payload = access_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError) as e:
        raise AuthenticationError(f"Unreadable access token: {e}") from e
    return claims if isinstance(claims, dict) else {}


def sign_in(
    tenant_id: str | None = None, *, fresh: bool = False
) -> dict[str, str]:
    """
    Sign in, and use that account from then on.

    It does what ``set_auth_provider("oauth")`` does, and says who signed
    in. The sign-in is kept between runs, encrypted for the user: while
    its session lasts, the account of the last sign-in is taken without
    the browser. The other audiences (Power BI, Graph, OneLake) ask no
    second sign-in. ``clear_token_cache()`` forgets it.

    Args:
        tenant_id (str, optional): The tenant to sign in to. Defaults to the
            home tenant of the account chosen in the browser, or the tenant
            of the last sign-in. Another tenant than that one opens the
            browser.
        fresh (bool): Open the browser even when a sign-in is kept, such as
            to sign in as someone else. Defaults to False.

    Returns:
        dict: Who signed in: ``tenant_id``, ``object_id`` (the Entra object
        ID of the user) and ``username`` (their sign-in name).

    Raises:
        AuthenticationError: If the token says no tenant or user.

    Examples:
        ```python
        import pyfabricops as pf

        me = pf.sign_in()
        print(me["username"], me["tenant_id"])
        ```
    """
    global _token_manager
    _token_manager.set_auth_provider("oauth")
    token = _token_manager.oauth_provider.sign_in(tenant_id, fresh=fresh)
    claims = _claims(token["access_token"])
    tenant, user = claims.get("tid"), claims.get("oid")
    if not tenant or not user:
        raise AuthenticationError(
            "The token of the sign-in names no tenant or user."
        )
    username = (
        claims.get("upn")
        or claims.get("preferred_username")
        or claims.get("unique_name")
        or claims.get("name")
        or user
    )
    return {
        "tenant_id": str(tenant).lower(),
        "object_id": str(user).lower(),
        "username": str(username),
    }


def clear_token_cache() -> None:
    """
    Clear the token cache by deleting the cache file, and forget the
    browser sign-in kept between runs.

    This will force all subsequent token requests to retrieve new tokens
    from the authentication provider. With ``set_auth_provider("env")``
    each identity (tenant, client ID and, for the password flow, user) has
    its own cache entry, so switching credentials needs no clearing; clear
    the cache to sign in with another account through ``"oauth"`` or
    ``sign_in()`` (or call ``sign_in(fresh=True)``).

    Returns:
        None

    Examples:
        ```python
        from pyfabricops.api.auth import clear_token_cache

        # Clear all cached tokens
        clear_token_cache()
        ```
    """
    global _token_manager
    _token_manager.cache.clear_cache()
    _token_manager.oauth_provider.forget_record()


def _get_token(
    audience: Audience = "fabric",
    auth_provider: Literal["env", "oauth", "fabric"] = "env",
    credential_type: Literal["spn", "user"] | None = None,
) -> dict | None:
    """Get a token, using the globally configured credential_type when not overridden."""
    return _token_manager.get_token(audience, credential_type)
