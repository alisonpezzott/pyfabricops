"""
What the deployment of a workspace and of its Fabric Apps share: the
credentials of the run, the check of the tenant of an environment, and
logs fit to be public.

The service principal of a run is FAB_TENANT_ID, FAB_CLIENT_ID and
FAB_CLIENT_SECRET, from the environment of the process (a pipeline) or
from .env at the root of the repository (a local run).
"""

from __future__ import annotations

import getpass
import logging
import os
import re
import sys
from dataclasses import dataclass

import requests
from dotenv import load_dotenv

from .config import Environment, root

CREDENTIALS = ("FAB_TENANT_ID", "FAB_CLIENT_ID", "FAB_CLIENT_SECRET")
GUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
# What hide() replaces: a GUID, also as a regular expression writes it,
# "d257b49e\-211f\-...", as pyfabricops logs its find and replace.
_LOGGED_ID = re.compile(
    r"[0-9a-f]{8}\\?-[0-9a-f]{4}\\?-[0-9a-f]{4}\\?-[0-9a-f]{4}\\?-[0-9a-f]{12}",
    re.IGNORECASE,
)
# The audience of the Fabric REST API, which the Rayfin CLI asks for too.
FABRIC_SCOPE = "https://api.fabric.microsoft.com/.default"
TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
# Values hide() replaces, besides the secret of the service principal.
_SECRETS: set[str] = set()
# The names hide() writes in place of the IDs they stand for, in lower case.
_NAMES: dict[str, str] = {}


def load_credentials(environment: str | None = None) -> None:
    """
    Load the credentials of a local run, and check the service principal.

    Those of the process win, as in a pipeline; then those of
    .env.<environment>, when there is one, such as .env.prod; then those
    of .env.
    """
    if environment:
        load_dotenv(root() / f".env.{environment}")
    load_dotenv(root() / ".env")
    missing = [name for name in CREDENTIALS if not os.environ.get(name)]
    if missing:
        raise SystemExit(
            f"Missing {', '.join(missing)}: set them in .env.<environment> "
            "or .env (see .env.example), or in the environment of the "
            "pipeline."
        )
    _SECRETS.add(os.environ["FAB_CLIENT_SECRET"])


def check_tenant(environment: Environment) -> None:
    """
    Exit when the credentials of the run are of another tenant than the
    one environments.yml gives the environment.

    It runs before any call to Fabric, so that the secrets of one client
    never reach the workspace of another one, whose name may be the same.
    """
    if environment.tenant is None:
        return
    tenant = os.environ.get("FAB_TENANT_ID", "").strip().lower()
    if tenant != environment.tenant:
        raise SystemExit(
            f"{environment.where}: the credentials of this run are of "
            "another tenant than the one of the environment. Check the "
            f"secrets of the {environment.name} environment of the pipeline."
        )


def check_same_tenant(source: Environment, target: Environment) -> None:
    """
    Exit when the environment connected to Git, whose items are read, and
    the one to deploy to are in different tenants.

    The service principal of the target reads the workspace of the source
    to translate its IDs, which it cannot do in another tenant. Keep the
    repository without an environment connected to Git (Power BI Desktop
    writes it) to deploy across tenants.
    """
    if source.tenant and target.tenant and source.tenant != target.tenant:
        raise SystemExit(
            f"{target.where}: in another tenant than {source.name}, which "
            "is connected to Git and whose IDs a run translates with the "
            f"credentials of {target.name}. Across tenants, deploy from a "
            "repository with no environment connected to Git."
        )


@dataclass(frozen=True)
class Token:
    """An access token of the service principal, and how long it lasts."""

    value: str
    expires_in: int


def fabric_token() -> Token:
    """
    A new access token of the service principal for the Fabric API.

    Asked for at each call, never from a cache, so that a long run hands
    the Rayfin CLI a token that lasts as long as one can.
    """
    tenant = os.environ["FAB_TENANT_ID"]
    response = requests.post(
        TOKEN_URL.format(tenant=tenant),
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["FAB_CLIENT_ID"],
            "client_secret": os.environ["FAB_CLIENT_SECRET"],
            "scope": FABRIC_SCOPE,
        },
        timeout=60,
    )
    if response.status_code != 200:
        error = response.json().get("error_description", response.text)
        raise SystemExit(
            f"Could not get a token for the service principal: {hide(error)}"
        )
    content = response.json()
    token = Token(str(content["access_token"]), int(content["expires_in"]))
    _SECRETS.add(token.value)
    mask(token.value)
    return token


def keep_secret(secret: str) -> None:
    """Have hide() replace a secret, such as one read from .env.<env>."""
    if secret:
        _SECRETS.add(secret)


def console() -> bool:
    """Whether someone at a terminal can answer a question.

    On Windows the null device a process gets for its input when nobody
    can type passes isatty(), and getpass reads the console, not the
    input: asked there, a question waits for ever. Only a real console
    lets GetConsoleMode read its mode.
    """
    try:
        if not sys.stdin.isatty():
            return False
    except (AttributeError, ValueError):
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes
        import msvcrt

        handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        mode = ctypes.c_uint32()
        return bool(
            ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        )
    except (AttributeError, OSError, ValueError):
        return False


def read_secret(prompt: str) -> str:
    """A secret typed without echo, or "" when nobody can type it."""
    if not console():
        return ""
    return getpass.getpass(prompt).strip()


def mask(secret: str) -> None:
    """Ask the pipeline to hide a value in every line of its log."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::add-mask::{secret}", flush=True)
    elif os.environ.get("TF_BUILD") == "True":
        print(f"##vso[task.setsecret]{secret}", flush=True)


def keep_name(identifier: str, name: str) -> None:
    """Have hide() write a name, such as prod, in place of an ID."""
    if identifier:
        _NAMES[identifier.lower()] = name


def hide(text: str) -> str:
    """
    The text without IDs or secrets, fit for a public log.

    An ID given to keep_name() becomes its name; any other, ``<id>``.
    """
    for secret in _SECRETS:
        text = text.replace(secret, "***")
    return _LOGGED_ID.sub(
        lambda found: _NAMES.get(
            found.group(0).replace("\\", "").lower(), "<id>"
        ),
        text,
    )


class PublicLog(logging.Filter):
    """Passes each line of the log of pyfabricops through hide()."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrite the message of the record; keep every record."""
        record.msg = hide(record.getMessage())
        record.args = ()
        return True


def public_log() -> None:
    """
    Have the handlers of the log of pyfabricops write it fit to be public.

    The library logs the workspace it is given, which a run gives by ID.
    Call it after pyfabricops.setup_logging(), which replaces the handlers.
    """
    for handler in logging.getLogger("pyfabricops").handlers:
        handler.addFilter(PublicLog())
