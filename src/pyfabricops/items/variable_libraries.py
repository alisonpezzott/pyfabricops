from typing import Any, cast

from pandas import DataFrame

from ..api.api import ApiResult, api_request
from ..core.folders import resolve_folder
from ..core.workspaces import resolve_workspace
from ..utils.decorators import df
from ..utils.exceptions import RequestError, ResourceNotFoundError
from ..utils.logging import get_logger
from ..utils.utils import is_valid_uuid

logger = get_logger(__name__)


@df
def list_variable_libraries(
    workspace: str,
    df: bool | None = True,
) -> DataFrame | list[dict[str, Any]] | None:
    """
    Returns a list of variable libraries in a specified workspace.

    Args:
        workspace (str): The workspace name or ID.
        df (Optional[bool]): If True or not provided, returns a DataFrame with flattened keys.
            If False, returns a list of dictionaries.

    Returns:
        (Union[DataFrame, List[Dict[str, Any]], None]): A list of variable libraries or a DataFrame if df is True.
    """
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        return None
    return api_request(
        endpoint="/workspaces/" + workspace_id + "/VariableLibraries",
        support_pagination=True,
    )


def get_variable_library_id(
    workspace: str, variable_library_name: str
) -> str | None:
    """
    Retrieves the ID of a variable library by its name from the specified workspace.

    Args:
        workspace (str): The workspace name or ID.
        variable_library_name (str): The name of the variable_library.

    Returns:
        (Optional[str]): The ID of the variable_library if found, otherwise None.

    Examples:
        ```python
        get_variable_library_id('123e4567-e89b-12d3-a456-426614174000', 'Variables')
        ```
    """
    libraries = list_variable_libraries(
        workspace=resolve_workspace(workspace), df=False
    )
    for library in libraries:
        if library.get("displayName") == variable_library_name:
            return library.get("id")
    return None


def resolve_variable_library(
    workspace: str,
    variable_library: str,
) -> str | None:
    if is_valid_uuid(variable_library):
        return variable_library
    else:
        return get_variable_library_id(workspace, variable_library)


@df
def get_variable_library(
    workspace: str, variable_library: str, *, df: bool | None = True
) -> DataFrame | dict[str, Any] | None:
    """
    Retrieves a variable_library by its name or ID from the specified workspace.

    Args:
        workspace (str): The workspace name or ID.
        variable_library (str): The ID or name of the variable_library.
        df (Optional[bool]): If True or not provided, returns a DataFrame with flattened keys.
            If False, returns a list of dictionaries.

    Returns:
        (Union[DataFrame, Dict[str, Any], None]): The variable_library details if found. If `df=True`, returns a DataFrame with flattened keys.

    Examples:
        ```python
        get_variable_library('123e4567-e89b-12d3-a456-426614174000', '123e4567-e89b-12d3-a456-426614174000')
        ```
    """
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        return None
    variable_library_id = resolve_variable_library(workspace, variable_library)
    if not variable_library_id:
        return None
    return api_request(
        endpoint="/workspaces/"
        + workspace_id
        + "/VariableLibraries/"
        + variable_library_id,
    )


@df
def create_variable_library(
    workspace: str,
    display_name: str,
    item_definition: dict[str, Any],
    *,
    description: str | None = None,
    folder: str | None = None,
    df: bool | None = True,
) -> DataFrame | dict[str, Any] | None:
    """
    Creates a new variable library in the specified workspace.

    Args:
        workspace (str): The workspace name or ID.
        display_name (str): The display name of the variable library.
        item_definition (Dict[str, Any]): The definition of the variable library.
        description (Optional[str]): A description for the variable library.
        folder (Optional[str]): The ID of the folder to create the variable library in.
        df (Optional[bool]): If True or not provided, returns a DataFrame with flattened keys.
            If False, returns a list of dictionaries.

    Returns:
        (Union[DataFrame, Dict[str, Any], None]): The created variable library details.

    Examples:
        ```python
        create_variable_library(
            workspace_id='123e4567-e89b-12d3-a456-426614174000',
            display_name='vl_variables',
            item_definition= {}, # Definition dict of the variable library
            description='A variable library for CI/CD implementation',
            folder_id='456e7890-e12b-34d5-a678-9012345678901',
        )
        ```
    """
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        return None

    payload = {"displayName": display_name, "definition": item_definition}

    if description:
        payload["description"] = description

    if folder:
        folder_id = resolve_folder(workspace_id, folder)
        if folder_id:
            payload["folderId"] = folder_id

    return api_request(
        endpoint="/workspaces/" + workspace_id + "/VariableLibraries",
        method="post",
        payload=payload,
        support_lro=True,
    )


@df
def update_variable_library(
    workspace: str,
    variable_library: str,
    *,
    display_name: str | None = None,
    description: str | None = None,
    df: bool | None = False,
) -> DataFrame | dict[str, Any] | None:
    """
    Updates the properties of the specified variable_library.

    Args:
        workspace (str): The workspace name or ID.
        variable_library (str): The name or ID of the variable library to update.
        display_name (str, optional): The new display name for the variable_library.
        description (str, optional): The new description for the variable_library.
        df (Optional[bool]): If True or not provided, returns a DataFrame with flattened keys.
            If False, returns a list of dictionaries.

    Returns:
        (Union[DataFrame, Dict[str, Any], None]): The updated variable_library details if successful, otherwise None.

    Examples:
        ```python
        update_variable_library(
            workspace_id='123e4567-e89b-12d3-a456-426614174000',
            report_id='456e7890-e12b-34d5-a678-9012345678901',
            display_name='UpdatedDisplayName',
            description='Updated description'
        )
        ```
    """
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        return None
    variable_library_id = resolve_variable_library(workspace, variable_library)
    if not variable_library_id:
        return None

    payload = {}

    if display_name:
        payload["displayName"] = display_name

    if description:
        payload["description"] = description

    return api_request(
        endpoint="/workspaces/"
        + workspace_id
        + "/VariableLibraries/"
        + variable_library_id,
        method="patch",
        payload=payload,
    )


def delete_variable_library(workspace: str, variable_library: str) -> None:
    """
    Delete a variable library from the specified workspace.

    Args:
        workspace (str): The workspace name or ID.
        variable_library (str): The name or ID of the variable library to delete.

    Returns:
        None

    Examples:
        ```python
        delete_variable_library('123e4567-e89b-12d3-a456-426614174000', '456e7890-e12b-34d5-a678-9012345678901')
        ```
    """
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        return None
    variable_library_id = resolve_variable_library(workspace, variable_library)
    if not variable_library_id:
        return None

    return api_request(
        endpoint="/workspaces/"
        + workspace_id
        + "/VariableLibraries/"
        + variable_library_id,
        method="delete",
    )


def get_variable_library_definition(
    workspace: str, variable_library: str
) -> dict[str, Any] | None:
    """
    Retrieves the definition of a variable library by its name or ID from the specified workspace.

    Args:
        workspace (str): The workspace name or ID.
        variable_library (str): The name or ID of the variable library.

    Returns:
        ( Union[Dict[str, Any], None]): The variable library definition if found, otherwise None.

    Examples:
        ```python
        get_variable_library_definition(
            workspace_id='123e4567-e89b-12d3-a456-426614174000',
            variable_library_id='456e7890-e12b-34d5-a678-9012345678901',
        )
        ```
    """
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        return None

    variable_library_id = resolve_variable_library(workspace, variable_library)
    if not variable_library_id:
        return None

    return api_request(
        endpoint="/workspaces/"
        + workspace_id
        + "/VariableLibraries/"
        + variable_library_id
        + "/getDefinition",
        method="post",
        support_lro=True,
    )


@df
def update_variable_library_definition(
    workspace: str,
    variable_library: str,
    item_definition: dict[str, Any],
    *,
    df: bool | None = True,
) -> dict[str, Any] | None:
    """
    Updates the definition of an existing variable_library in the specified workspace.
    If the variable_library does not exist, it returns None.

    Args:
        workspace (str): The workspace name or ID.
        variable_library (str): The name or ID of the variable library to update.
        item_definition (Dict[str, Any]): The new definition for the variable library.
        df (Optional[bool]): If True or not provided, returns a DataFrame with flattened keys.
            If False, returns a list of dictionaries.

    Returns:
        (Union[Dict[str, Any], None]): The updated variable library details if successful, otherwise None.

    Examples:
        ```python
        update_variable_library(
            workspace_id='123e4567-e89b-12d3-a456-426614174000',
            variable_library_id='456e7890-e12b-34d5-a678-9012345678901',
            item_definition={...} # New definition dict of the semantic model
        )
        ```
    """
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        return None
    resolve_variable_library(workspace, variable_library)
    params = {"updateMetadata": True}
    payload = {"definition": item_definition}
    return api_request(
        endpoint="/workspaces/"
        + workspace_id
        + "/VariableLibraries/"
        + variable_library
        + "/updateDefinition",
        method="post",
        payload=payload,
        params=params,
        support_lro=True,
    )


def _variable_library_endpoint(workspace: str, variable_library: str) -> str:
    """The endpoint of a variable library, given by name or ID."""
    workspace_id = resolve_workspace(workspace)
    if not workspace_id:
        raise ResourceNotFoundError(f"Workspace '{workspace}' not found.")
    variable_library_id = resolve_variable_library(
        workspace_id, variable_library
    )
    if not variable_library_id:
        raise ResourceNotFoundError(
            f"Variable library '{variable_library}' not found in workspace "
            f"'{workspace}'."
        )
    return (
        f"/workspaces/{workspace_id}/VariableLibraries/{variable_library_id}"
    )


def _read_active_value_set(endpoint: str) -> str | None:
    """The active value set at the endpoint of a variable library."""
    result = cast(ApiResult, api_request(endpoint, return_result=True))
    if not result.success:
        raise RequestError(
            f"Could not read the variable library at {endpoint}: "
            f"{result.error}"
        )
    properties = (result.data or {}).get("properties") or {}
    value = properties.get("activeValueSetName")
    return str(value) if value else None


def get_active_value_set(workspace: str, variable_library: str) -> str | None:
    """
    Returns the active value set of a variable library.

    The active value set is no part of the definition of the library, so a
    deployment of its definition neither sets nor changes it.

    Args:
        workspace (str): The workspace name or ID.
        variable_library (str): The name or ID of the variable library.

    Returns:
        (str | None): The name of the active value set, or None when the
            library is on its default values.

    Raises:
        ResourceNotFoundError: If the workspace or the variable library is
            not found.
        RequestError: If the variable library cannot be read.

    Examples:
        ```python
        get_active_value_set('Sales-PRD', 'variables')
        ```
    """
    return _read_active_value_set(
        _variable_library_endpoint(workspace, variable_library)
    )


def set_active_value_set(
    workspace: str, variable_library: str, value_set: str
) -> str | None:
    """
    Makes a value set the active one of a variable library, and reads it back.

    Nothing is sent when the value set is active already. The Fabric API
    documents no way back to the default values, so a value set must be
    named.

    Args:
        workspace (str): The workspace name or ID.
        variable_library (str): The name or ID of the variable library.
        value_set (str): The name of the value set, as the library defines
            it.

    Returns:
        (str | None): The active value set read back after the change, which
            the caller compares with ``value_set``; None when the library is
            on its default values.

    Raises:
        ResourceNotFoundError: If the workspace or the variable library is
            not found.
        RequestError: If the variable library cannot be read, or the value
            set cannot be made active, such as one the library lacks.

    Examples:
        ```python
        set_active_value_set('Sales-PRD', 'variables', 'Production')
        ```
    """
    endpoint = _variable_library_endpoint(workspace, variable_library)
    if _read_active_value_set(endpoint) == value_set:
        return value_set
    changed = cast(
        ApiResult,
        api_request(
            endpoint,
            method="patch",
            payload={"properties": {"activeValueSetName": value_set}},
            return_result=True,
        ),
    )
    if not changed.success:
        raise RequestError(
            f"Could not make '{value_set}' the active value set of "
            f"'{variable_library}': {changed.error}"
        )
    active = _read_active_value_set(endpoint)
    if active == value_set:
        logger.success(
            f"'{value_set}' is the active value set of '{variable_library}'."
        )
    else:
        logger.warning(
            f"The active value set of '{variable_library}' is '{active}', "
            f"not '{value_set}'."
        )
    return active
