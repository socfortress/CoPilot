import os
import re
import shutil
import tempfile
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Dict
from typing import List
from typing import Optional
from typing import Union

import httpx
from fastapi import HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.velociraptor.schema.artifacts import ArtifactParametersResponse
from app.connectors.velociraptor.schema.artifacts import ArtifactReccomendationRequest
from app.connectors.velociraptor.schema.artifacts import ArtifactReccomendationResponse
from app.connectors.velociraptor.schema.artifacts import Artifacts
from app.connectors.velociraptor.schema.artifacts import ArtifactsResponse
from app.connectors.velociraptor.schema.artifacts import CollectArtifactBody
from app.connectors.velociraptor.schema.artifacts import CollectArtifactResponse
from app.connectors.velociraptor.schema.artifacts import CollectFileBody
from app.connectors.velociraptor.schema.artifacts import ParameterKeyValue
from app.connectors.velociraptor.schema.artifacts import QuarantineBody
from app.connectors.velociraptor.schema.artifacts import QuarantineResponse
from app.connectors.velociraptor.schema.artifacts import RunCommandBody
from app.connectors.velociraptor.schema.artifacts import RunCommandResponse
from app.connectors.velociraptor.utils.universal import UniversalService
from app.connectors.velociraptor.utils.validation import validate_artifact_name
from app.connectors.velociraptor.utils.validation import (
    validate_artifact_parameter_name,
)
from app.connectors.velociraptor.utils.validation import validate_client_id
from app.connectors.velociraptor.utils.validation import validate_flow_id
from app.connectors.velociraptor.utils.validation import validate_org_id
from app.connectors.velociraptor.utils.validation import vql_string_literal_value


def create_query(query: str) -> str:
    """
    Create a query string.

    Args:
        query (str): The query to be executed.

    Returns:
        str: The created query string.
    """
    return query


# Every collection is launched from a constant template: the org, client, artifact and every
# user-supplied value travel as query variables (VQLCollectorArgs.env, see
# UniversalService.execute_query) and are referenced by name, so none of them is ever part of
# the query text (GHSA-5542-j2fc-gqjm). `collect_client(env=...)` applies the dict to every
# listed artifact, exactly as `spec=dict(`<artifact>`=dict(...))` did (vql/server/flows/create.go).
VQL_COLLECT = "SELECT collect_client(org_id=OrgId, client_id=ClientId, artifacts=[ArtifactName]{limits}) AS Flow FROM scope()"
VQL_COLLECT_WITH_ENV = (
    "SELECT collect_client(org_id=OrgId, client_id=ClientId, artifacts=[ArtifactName], env=dict({env}){limits}) AS Flow FROM scope()"
)


@dataclass(frozen=True)
class FlowLimits:
    """Resource limits a started collection runs under on the endpoint: ``collect_client``'s
    ``timeout`` (seconds), ``cpu_limit`` (percent of one CPU), ``max_rows`` and ``max_bytes`` (bytes
    uploaded) arguments (https://docs.velociraptor.app/vql_reference/server/collect_client/). The
    start route for investigations (talon-analyst EA-4b) sets them; ``/collect`` doesn't."""

    timeout: int
    cpu_limit: int
    max_rows: int
    max_bytes: int

    def vql(self) -> str:
        """The arguments as written into the template: numbers CoPilot formats from its own typed
        settings (``int``), never request text, so nothing a caller sends reaches the query."""
        return (
            f", timeout={int(self.timeout)}, cpu_limit={float(int(self.cpu_limit))!r}, "
            f"max_rows={int(self.max_rows)}, max_bytes={int(self.max_bytes)}"
        )


VQL_RUN_COMMAND = (
    "SELECT collect_client(org_id=OrgId, client_id=ClientId, urgent=true, artifacts=[ArtifactName], "
    "env=dict(Command=Command)) AS Flow FROM scope()"
)
VQL_COLLECT_FILE = (
    "SELECT collect_client(org_id=OrgId, client_id=ClientId, artifacts=[ArtifactName], "
    "env=dict(collectionSpec=CollectionSpec, Root=Root{pins}){limits}) AS Flow FROM scope()"
)
#: The parameters a single-file collection for Talon (talon-analyst plan AP-6f, SPEC D107) is sent
#: with besides its spec and root, by the query variable each value travels in: the names are
#: CoPilot's constants, written into ``VQL_COLLECT_FILE``'s ``{pins}`` slot; the values are variables.
#: The manual file route sends none of them.
FILE_PIN_VARIABLES = {"Accessor": "PinAccessor", "MaxFileSize": "PinMaxFileSize", "UPLOAD_IS_RESUMABLE": "PinUploadIsResumable"}
VQL_QUARANTINE = "SELECT collect_client(org_id=OrgId, client_id=ClientId, artifacts=[ArtifactName], env=dict()) AS Flow FROM scope()"
VQL_REMOVE_QUARANTINE = (
    "SELECT collect_client(org_id=OrgId, client_id=ClientId, artifacts=[ArtifactName], env=dict(RemovePolicy='Y')) AS Flow FROM scope()"
)


def collection_env(org_id: str, client_id: str, artifact_name: str, **values: str) -> Dict[str, str]:
    """The query variables of a collect_client template: the target plus any extra values."""
    return {"OrgId": org_id, "ClientId": client_id, "ArtifactName": artifact_name, **values}


def extract_flow_id(flow: dict) -> Optional[str]:
    """The flow id from a collect_client result row (the `Flow` column, else any dict carrying one)."""
    results = flow.get("results") or []
    if not results:
        return None
    row = results[0]
    candidates = [row.get("Flow")] + [value for key, value in row.items() if key != "Flow"]
    for value in candidates:
        if isinstance(value, dict) and value.get("flow_id"):
            return value["flow_id"]
    return None


def requested_artifact_parameters(
    parameters: Optional[Dict[str, Union[str, List[ParameterKeyValue]]]],
) -> Optional[Dict[str, str]]:
    """The ``{name: value}`` artifact parameters a /collect body asks for, or None for none.

    Two shapes are accepted, as before: ``{"env": [{"key": ..., "value": ...}, ...]}``
    (what the frontend and Copilot Actions send) or a plain ``{name: value}`` dict whose
    string values are the parameters. An ``env`` list -- even an empty one -- returns a
    dict, so the collection still passes ``env=dict()``.
    """
    if not parameters:
        return None
    if "env" in parameters and isinstance(parameters["env"], list):
        requested = {}
        for item in parameters["env"]:
            if isinstance(item, ParameterKeyValue):
                requested[item.key] = item.value
            elif isinstance(item, dict) and "key" in item:
                requested[item["key"]] = item.get("value", "")
        return requested
    requested = {name: value for name, value in parameters.items() if isinstance(value, str)}
    return requested or None


async def declared_artifact_parameter_names(artifact_name: str, org_id: str = "root") -> set:
    """The parameter names the artifact itself declares, read from Velociraptor in `org_id`."""
    artifact_response = await get_artifact_by_name(artifact_name, org_id)
    if not artifact_response.artifacts:
        raise HTTPException(status_code=404, detail=f"Artifact {artifact_name} not found")
    return {param.name for param in (artifact_response.artifacts[0].parameters or [])}


def build_parameter_env(requested: Dict[str, str], declared: set, artifact_name: str, drop_undeclared: bool = False, literal: bool = False):
    """The ``env=dict(...)`` body and query variables for the requested artifact parameters.

    A name is only written into the query (as a backtick-quoted identifier, since VQL's
    ``dict()`` takes literal names) when the artifact declares it and it passes
    `validate_artifact_parameter_name`. A name the artifact does not declare is refused with a
    400, or -- with `drop_undeclared`, for the admin/responder CoPilot Actions path -- left
    out with a warning, as Velociraptor itself ignored it before; it never reaches the query.
    Each value goes into its own variable, ``Param<n>``, and is never part of the query text.
    With `literal` (an approved Talon v2 collection, whose values are the text the approver
    read) each value is passed as it is, without the VQL unescaping kept for the manual routes.
    """
    parts = []
    env = {}
    undeclared = [name for name in requested if name not in declared]
    if undeclared and not drop_undeclared:
        valid = ", ".join(sorted(declared)) or "none"
        raise HTTPException(
            status_code=400,
            detail=f"Parameter '{undeclared[0]}' is not valid for artifact {artifact_name}. Valid parameters: {valid}",
        )
    if undeclared:
        logger.warning(f"Dropping parameters {undeclared!r} that artifact {artifact_name} does not declare")
    requested = {name: value for name, value in requested.items() if name in declared}
    for index, (name, value) in enumerate(requested.items()):
        validate_artifact_parameter_name(name)
        if not isinstance(value, str):
            raise HTTPException(status_code=400, detail=f"Parameter '{name}' must be a string")
        variable = f"Param{index}"
        parts.append(f"`{name}`={variable}")
        # The value used to be written between single quotes, so keep its VQL escapes meaning
        # what they meant (see vql_string_literal_value).
        env[variable] = value if literal else vql_string_literal_value(value)
    return ", ".join(parts), env


async def get_artifacts() -> ArtifactsResponse:
    """
    Get all artifacts from Velociraptor.

    Returns:
        ArtifactsResponse: A dictionary containing the artifacts.
    """
    logger.info("Fetching artifacts from Velociraptor")
    velociraptor_service = await UniversalService.create("Velociraptor")
    query = create_query("SELECT name,description,parameters FROM artifact_definitions()")
    all_artifacts = await velociraptor_service.execute_query_async(query)
    try:
        if all_artifacts["success"]:
            artifacts = [Artifacts(**artifact) for artifact in all_artifacts["results"]]
            return ArtifactsResponse(
                success=True,
                message="All artifacts retrieved",
                artifacts=artifacts,
            )
        else:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to get all artifacts: {all_artifacts['message']}",
            )
    except Exception as err:
        logger.error(f"Failed to get all artifacts: {err}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get all artifacts: {err}",
        )


async def get_artifact_by_name(artifact_name: str, org_id: str = "root") -> ArtifactsResponse:
    """
    Get a specific artifact by name from Velociraptor.

    Args:
        artifact_name (str): The name of the artifact to retrieve.
        org_id (str): The Velociraptor org to read the definition from.

    Returns:
        ArtifactsResponse: A response containing the specific artifact.
    """
    logger.info(f"Fetching artifact '{artifact_name}' from Velociraptor")
    validate_artifact_name(artifact_name)
    velociraptor_service = await UniversalService.create("Velociraptor")

    # Query for a specific artifact by name
    query = create_query("SELECT name,description,parameters FROM artifact_definitions() WHERE name = ArtifactName")
    artifact_result = await velociraptor_service.execute_query_async(query, org_id=org_id, env={"ArtifactName": artifact_name})

    try:
        if artifact_result["success"]:
            if artifact_result["results"]:
                artifacts = [Artifacts(**artifact) for artifact in artifact_result["results"]]
                return ArtifactsResponse(
                    success=True,
                    message=f"Artifact '{artifact_name}' retrieved successfully",
                    artifacts=artifacts,
                )
            else:
                return ArtifactsResponse(
                    success=True,
                    message=f"Artifact '{artifact_name}' not found",
                    artifacts=[],
                )
        else:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to get artifact '{artifact_name}': {artifact_result['message']}",
            )
    except Exception as err:
        logger.error(f"Failed to get artifact '{artifact_name}': {err}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get artifact '{artifact_name}': {err}",
        )


async def get_artifact_policy_definitions(artifact_name: str, org_id: str) -> List[dict]:
    """The artifact's definition and every dependency's, as the host's org resolves them.

    `deps=true` makes Velociraptor resolve the dependencies with its own VQL parser
    (launcher.GetDependentArtifacts), the set the client would receive. Read from `org_id`, the
    host's org, where the collection will run. See `collection_policy`.
    """
    validate_artifact_name(artifact_name)
    velociraptor_service = await UniversalService.create("Velociraptor")
    query = create_query(
        "SELECT name, compiled_in, built_in, parameters, required_permissions, implied_permissions, imports, tools, "
        "export, precondition, sources FROM artifact_definitions(names=[ArtifactName], deps=true)",
    )
    result = await velociraptor_service.execute_query_async(query, org_id=org_id, env={"ArtifactName": artifact_name})
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=f"Failed to get artifact '{artifact_name}': {result.get('message')}")
    return [row for row in (result.get("results") or []) if isinstance(row, dict)]


async def validate_artifact_parameters(
    artifact_name: str,
    provided_parameters: Optional[Dict[str, Union[str, List[ParameterKeyValue]]]],
    org_id: str = "root",
) -> None:
    """
    Validates that the provided parameters match the artifact's expected parameters.

    Args:
        artifact_name (str): The name of the artifact to validate against.
        provided_parameters (Optional[Dict]): The parameters provided in the request.

    Raises:
        HTTPException: If any provided parameter is not valid for the artifact.
    """
    if not provided_parameters:
        return  # No parameters to validate

    # Fetch the artifact details from the org the collection runs in
    artifact_response = await get_artifact_by_name(artifact_name, org_id)

    if not artifact_response.artifacts or len(artifact_response.artifacts) == 0:
        raise HTTPException(
            status_code=404,
            detail=f"Artifact {artifact_name} not found",
        )

    artifact = artifact_response.artifacts[0]

    # If the artifact has no parameters defined, reject any provided parameters
    if not artifact.parameters:
        raise HTTPException(
            status_code=400,
            detail=f"Artifact {artifact_name} does not accept any parameters",
        )

    # Get valid parameter names from the artifact
    valid_param_names = {param.name for param in artifact.parameters}

    logger.info(f"Valid parameters for artifact {artifact_name}: {valid_param_names}")
    # The names only: a value can be anything a caller typed (never logged).
    logger.info(f"Provided parameters for artifact {artifact_name}: {sorted(requested_artifact_parameters(provided_parameters) or {})}")

    # Check if provided parameters are valid
    # Handle both direct key-value pairs and the 'env' list format
    if isinstance(provided_parameters, dict):
        if "env" in provided_parameters and isinstance(provided_parameters["env"], list):
            # Handle env list format
            for param_pair in provided_parameters["env"]:
                # Check if it's a ParameterKeyValue model or a dict
                if isinstance(param_pair, ParameterKeyValue):
                    param_name = param_pair.key
                elif isinstance(param_pair, dict) and "key" in param_pair:
                    param_name = param_pair["key"]
                else:
                    continue

                if param_name not in valid_param_names:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Parameter '{param_name}' is not valid for artifact {artifact_name}. Valid parameters: {', '.join(sorted(valid_param_names))}",
                    )
        else:
            # Handle direct key-value format
            for param_name in provided_parameters.keys():
                if param_name not in valid_param_names:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Parameter '{param_name}' is not valid for artifact {artifact_name}. Valid parameters: {', '.join(sorted(valid_param_names))}",
                    )

    logger.info(f"All provided parameters are valid for artifact {artifact_name}")


async def get_artifact_parameters_by_prefix_service(
    artifact_name: str,
    parameter_prefix: str,
) -> ArtifactParametersResponse:
    """
    Get parameters from a specific artifact that match a given prefix.

    Args:
        artifact_name (str): The name of the artifact to retrieve parameters from.
        parameter_prefix (str): The prefix to filter parameters by.

    Returns:
        ArtifactParametersResponse: A response containing matching parameters.
    """
    logger.info(f"Fetching parameters with prefix '{parameter_prefix}' from artifact '{artifact_name}'")

    try:
        # First, get the artifact with its parameters
        artifact_response = await get_artifact_by_name(artifact_name)

        if not artifact_response.success or not artifact_response.artifacts:
            return ArtifactParametersResponse(
                success=False,
                message=f"Artifact '{artifact_name}' not found",
                artifact_name=artifact_name,
                parameter_prefix=parameter_prefix,
                matching_parameters=[],
                total_matches=0,
            )

        artifact = artifact_response.artifacts[0]

        # Filter parameters by prefix
        matching_parameters = []
        if artifact.parameters:
            for param in artifact.parameters:
                if param.name.startswith(parameter_prefix):
                    matching_parameters.append(param)

        # Sort the matching parameters for consistent ordering
        matching_parameters.sort(key=lambda x: x.name)

        total_matches = len(matching_parameters)

        if total_matches == 0:
            message = f"No parameters found matching prefix '{parameter_prefix}' in artifact '{artifact_name}'"
        elif total_matches == 1:
            message = f"Found 1 parameter matching prefix '{parameter_prefix}' in artifact '{artifact_name}'"
        else:
            message = f"Found {total_matches} parameters matching prefix '{parameter_prefix}' in artifact '{artifact_name}'"

        logger.info(message)

        return ArtifactParametersResponse(
            success=True,
            message=message,
            artifact_name=artifact_name,
            parameter_prefix=parameter_prefix,
            matching_parameters=matching_parameters,
            total_matches=total_matches,
        )

    except Exception as err:
        error_message = f"Failed to get parameters with prefix '{parameter_prefix}' from artifact '{artifact_name}': {err}"
        logger.error(error_message)
        raise HTTPException(
            status_code=500,
            detail=error_message,
        )


def started_flow_id(flow: dict) -> str:
    """The flow id a ``collect_client`` query started, validated (``F.`` and alphanumerics), or a
    500 when the answer carries no usable one."""
    flow_id = extract_flow_id(flow)
    try:
        return validate_flow_id(flow_id)
    except HTTPException:
        # Not the row itself: a started flow echoes its request, parameter values included.
        logger.error("Could not find a usable flow_id in the collection's results")
        raise HTTPException(status_code=500, detail="Failed to extract flow ID from results") from None


async def start_artifact_collection(
    collect_artifact_body: CollectArtifactBody,
    drop_undeclared_parameters: bool = False,
    velociraptor_service: Optional[UniversalService] = None,
    literal_values: bool = False,
    limits: Optional[FlowLimits] = None,
) -> str:
    """Start an artifact collection on a client and return its flow id, without waiting for it.

    The caller has checked the host, the artifact and its parameter names (``/collect``'s
    checks, ``routes.artifacts.start_collection_as``). The org, client, artifact and every
    parameter value are query variables of a constant template (GHSA-5542-j2fc-gqjm).
    `literal_values`: the values are passed as written (``build_parameter_env``). `limits`: the
    flow's resource limits on the endpoint (``FlowLimits``). Nothing here logs a parameter value or
    the started flow (which echoes its request): only the artifact, the client, the org and the id.
    """
    # Validate the identifier fields (GHSA-5542-j2fc-gqjm). They and every parameter value are
    # passed as query variables; parameter names are checked against the artifact below.
    validate_org_id(collect_artifact_body.velociraptor_org)
    validate_client_id(collect_artifact_body.velociraptor_id)
    validate_artifact_name(collect_artifact_body.artifact_name)
    target = (
        f"{collect_artifact_body.artifact_name} on {collect_artifact_body.velociraptor_id} "
        f"(org {collect_artifact_body.velociraptor_org})"
    )
    try:
        velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
        env = collection_env(
            collect_artifact_body.velociraptor_org,
            collect_artifact_body.velociraptor_id,
            collect_artifact_body.artifact_name,
        )
        requested = requested_artifact_parameters(getattr(collect_artifact_body, "parameters", None))
        limits_vql = limits.vql() if limits is not None else ""
        if requested is None:
            query = create_query(VQL_COLLECT.format(limits=limits_vql))
        else:
            declared = (
                await declared_artifact_parameter_names(collect_artifact_body.artifact_name, collect_artifact_body.velociraptor_org)
                if requested
                else set()
            )
            env_body, parameter_env = build_parameter_env(
                requested,
                declared,
                collect_artifact_body.artifact_name,
                drop_undeclared=drop_undeclared_parameters,
                literal=literal_values,
            )
            query = create_query(VQL_COLLECT_WITH_ENV.format(env=env_body, limits=limits_vql))
            env.update(parameter_env)

        logger.info(f"Running artifact collection with query: {query}")
        flow = await velociraptor_service.execute_query_async(query, org_id=collect_artifact_body.velociraptor_org, env=env)

        # Check if results are available
        if not flow.get("results") or len(flow["results"]) == 0:
            logger.error("No results returned from query execution")
            raise HTTPException(
                status_code=500,
                detail="Query execution did not return any results",
            )
        flow_id = started_flow_id(flow)
        logger.info(f"Started flow {flow_id} for {target}")
        return flow_id
    except HTTPException as he:  # Catch HTTPException separately to propagate the original message
        logger.error(f"HTTPException while starting artifact collection for {target}: {he.detail}")
        raise he
    except Exception as err:
        # The error's class, never its text or the body: either can carry the parameter values.
        logger.error(f"Failed to run artifact collection for {target}: {type(err).__name__}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to run artifact collection for {target}",
        )


async def _agent_for_client(session: AsyncSession, velociraptor_id: str, hostname: str):
    """The agent with the client a collection ran on; where several carry it, the one with the host name
    the collection was asked for."""
    from sqlalchemy import select

    from app.db.universal_models import Agents

    result = await session.execute(
        select(Agents).where(Agents.velociraptor_id == velociraptor_id).order_by(Agents.hostname != hostname, Agents.id),
    )
    agent = result.scalars().first()
    if not agent:
        raise HTTPException(
            status_code=404,
            detail=f"Agent with velociraptor_id {velociraptor_id} not found",
        )
    return agent


async def finish_artifact_collection(
    collect_artifact_body: CollectArtifactBody,
    flow_id: str,
    session: AsyncSession,
    velociraptor_service: Optional[UniversalService] = None,
    agent=None,
) -> CollectArtifactResponse:
    """Wait for a started collection, read its results and upload the flow's files to MinIO:
    what ``/collect`` answers after ``start_artifact_collection``."""
    from app.agents.services.agent_rows import file_owner
    from app.db.universal_models import AgentDataStore

    try:
        velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
        if agent is None:
            agent = await _agent_for_client(session, collect_artifact_body.velociraptor_id, collect_artifact_body.hostname)
        owner = file_owner(agent)

        completed = await velociraptor_service.watch_flow_completion_async(
            flow_id,
            org_id=collect_artifact_body.velociraptor_org,
            client_id=collect_artifact_body.velociraptor_id,
        )
        logger.info(f"Successfully watched flow completion on {completed}")

        # Only read collection results if data_store_only is False
        results = None
        if not collect_artifact_body.data_store_only:
            results = await velociraptor_service.read_collection_results_async(
                client_id=collect_artifact_body.velociraptor_id,
                flow_id=flow_id,
                org_id=collect_artifact_body.velociraptor_org,
                artifact=collect_artifact_body.artifact_name,
            )
            logger.info(f"Successfully read collection results on {results}")

        # Fetch the collected file from filestore and upload to MinIO
        file_data = None
        try:
            logger.info("Fetching collected file from filestore and uploading to MinIO")
            file_data = await fetch_file_from_filestore(
                client_id=collect_artifact_body.velociraptor_id,
                flow_id=flow_id,
                org_id=collect_artifact_body.velociraptor_org,
                agent_id=owner["agent_id"],
            )

            # Save metadata to database if file upload was successful
            if file_data.get("success"):
                agent_data_store = AgentDataStore(
                    **owner,
                    velociraptor_id=collect_artifact_body.velociraptor_id,
                    artifact_name=collect_artifact_body.artifact_name,
                    flow_id=flow_id,
                    bucket_name=file_data["bucket_name"],
                    object_key=file_data["object_key"],
                    file_name=file_data["file_name"],
                    content_type=file_data.get("content_type", "application/zip"),
                    file_size=file_data["file_size"],
                    file_hash=file_data["file_hash"],
                    collection_time=datetime.utcnow(),
                    status="completed",
                )
                session.add(agent_data_store)
                await session.commit()
                await session.refresh(agent_data_store)

                logger.info(f"Saved artifact metadata to database with ID {agent_data_store.id}")
        except Exception as file_err:
            logger.warning(f"Failed to upload file to MinIO, but artifact collection succeeded: {file_err}")
            # Continue execution even if file upload fails

        # Build response based on data_store_only flag
        if collect_artifact_body.data_store_only:
            return CollectArtifactResponse(
                success=True,
                message="Artifact collected and stored successfully. Results not retrieved.",
                results=None,
                file_info=file_data if file_data and file_data.get("success") else None,
            )
        else:
            return CollectArtifactResponse(
                success=results["success"],
                message=results["message"],
                results=results["results"],
                file_info=file_data if file_data and file_data.get("success") else None,
            )
    except HTTPException as he:  # Catch HTTPException separately to propagate the original message
        logger.error(
            f"HTTPException while running artifact collection on {collect_artifact_body}: {he.detail}",
        )
        raise he
    except Exception as err:
        logger.error(
            f"Failed to run artifact collection on {collect_artifact_body}: {err}",
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to run artifact collection on {collect_artifact_body}: {err}",
        )


async def run_artifact_collection(
    collect_artifact_body: CollectArtifactBody,
    session: AsyncSession,
    drop_undeclared_parameters: bool = False,
) -> CollectArtifactResponse:
    """
    Run an artifact collection on a client with optional parameters and upload results to MinIO:
    ``start_artifact_collection``, then ``finish_artifact_collection`` (the wait, the results and
    the upload).

    Args:
        collect_artifact_body: The body of the request with optional parameters.
        session: Database session for storing metadata.

    Returns:
        CollectArtifactResponse: A dictionary containing the success status, message and results.
    """
    # Validate the identifier fields (GHSA-5542-j2fc-gqjm) before anything is looked up.
    validate_org_id(collect_artifact_body.velociraptor_org)
    validate_client_id(collect_artifact_body.velociraptor_id)
    validate_artifact_name(collect_artifact_body.artifact_name)

    velociraptor_service = await UniversalService.create("Velociraptor")
    try:
        agent = await _agent_for_client(session, collect_artifact_body.velociraptor_id, collect_artifact_body.hostname)
    except HTTPException as he:
        logger.error(f"HTTPException while running artifact collection on {collect_artifact_body}: {he.detail}")
        raise he
    except Exception as err:
        logger.error(f"Failed to run artifact collection on {collect_artifact_body}: {err}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to run artifact collection on {collect_artifact_body}: {err}",
        )
    flow_id = await start_artifact_collection(collect_artifact_body, drop_undeclared_parameters, velociraptor_service)
    return await finish_artifact_collection(collect_artifact_body, flow_id, session, velociraptor_service, agent)


async def start_file_collection(
    collect_file_body: CollectFileBody,
    velociraptor_service: Optional[UniversalService] = None,
    literal_values: bool = False,
    pins: Optional[Dict[str, str]] = None,
    limits: Optional[FlowLimits] = None,
) -> str:
    """Start a ``Generic.Collectors.File`` flow on a client and return its flow id, without waiting.

    The org, client, artifact, spec and root are query variables of the constant ``VQL_COLLECT_FILE``
    (GHSA-5542-j2fc-gqjm). The manual route's spec and root keep their VQL escapes meaning what they
    meant when they were written between single quotes (``vql_string_literal_value``); with
    `literal_values` (talon-analyst AP-6f, whose spec CoPilot builds itself) they are passed as
    written, so no escape can turn one path into two glob rows. `pins`: more of the artifact's
    parameters, by name (``FILE_PIN_VARIABLES`` only). `limits`: the flow's resource limits.
    """
    # Validate the identifier fields (GHSA-5542-j2fc-gqjm). They and the free-form `file` and
    # `root_disk` values are passed as query variables, never as query text.
    validate_org_id(collect_file_body.velociraptor_org)
    validate_client_id(collect_file_body.velociraptor_id)
    validate_artifact_name(collect_file_body.artifact_name)
    unknown = sorted(set(pins or {}) - set(FILE_PIN_VARIABLES))
    if unknown:
        raise ValueError(f"not a pinnable Generic.Collectors.File parameter: {unknown[0]}")
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    spec, root = collect_file_body.file, collect_file_body.root_disk or ""
    # The glob and root used to be written between single quotes (and
    # format_file_path_for_os escapes Windows backslashes for that), so keep their VQL
    # escapes meaning what they meant (see vql_string_literal_value).
    env = collection_env(
        collect_file_body.velociraptor_org,
        collect_file_body.velociraptor_id,
        collect_file_body.artifact_name,
        CollectionSpec=spec if literal_values else vql_string_literal_value(spec),
        Root=root if literal_values else vql_string_literal_value(root),
    )
    pin_vql = ""
    for name, value in (pins or {}).items():
        pin_vql += f", {name}={FILE_PIN_VARIABLES[name]}"
        env[FILE_PIN_VARIABLES[name]] = str(value)
    query = create_query(VQL_COLLECT_FILE.format(pins=pin_vql, limits=limits.vql() if limits is not None else ""))

    logger.info(f"Query: {query}")
    flow = await velociraptor_service.execute_query_async(query, org_id=collect_file_body.velociraptor_org, env=env)

    # Check if results are available
    if not flow.get("results") or len(flow["results"]) == 0:
        logger.error("No results returned from query execution")
        raise HTTPException(
            status_code=500,
            detail="Query execution did not return any results",
        )

    flow_id = extract_flow_id(flow)

    if not flow_id:
        # Not the row itself: a started flow echoes its request, the path included.
        logger.error("Could not find flow_id in the file collection's results")
        raise HTTPException(
            status_code=500,
            detail="Failed to extract flow ID from results",
        )

    logger.info(f"Extracted flow_id: {flow_id}")
    return flow_id


async def finish_file_collection(
    collect_file_body: CollectFileBody,
    flow_id: str,
    session: AsyncSession,
    agent,
    velociraptor_service: Optional[UniversalService] = None,
) -> CollectArtifactResponse:
    """The manual file route after ``start_file_collection``: wait for the flow, read its results,
    store its zip in MinIO and record it (``agent_datastore``)."""
    from app.agents.services.agent_rows import file_owner
    from app.db.universal_models import AgentDataStore

    owner = file_owner(agent)
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    completed = await velociraptor_service.watch_flow_completion_async(
        flow_id,
        org_id=collect_file_body.velociraptor_org,
        client_id=collect_file_body.velociraptor_id,
    )
    logger.info(f"Successfully watched flow completion on {completed}")

    results = await velociraptor_service.read_collection_results_async(
        client_id=collect_file_body.velociraptor_id,
        flow_id=flow_id,
        org_id=collect_file_body.velociraptor_org,
        artifact=collect_file_body.artifact_name,
    )

    logger.info("Successfully read collection results")

    # Fetch the collected file from filestore and upload to MinIO
    logger.info("Fetching collected file from filestore and uploading to MinIO")
    file_data = await fetch_file_from_filestore(
        client_id=collect_file_body.velociraptor_id,
        flow_id=flow_id,
        org_id=collect_file_body.velociraptor_org,
        agent_id=owner["agent_id"],
    )

    # Save metadata to database
    if file_data.get("success"):
        agent_data_store = AgentDataStore(
            **owner,
            velociraptor_id=collect_file_body.velociraptor_id,
            artifact_name=collect_file_body.artifact_name,
            flow_id=flow_id,
            bucket_name=file_data["bucket_name"],
            object_key=file_data["object_key"],
            file_name=file_data["file_name"],
            content_type=file_data.get("content_type", "application/zip"),
            file_size=file_data["file_size"],
            file_hash=file_data["file_hash"],
            collection_time=datetime.utcnow(),
            status="completed",
        )
        session.add(agent_data_store)
        await session.commit()
        await session.refresh(agent_data_store)

        logger.info(f"Saved artifact metadata to database with ID {agent_data_store.id}")

    return CollectArtifactResponse(
        success=results["success"],
        message=results["message"],
        results=results["results"],
        file_info=file_data if file_data.get("success") else None,
    )


async def run_file_collection(
    collect_artifact_body: CollectFileBody,
    session: AsyncSession,  # Add this parameter
    agent=None,
) -> CollectArtifactResponse:
    """
    Run an artifact collection on a client and store the result in MinIO:
    ``start_file_collection``, then ``finish_file_collection`` (the manual file route).

    The file is filed under ``agent``, else under the host's agent with the client's id.
    """
    # Validate the identifier fields (GHSA-5542-j2fc-gqjm). They and the free-form `file` and
    # `root_disk` values are passed as query variables, never as query text.
    validate_org_id(collect_artifact_body.velociraptor_org)
    validate_client_id(collect_artifact_body.velociraptor_id)
    validate_artifact_name(collect_artifact_body.artifact_name)

    velociraptor_service = await UniversalService.create("Velociraptor")

    try:
        if agent is None:
            agent = await _agent_for_client(session, collect_artifact_body.velociraptor_id, collect_artifact_body.hostname)

        flow_id = await start_file_collection(collect_artifact_body, velociraptor_service)
        return await finish_file_collection(collect_artifact_body, flow_id, session, agent, velociraptor_service)

    except HTTPException as he:
        logger.error(f"HTTPException while running artifact collection: {he.detail}")
        raise he
    except Exception as err:
        logger.error(f"Failed to run artifact collection: {err}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to run artifact collection: {err}",
        )


# ── a started flow's state, rows, logs, uploads and removal (talon-analyst plan AP-6f) ──
# Constant templates; the client, the flow and the artifact travel as query variables.
VQL_FLOW_STATE = "SELECT state FROM flows(client_id=ClientId, flow_id=FlowId)"
VQL_FLOW_ROWS = "SELECT * FROM source(client_id=ClientId, flow_id=FlowId, artifact=ArtifactName) LIMIT {limit}"
VQL_FLOW_COLUMN = "SELECT `{column}` AS Value FROM source(client_id=ClientId, flow_id=FlowId, artifact=ArtifactName) LIMIT {limit}"
VQL_FLOW_LOGS = "SELECT * FROM flow_logs(client_id=ClientId, flow_id=FlowId) LIMIT {limit}"
VQL_FLOW_UPLOADS = "SELECT file_size, uploaded_size FROM uploads(client_id=ClientId, flow_id=FlowId) LIMIT {limit}"
VQL_CANCEL_FLOW = "SELECT cancel_flow(client_id=ClientId, flow_id=FlowId) AS Cancelled FROM scope()"
VQL_DELETE_FLOW = "SELECT * FROM delete_flow(client_id=ClientId, flow_id=FlowId, really_do_it=TRUE, sync=TRUE)"
# What Velociraptor's delete_flow leaves on the server (seen on 0.76.3): the partial upload of a flow
# that failed while uploading, which it only lists, and the flow's exports (create_flow_download, under
# `downloads/<client>/<flow>/`: a zip and a record of it). `Root` is a folder of one flow in the file
# store; `**` alone stops 30 levels down. file_store_delete must get each path as a string, which
# encodes its names as Velociraptor stored them; an OSPath's names (the endpoint's own) are used as
# they are.
VQL_SWEEP_FILES = (
    "SELECT file_store_delete(path=str(str=OSPath)) AS Deleted "
    "FROM glob(globs='/**100', root=Root, accessor='fs') WHERE NOT IsDir"
)
#: Whether the file store can be read (else nothing shows that the folder is empty), and has a file left.
VQL_FILES_LEFT = (
    "SELECT {SELECT count() AS N FROM glob(globs='/*', root='/', accessor='fs') LIMIT 1} AS Readable, "
    "{SELECT count() AS N FROM glob(globs='/**100', root=Root, accessor='fs') WHERE NOT IsDir LIMIT 1} AS Left FROM scope()"
)
#: The exports' records, read through the flow (so before it is deleted): their names hold the
#: endpoint's hostname, so one with any other character is left (it holds no file content).
_VQL_EXPORT_RECORDS = (
    "LET Records = SELECT _value.name AS Name, _value.path AS Zip "
    "FROM foreach(row=get_flow(client_id=ClientId, flow_id=FlowId).AvailableDownloads.files) "
    "WHERE Name =~ '^[A-Za-z0-9._-]+$'{only} "
    "SELECT file_store_delete(path='ds:/downloads/' + ClientId + '/' + FlowId + '/' + Name + '.json.db') AS Deleted FROM Records"
)
VQL_DELETE_EXPORT_RECORDS = _VQL_EXPORT_RECORDS.format(only="")
VQL_DELETE_EXPORT_RECORD = _VQL_EXPORT_RECORDS.format(only=" AND Zip = 'downloads/' + ClientId + '/' + FlowId + '/' + ZipName")
VQL_DELETE_EXPORT = "SELECT file_store_delete(path='fs:/downloads/' + ClientId + '/' + FlowId + '/' + ZipName) AS Deleted FROM scope()"
#: A column name CoPilot writes into ``VQL_FLOW_COLUMN``: its own constants only, checked anyway.
_COLUMN_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
#: ``flows()``'s ``state`` (``ArtifactCollectorContext.State``), by name or number: the two that end a flow.
FLOW_FINISHED = frozenset({"FINISHED", 2})
FLOW_ERROR = frozenset({"ERROR", 3})


def _flow_env(client_id: str, flow_id: str, artifact: Optional[str] = None) -> Dict[str, str]:
    validate_client_id(client_id)
    validate_flow_id(flow_id)
    env = {"ClientId": client_id, "FlowId": flow_id}
    if artifact is not None:
        env["ArtifactName"] = validate_artifact_name(artifact)
    return env


def _results(answer: dict, what: str) -> List[dict]:
    if not answer.get("success"):
        raise HTTPException(status_code=502, detail=f"Velociraptor could not {what}")
    return [row for row in (answer.get("results") or []) if isinstance(row, dict)]


async def flow_state(client_id: str, flow_id: str, org_id: str = "root", velociraptor_service: Optional[UniversalService] = None):
    """The flow's ``state`` as ``flows()`` gives it (a name such as ``RUNNING`` or ``FINISHED``), or
    None when Velociraptor has no such flow."""
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    rows = _results(await velociraptor_service.execute_query_async(VQL_FLOW_STATE, org_id=org_id, env=_flow_env(client_id, flow_id)), "read the flow")
    return rows[0].get("state") if rows else None


async def flow_rows(
    client_id: str,
    flow_id: str,
    artifact: str,
    limit: int,
    org_id: str = "root",
    velociraptor_service: Optional[UniversalService] = None,
) -> List[dict]:
    """At most `limit` result rows of one of the flow's sources (``Artifact/Source``)."""
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    query = VQL_FLOW_ROWS.format(limit=int(limit))
    return _results(
        await velociraptor_service.execute_query_async(query, org_id=org_id, env=_flow_env(client_id, flow_id, artifact)),
        "read the flow's results",
    )


async def flow_column(
    client_id: str,
    flow_id: str,
    artifact: str,
    column: str,
    limit: int,
    org_id: str = "root",
    velociraptor_service: Optional[UniversalService] = None,
) -> List[object]:
    """One column of at most `limit` result rows of one of the flow's sources."""
    if not _COLUMN_NAME.fullmatch(column):
        raise ValueError("not a column name")
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    query = VQL_FLOW_COLUMN.format(column=column, limit=int(limit))
    rows = _results(
        await velociraptor_service.execute_query_async(query, org_id=org_id, env=_flow_env(client_id, flow_id, artifact)),
        "read the flow's results",
    )
    return [row.get("Value") for row in rows]


async def flow_log_messages(
    client_id: str,
    flow_id: str,
    limit: int,
    org_id: str = "root",
    velociraptor_service: Optional[UniversalService] = None,
) -> List[str]:
    """The messages of at most `limit` of the flow's log lines."""
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    query = VQL_FLOW_LOGS.format(limit=int(limit))
    rows = _results(await velociraptor_service.execute_query_async(query, org_id=org_id, env=_flow_env(client_id, flow_id)), "read the flow's logs")
    messages = (row.get("message", row.get("Message")) for row in rows)
    return [message for message in messages if isinstance(message, str)]


async def flow_uploads(
    client_id: str,
    flow_id: str,
    limit: int,
    org_id: str = "root",
    velociraptor_service: Optional[UniversalService] = None,
) -> List[dict]:
    """At most `limit` of the files the flow uploaded, as the server recorded them: the size the
    client gave for each (``file_size``) and the bytes it stored (``uploaded_size``)."""
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    query = VQL_FLOW_UPLOADS.format(limit=int(limit))
    return _results(
        await velociraptor_service.execute_query_async(query, org_id=org_id, env=_flow_env(client_id, flow_id)),
        "read the flow's uploads",
    )


async def cancel_flow(client_id: str, flow_id: str, org_id: str = "root", velociraptor_service: Optional[UniversalService] = None) -> None:
    """Cancel a flow that hasn't finished (a no-op on one that has)."""
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    _results(await velociraptor_service.execute_query_async(VQL_CANCEL_FLOW, org_id=org_id, env=_flow_env(client_id, flow_id)), "cancel the flow")


async def _sweep(service: UniversalService, org_id: str, root: str) -> None:
    """Delete every file under `root`, a folder of one flow in Velociraptor's file store; a 502 if one
    is still there afterwards, or if the file store can't be read to tell."""
    _results(await service.execute_query_async(VQL_SWEEP_FILES, org_id=org_id, env={"Root": root}), "delete the flow's files")
    rows = _results(await service.execute_query_async(VQL_FILES_LEFT, org_id=org_id, env={"Root": root}), "check the flow's files")
    if not rows or not rows[0].get("Readable") or rows[0].get("Left"):
        raise HTTPException(status_code=502, detail="Velociraptor did not delete all of the flow's files")


async def delete_flow(client_id: str, flow_id: str, org_id: str = "root", velociraptor_service: Optional[UniversalService] = None) -> None:
    """Delete everything the flow left on the Velociraptor server: its results, logs and uploads (a
    failed flow's partial upload too), its exports and their records. A 502 unless no file of it is
    left, so a caller that keeps track can try again."""
    velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
    env = _flow_env(client_id, flow_id)
    _results(await velociraptor_service.execute_query_async(VQL_DELETE_EXPORT_RECORDS, org_id=org_id, env=env), "delete the flow's export records")
    _results(await velociraptor_service.execute_query_async(VQL_DELETE_FLOW, org_id=org_id, env=env), "delete the flow")
    for root in (f"/clients/{client_id}/collections/{flow_id}", f"/downloads/{client_id}/{flow_id}"):
        await _sweep(velociraptor_service, org_id, root)


async def _delete_export(service: UniversalService, org_id: str, client_id: str, flow_id: str, zip_filename: str) -> None:
    """Delete the export ``fetch_file_from_filestore`` made and its record. Best effort: the fetch
    already has its answer, and deleting the flow deletes its exports too."""
    try:
        env = {**_flow_env(client_id, flow_id), "ZipName": zip_filename}
        for query in (VQL_DELETE_EXPORT_RECORD, VQL_DELETE_EXPORT):
            _results(await service.execute_query_async(query, org_id=org_id, env=env), "delete the export")
    except Exception as e:  # noqa: BLE001 - the fetch's own outcome stands
        logger.warning(f"The export of flow {flow_id} on {client_id} could not be deleted from Velociraptor: {type(e).__name__}")


_UNSAFE_FILE_CHARACTERS = re.compile(r"[^A-Za-z0-9._-]+")


class FileTooLarge(Exception):
    """A download pack over ``fetch_file_from_filestore``'s ``max_bytes``."""


def safe_file_component(value: Optional[str], fallback: str = "host") -> str:
    """`value` reduced to one safe file-name component: ``[A-Za-z0-9._-]``, no ``..``, no leading dot."""
    cleaned = _UNSAFE_FILE_CHARACTERS.sub("_", str(value or ""))
    cleaned = re.sub(r"\.{2,}", "_", cleaned).lstrip(".")[:128]
    return cleaned or fallback


def contained_path(directory: str, file_name: str) -> str:
    """``directory/file_name``, refusing any name that would resolve outside `directory`."""
    base = os.path.realpath(directory)
    path = os.path.realpath(os.path.join(base, file_name))
    if os.path.dirname(path) != base:
        raise HTTPException(status_code=400, detail="Invalid download file name")
    return path


async def fetch_file_from_filestore(
    client_id: str,
    flow_id: str,
    org_id: str,
    agent_id: str,  # Add this parameter
    hostname: Optional[str] = None,
    password: Optional[str] = None,
    format: str = "json",
    expand_sparse: bool = False,
    max_bytes: Optional[int] = None,
) -> dict:
    """
    Fetch a file from Velociraptor's filestore and save it to MinIO.
    First creates a download pack for the flow, then fetches and uploads to MinIO. The pack (an
    export on the Velociraptor server) is deleted again afterwards, whatever happened.
    `max_bytes` (talon-analyst AP-6f): a download pack larger than this is refused (413) before
    anything reaches MinIO.
    """
    import base64

    from app.data_store.data_store_operations import upload_agent_artifact_file

    # Validate identifier fields (GHSA-5542-j2fc-gqjm); org_id is validated centrally in
    # create_vql_request. Every value below -- including the hostname, which the endpoint
    # itself reports -- is passed as a query variable, never as query text.
    validate_client_id(client_id)
    validate_flow_id(flow_id)

    velociraptor_service = await UniversalService.create("Velociraptor")
    temp_dir = None
    export = None

    try:
        # If hostname is not provided, fetch it from client metadata
        if not hostname:
            logger.info(f"Fetching hostname for client {client_id}")
            query = create_query("SELECT os_info.hostname AS Hostname FROM clients(client_id=ClientId)")
            client_info = await velociraptor_service.execute_query_async(query, org_id=org_id, env={"ClientId": client_id})

            if client_info.get("results") and len(client_info["results"]) > 0:
                hostname = client_info["results"][0].get("Hostname", client_id)
            else:
                hostname = client_id
                logger.warning(f"Could not fetch hostname, using client_id: {client_id}")

        # Step 1: Create the flow download
        logger.info(f"Creating flow download for client {client_id}, flow {flow_id}")

        download_query_parts = [
            "client_id=ClientId",
            "flow_id=FlowId",
            "wait=true",
            "format=Format",
            f"expand_sparse={'true' if expand_sparse else 'false'}",
        ]
        # The hostname is reported by the endpoint, so it only reaches a file or object name
        # reduced to a safe component; client_id and flow_id are validated above.
        zip_filename = f"{safe_file_component(hostname)}-{client_id}-{flow_id}.zip"
        # The export's own name, so deleting it never takes one made in Velociraptor's GUI, which
        # is named like zip_filename.
        download_name = f"copilot-{client_id}-{flow_id}-{uuid.uuid4().hex[:8]}"
        download_env = {
            "ClientId": client_id,
            "FlowId": flow_id,
            "Format": str(format),
            "DownloadName": download_name,
        }

        if password:
            download_query_parts.append("password=Password")
            download_env["Password"] = str(password)

        download_query_parts.append("name=DownloadName")

        create_download_query = create_query(
            f"SELECT create_flow_download({', '.join(download_query_parts)}) "
            f"FROM scope()",
        )

        logger.info(f"Create download query: {create_download_query}")
        export = f"{download_name}.zip"  # from here on, even a query that timed out may leave one
        download_result = await velociraptor_service.execute_query_async(create_download_query, org_id=org_id, env=download_env)

        if not download_result.get("success"):
            raise HTTPException(
                status_code=500,
                detail=f"Failed to create flow download: {download_result.get('message')}",
            )

        logger.info("Flow download created successfully")

        # Step 2: Fetch the file from Velociraptor
        vfs_path = f"downloads/{client_id}/{flow_id}/{export}"
        logger.info(f"Fetching file from VFS path: {vfs_path}")

        # Save to a private temporary directory first, never the working directory.
        temp_dir = tempfile.mkdtemp(prefix="velociraptor_download_")
        temp_file_path = contained_path(temp_dir, zip_filename)
        offset = 0
        chunk_size = 1024 * 1024  # 1MB chunks
        total_bytes = 0

        with open(temp_file_path, 'wb') as f:
            while True:
                # offset and chunk_size are ints CoPilot computes; the path carries the hostname.
                query = create_query(
                    f"SELECT base64encode(string=read_file("
                    f"accessor='fs', "
                    f"filename=VfsPath, "
                    f"offset={int(offset)}, "
                    f"length={int(chunk_size)})) AS Data "
                    f"FROM scope()",
                )

                result = await velociraptor_service.execute_query_async(query, org_id=org_id, env={"VfsPath": f"/{vfs_path}"})

                if not result.get("success"):
                    raise HTTPException(
                        status_code=500,
                        detail=f"Failed to fetch file chunk: {result.get('message')}",
                    )

                if not result.get("results") or len(result["results"]) == 0:
                    break

                data = result["results"][0].get("Data")
                if not data:
                    break

                try:
                    decoded_data = base64.b64decode(data)
                    if len(decoded_data) == 0:
                        break

                    chunk_bytes = len(decoded_data)
                    if max_bytes is not None and total_bytes + chunk_bytes > max_bytes:
                        raise FileTooLarge()
                    f.write(decoded_data)
                    total_bytes += chunk_bytes
                    offset += chunk_bytes

                    logger.debug(f"Fetched {chunk_bytes} bytes, total: {total_bytes}")

                    if chunk_bytes < chunk_size:
                        break
                except FileTooLarge:
                    raise
                except Exception as e:
                    logger.error(f"Failed to decode chunk: {e}")
                    break

        if total_bytes == 0:
            logger.warning(f"No file data found at path: {vfs_path}")
            return {
                "success": False,
                "message": f"No file found at path: {vfs_path}",
                "file_path": None,
                "file_size": 0,
            }

        logger.info(f"Successfully fetched file of size {total_bytes} bytes")

        # Step 3: Upload to MinIO
        logger.info(f"Uploading artifact file to MinIO for agent {agent_id}")
        upload_result = await upload_agent_artifact_file(
            agent_id=agent_id,
            flow_id=flow_id,
            file_path=temp_file_path,
            file_name=zip_filename,
        )

        return {
            "success": True,
            "message": "Successfully fetched file from Velociraptor and uploaded to MinIO",
            **upload_result,
        }

    except FileTooLarge:
        logger.warning(f"The download of flow {flow_id} is over {max_bytes} bytes; nothing was stored")
        raise HTTPException(status_code=413, detail="The collection's download is larger than CoPilot stores") from None
    except HTTPException as he:
        logger.error(f"HTTPException while fetching file: {he.detail}")
        raise he
    except Exception as err:
        logger.error(f"Failed to fetch file from filestore: {err}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch file from filestore: {err}",
        )
    finally:
        # Neither the downloaded zip nor the server's export outlives the call, whatever happened.
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        if export:
            await _delete_export(velociraptor_service, org_id, client_id, flow_id, export)


def _command_target(run_command_body: RunCommandBody) -> str:
    """What a log line may say about a command: its artifact, client and org, never the command."""
    artifact = getattr(run_command_body.artifact_name, "value", run_command_body.artifact_name)
    return f"artifact {artifact}, client {run_command_body.velociraptor_id}, org {run_command_body.velociraptor_org}"


async def start_remote_command(
    run_command_body: RunCommandBody,
    velociraptor_service: Optional[UniversalService] = None,
    literal: bool = False,
) -> str:
    """Start a command (a collection of its shell's artifact) on a client and return its flow id,
    without waiting for it. The command is a query variable, never part of the query text.

    `literal`: the command is passed exactly as written (an approved Talon v2 command, which the
    approver read verbatim), without the VQL unescaping ``/command`` keeps for its clients.
    Any failure is a 500, as ``/command`` has always answered.
    """
    try:
        velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
        run_command_body.artifact_name = getattr(run_command_body.artifact_name, "value", run_command_body.artifact_name)
        # Validate the identifier fields (GHSA-5542-j2fc-gqjm); artifact_name is already an
        # enum. The free-form `command` is passed, like them, as a query variable and is never
        # part of the query text.
        validate_org_id(run_command_body.velociraptor_org)
        validate_client_id(run_command_body.velociraptor_id)
        validate_artifact_name(run_command_body.artifact_name)
        logger.info(f"Running remote command: {_command_target(run_command_body)}")
        query = create_query(VQL_RUN_COMMAND)
        command = run_command_body.command if run_command_body.command is not None else ""
        env = collection_env(
            run_command_body.velociraptor_org,
            run_command_body.velociraptor_id,
            run_command_body.artifact_name,
            # The command used to be written between single quotes; keep its VQL escapes
            # meaning what they meant (see vql_string_literal_value), except for a command
            # passed literally.
            Command=command if literal else vql_string_literal_value(command),
        )
        flow = await velociraptor_service.execute_query_async(query, org_id=run_command_body.velociraptor_org, env=env)
        # Not the answer itself: Velociraptor echoes the collection's request, the command with it.
        flow_id = started_flow_id(flow)
        logger.info(f"Started remote command flow {flow_id}: {_command_target(run_command_body)}")
        return flow_id
    except Exception as err:
        logger.error(f"Failed to run remote command ({_command_target(run_command_body)}): {type(err).__name__}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to run the command ({_command_target(run_command_body)}): {err}",
        )


async def finish_remote_command(
    run_command_body: RunCommandBody,
    flow_id: str,
    velociraptor_service: Optional[UniversalService] = None,
) -> RunCommandResponse:
    """Wait for a started command and read its results: what ``/command`` answers."""
    try:
        velociraptor_service = velociraptor_service or await UniversalService.create("Velociraptor")
        await velociraptor_service.watch_flow_completion_async(
            flow_id,
            org_id=run_command_body.velociraptor_org,
            client_id=run_command_body.velociraptor_id,
        )
        logger.info(f"Remote command flow {flow_id} completed: {_command_target(run_command_body)}")

        results = await velociraptor_service.read_collection_results_async(
            client_id=run_command_body.velociraptor_id,
            flow_id=flow_id,
            org_id=run_command_body.velociraptor_org,
            artifact=getattr(run_command_body.artifact_name, "value", run_command_body.artifact_name),
        )

        logger.info(f"Read the results of remote command flow {flow_id}: {len(results.get('results') or [])} row(s)")

        return RunCommandResponse(
            success=results["success"],
            message=results["message"],
            results=results["results"],
        )
    except Exception as err:
        logger.error(f"Failed to run remote command flow {flow_id} ({_command_target(run_command_body)}): {type(err).__name__}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to run the command ({_command_target(run_command_body)}): {err}",
        )


async def run_remote_command(run_command_body: RunCommandBody) -> RunCommandResponse:
    """
    Run a remote command on a client: ``start_remote_command``, then ``finish_remote_command``.

    Args:
        run_command_body (RunCommandBody): The body of the request.

    Returns:
        RunCommandResponse: The success status, a message and the command's results.
    """
    velociraptor_service = await UniversalService.create("Velociraptor")
    flow_id = await start_remote_command(run_command_body, velociraptor_service)
    return await finish_remote_command(run_command_body, flow_id, velociraptor_service)


# Built-in Velociraptor quarantine artifacts. Velociraptor 0.76.x+ added a
# "forbidden connection test" step to the built-in Linux artifact that reaches an
# external URL after applying nftables rules; when that test fails in locked-down
# environments the artifact rolls the quarantine back even though the firewall
# rules applied correctly. Velociraptor won't let you override a built-in
# artifact, so operators ship a Custom.Linux.Remediation.Quarantine that drops
# the test. The env vars below let a deployment redirect CoPilot at the custom
# artifact with no code or frontend change. See issue #913.
DEFAULT_LINUX_QUARANTINE_ARTIFACT = "Linux.Remediation.Quarantine"
DEFAULT_WINDOWS_QUARANTINE_ARTIFACT = "Windows.Remediation.Quarantine"


def resolve_quarantine_artifact(requested_artifact) -> str:
    """Map a built-in quarantine artifact name to its configured override.

    The frontend always sends the built-in name (Linux/Windows). A deployment can
    redirect either one to a custom artifact via the
    ``VELOCIRAPTOR_LINUX_QUARANTINE_ARTIFACT`` / ``VELOCIRAPTOR_WINDOWS_QUARANTINE_ARTIFACT``
    env vars. Any other (already-custom) name is returned unchanged, so the
    function is idempotent and safe to call more than once per request. Accepts
    either the ``QuarantineArtifactsEnum`` or a plain string.
    """
    name = requested_artifact.value if hasattr(requested_artifact, "value") else str(requested_artifact)
    if name == DEFAULT_LINUX_QUARANTINE_ARTIFACT:
        return os.environ.get("VELOCIRAPTOR_LINUX_QUARANTINE_ARTIFACT", "").strip() or DEFAULT_LINUX_QUARANTINE_ARTIFACT
    if name == DEFAULT_WINDOWS_QUARANTINE_ARTIFACT:
        return os.environ.get("VELOCIRAPTOR_WINDOWS_QUARANTINE_ARTIFACT", "").strip() or DEFAULT_WINDOWS_QUARANTINE_ARTIFACT
    return name


# Opt-in, off by default: a caller that sets it (the Playbooks quarantine block) gets a failure when
# Velociraptor ended the quarantine flow in ERROR, so the route never marks the host quarantined for a flow
# that failed on the endpoint. Every other caller keeps the answer it always had.
FAIL_ON_FLOW_ERROR: ContextVar[bool] = ContextVar("velociraptor_fail_on_flow_error", default=False)


def flow_ended_in_error(completed) -> bool:
    """Whether a ``watch_flow_completion`` answer (the ``client_id`` form) says the flow ended in ERROR."""
    rows = completed.get("results") if isinstance(completed, dict) else None
    return any(isinstance(row, dict) and str(row.get("State", "")).upper() == "ERROR" for row in rows or [])


async def quarantine_host(quarantine_body: QuarantineBody) -> QuarantineResponse:
    """
    Quarantine a host.

    Args:
        quarantine_body (QuarantineBody): The body of the request.

    Returns:
        QuarantineResponse: A dictionary containing the success status and a message.
    """
    velociraptor_service = await UniversalService.create("Velociraptor")
    try:
        # Resolve any configured custom-artifact override (idempotent if the
        # route already resolved it). See issue #913.
        quarantine_body.artifact_name = resolve_quarantine_artifact(quarantine_body.artifact_name)
        quarantine_body.action = quarantine_body.action.value
        # Validate the identifier fields (GHSA-5542-j2fc-gqjm); they are passed as query
        # variables, never as query text.
        validate_org_id(quarantine_body.velociraptor_org)
        validate_client_id(quarantine_body.velociraptor_id)
        validate_artifact_name(quarantine_body.artifact_name)
        query = create_query(VQL_QUARANTINE if quarantine_body.action == "quarantine" else VQL_REMOVE_QUARANTINE)
        env = collection_env(quarantine_body.velociraptor_org, quarantine_body.velociraptor_id, quarantine_body.artifact_name)
        flow = await velociraptor_service.execute_query_async(query, org_id=quarantine_body.velociraptor_org, env=env)

        flow_id = extract_flow_id(flow)
        if not flow_id:
            raise HTTPException(status_code=500, detail="Failed to extract flow ID from results")
        logger.info(f"Extracted flow_id: {flow_id}")

        completed = await velociraptor_service.watch_flow_completion_async(
            flow_id,
            org_id=quarantine_body.velociraptor_org,
            client_id=quarantine_body.velociraptor_id,
        )
        logger.info(f"Successfully watched flow completion on {completed}")
        if FAIL_ON_FLOW_ERROR.get() and flow_ended_in_error(completed):
            raise HTTPException(status_code=502, detail=f"The {quarantine_body.action} flow {flow_id} ended in ERROR on the endpoint")

        results = await velociraptor_service.read_collection_results_async(
            client_id=quarantine_body.velociraptor_id,
            flow_id=flow_id,
            org_id=quarantine_body.velociraptor_org,
            artifact=quarantine_body.artifact_name,
        )

        logger.info(f"Successfully read collection results on {results}")

        return QuarantineResponse(
            success=results["success"],
            message=results["message"],
            results=results["results"],
        )
    except Exception as err:
        logger.error(f"Failed to run artifact collection on {quarantine_body}: {err}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to run artifact collection on {quarantine_body}: {err}",
        )


################# ! ARTIFACT RECOMMENDATION ! #################
async def post_to_copilot_ai_module(data: ArtifactReccomendationRequest) -> ArtifactReccomendationResponse:
    """
    Send a POST request to the copilot-ai-module Docker container.

    Args:
        data (ArtifactReccomendationRequest): The data to send to the copilot-ai-module Docker container.
    """
    logger.info(f"Sending POST request to http://copilot-ai-module/velociraptor-artifact-recommendation with data: {data.model_dump()}")
    # raise HTTPException(status_code=501, detail="Not Implemented Yet")
    async with httpx.AsyncClient() as client:
        data = await client.post(
            "http://copilot-ai-module/velociraptor-artifact-recommendation",
            json=data.model_dump(),
            timeout=120,
        )
        response_data = data.json()

        if not response_data.get("success"):
            raise HTTPException(
                status_code=400,
                detail=response_data.get("message", "Request to copilot-ai-module was not successful"),
            )
    return ArtifactReccomendationResponse(**data.json())
