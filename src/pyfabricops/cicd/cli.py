"""The ``pyfabricops`` command.

Each subcommand is the ``main`` of a module of ``pyfabricops.cicd``, which
reads the rest of the command line itself::

    pyfabricops deploy --environment prod --plan
    pyfabricops --root path/to/repo resolve --branch main
"""

from __future__ import annotations

import argparse
import importlib
from collections.abc import Sequence

from .._version import __version__
from ..utils.exceptions import AuthenticationError
from .config import set_root
from .credentials import token_failure

# The module of each subcommand, and what it does.
COMMANDS: dict[str, tuple[str, str]] = {
    "cicd-init": (
        "scaffold",
        "write environments.yml and the pipelines of a repository",
    ),
    "cicd-check": (
        "check",
        "check the repository and the access to each environment",
    ),
    "deploy": (
        "workspace",
        "deploy the items of fabric-workspace/ to an environment",
    ),
    "deploy-app": (
        "apps",
        "deploy the Fabric Apps of apps/ to an environment",
    ),
    "resolve": (
        "resolve",
        "tell a pipeline run what to deploy, and to which environments",
    ),
    "snapshot": (
        "snapshot",
        "record the IDs of the workspace connected to Git, for the "
        "environments of another tenant",
    ),
    "environments": (
        "config",
        "list or check the environments of environments.yml",
    ),
    "export-apps": (
        "export_apps",
        "write the Fabric Apps of the workspace connected to Git into the "
        "repository",
    ),
    "git-connect": (
        "git_connect",
        "connect the workspace connected to Git to the repository, with the "
        "service principal",
    ),
    "git-credentials": (
        "git_credentials",
        "give the service principal Git credentials on the workspace "
        "connected to Git",
    ),
}


def _parser() -> argparse.ArgumentParser:
    """The parser of the command, up to the name of the subcommand."""
    listed = "\n".join(
        f"  {name:<16} {about}" for name, (_, about) in COMMANDS.items()
    )
    parser = argparse.ArgumentParser(
        prog="pyfabricops",
        description="CI/CD of Fabric items and Fabric Apps.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"commands:\n{listed}\n\n"
        "Run pyfabricops <command> --help for the options of each one.",
    )
    parser.add_argument(
        "--version", action="version", version=f"pyfabricops {__version__}"
    )
    parser.add_argument(
        "--root",
        help="The root of the repository. Default: the nearest folder, from "
        "the current one up, that holds environments.yml.",
    )
    parser.add_argument("command", choices=sorted(COMMANDS), metavar="command")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run a subcommand of the ``pyfabricops`` command.

    Args:
        argv: The command line without the program name. Default: the one
            of the process.

    Returns:
        The exit code of the subcommand: 0 when all went well.
    """
    args = _parser().parse_args(argv)
    if args.root:
        set_root(args.root)
    module_name, _ = COMMANDS[args.command]
    module = importlib.import_module(f"{__package__}.{module_name}")
    try:
        code: int = module.main(args.args, prog=f"pyfabricops {args.command}")
    except AuthenticationError as error:
        # A refused secret is told in a line, not a traceback that names
        # the application.
        raise SystemExit(token_failure(error)) from None
    return code
