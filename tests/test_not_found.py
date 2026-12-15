"""A name that resolves to nothing makes a function return, not crash.

Every function of ``pyfabricops.core`` and ``pyfabricops.items`` that
turns a name into an ID with a ``resolve_*`` function stops when the name
is not found: it returns None (False for a function that returns a bool)
and calls no API, instead of raising TypeError on ``"/workspaces/" +
None``. The functions are found in the source, so a new one is checked
too.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

import pyfabricops

PACKAGE = Path(pyfabricops.__file__).parent


def _guarded() -> Iterator[tuple[str, str]]:
    """Each function that stops when a resolve_* call finds nothing."""
    for folder in ("core", "items"):
        for path in sorted((PACKAGE / folder).glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for function in tree.body:
                if not isinstance(function, ast.FunctionDef):
                    continue
                if function.name.startswith(("resolve_", "_")):
                    continue
                resolved = {
                    node.targets[0].id
                    for node in ast.walk(function)
                    if isinstance(node, ast.Assign)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id.startswith("resolve_")
                    and isinstance(node.targets[0], ast.Name)
                }
                guards = {
                    node.test.operand.id
                    for node in ast.walk(function)
                    if isinstance(node, ast.If)
                    and isinstance(node.test, ast.UnaryOp)
                    and isinstance(node.test.op, ast.Not)
                    and isinstance(node.test.operand, ast.Name)
                    and isinstance(node.body[0], ast.Return)
                }
                if resolved & guards:
                    yield f"pyfabricops.{folder}.{path.stem}", function.name


GUARDED = sorted(_guarded())


def _arguments(function: Callable[..., Any]) -> dict[str, Any]:
    """A value for each required argument: a name that is not found."""
    values: dict[str, Any] = {}
    for name, parameter in inspect.signature(function).parameters.items():
        if parameter.default is inspect.Parameter.empty and parameter.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            values[name] = "Missing"
    return values


def test_the_guarded_functions_are_found() -> None:
    names = {name for _, name in GUARDED}
    assert {"get_workspace", "add_workspace_role_assignment"} <= names
    assert len(GUARDED) > 150


@pytest.mark.parametrize(
    ("module_name", "name"), GUARDED, ids=[f"{m}.{n}" for m, n in GUARDED]
)
def test_a_name_not_found_returns_without_calling_the_api(
    module_name: str, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = importlib.import_module(module_name)
    api = MagicMock(name="api_request")
    monkeypatch.setattr(module, "api_request", api, raising=False)
    for attribute in dir(module):
        if attribute.startswith("resolve_"):
            monkeypatch.setattr(module, attribute, lambda *a, **k: None)
    function = getattr(module, name)
    annotation = inspect.signature(function).return_annotation

    result = function(**_arguments(function))

    assert result is (False if annotation in (bool, "bool") else None)
    api.assert_not_called()
