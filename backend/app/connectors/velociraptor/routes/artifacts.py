from dataclasses import dataclass
from typing import Annotated
from typing import Any
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import Security
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.agents.services.agent_lookup import require_agent
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services import talon_file_paths
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account,
)
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.connectors.velociraptor.schema.artifacts import ArtifactParametersResponse
from app.connectors.velociraptor.schema.artifacts import ArtifactsResponse
from app.connectors.velociraptor.schema.artifacts import CollectArtifactBody
from app.connectors.velociraptor.schema.artifacts import CollectArtifactResponse
from app.connectors.velociraptor.schema.artifacts import CollectFileBody
from app.connectors.velociraptor.schema.artifacts import FileCollectionBody
from app.connectors.velociraptor.schema.artifacts import OSPrefixEnum
from app.connectors.velociraptor.schema.artifacts import OSPrefixModel
from app.connectors.velociraptor.schema.artifacts import QuarantineBody
from app.connectors.velociraptor.schema.artifacts import QuarantineResponse
from app.connectors.velociraptor.schema.artifacts import RunCommandBody
from app.connectors.velociraptor.schema.artifacts import RunCommandResponse
from app.connectors.velociraptor.services.artifacts import FlowLimits
from app.connectors.velociraptor.services.artifacts import finish_artifact_collection
from app.connectors.velociraptor.services.artifacts import finish_remote_command
from app.connectors.velociraptor.services.artifacts import get_artifact_by_name
from app.connectors.velociraptor.services.artifacts import (
    get_artifact_parameters_by_prefix_service,
)
from app.connectors.velociraptor.services.artifacts import get_artifacts
from app.connectors.velociraptor.services.artifacts import quarantine_host
from app.connectors.velociraptor.services.artifacts import resolve_quarantine_artifact
from app.connectors.velociraptor.services.artifacts import run_file_collection
from app.connectors.velociraptor.services.artifacts import start_artifact_collection
from app.connectors.velociraptor.services.artifacts import start_file_collection
from app.connectors.velociraptor.services.artifacts import start_remote_command
from app.connectors.velociraptor.services.artifacts import validate_artifact_parameters
from app.connectors.velociraptor.services.collection_policy import (
    enforce_auto_run_definitions,
)
from app.connectors.velociraptor.services.collection_policy import (
    enforce_built_in_definitions,
)
from app.connectors.velociraptor.services.collection_policy import (
    enforce_collect_artifact_policy,
)
from app.db.db_session import get_db
from app.db.universal_models import Agents
from app.middleware.customer_access import enforce_hostname_access
from app.middleware.customer_access import enforce_owned_object_access

# App specific imports


velociraptor_artifacts_router = APIRouter()


# Get all valid OS prefixes


def get_valid_os_prefixes() -> List[str]:
    """
    Returns a list of valid operating system prefixes.

    Returns:
        List[str]: A list of valid operating system prefixes.
    """
    return [prefix.name.lower() for prefix in OSPrefixEnum]


# Verify the OS prefix exists and return the appropriate Enum value
def verify_os_prefix_exists(os_prefix: str) -> str:
    """
    Verify if the given OS prefix exists.

    Args:
        os_prefix (str): The OS prefix to be verified.

    Returns:
        str: The value of the OS prefix.

    Raises:
        HTTPException: If the OS prefix does not exist.
    """
    os_prefix_lower = os_prefix.lower()
    os_prefix_upper = os_prefix.upper()  # Convert to uppercase for Enum matching
    valid_os_prefixes = get_valid_os_prefixes()

    if os_prefix_lower not in valid_os_prefixes:
        raise HTTPException(
            status_code=400,
            detail=f"OS prefix {os_prefix} does not exist.",
        )

    return OSPrefixEnum[os_prefix_upper].value  # Use the uppercase version for Enum matching


def get_os_prefix_from_os_name(os_name: str) -> str:
    """
    Get the OS prefix from the OS name.

    Args:
        os_name (str): The name of the operating system.

    Returns:
        str: The OS prefix corresponding to the OS name.
    """
    # Use the OSPrefixModel to get the OS prefix from the OS name
    logger.info(f"Getting OS prefix from OS name {os_name}")
    os_prefix_model = OSPrefixModel(os_name=os_name)
    result = os_prefix_model.get_os_prefix()
    logger.info(f"OS prefix for OS name {os_name} is {result}")
    return result


async def get_velociraptor_id(session: AsyncSession, hostname: str) -> str:
    """
    Retrieves the velociraptor_id associated with the given hostname.

    Args:
        session (AsyncSession): The database session.
        hostname (str): The hostname of the agent.

    Returns:
        str: The velociraptor_id associated with the hostname.

    Raises:
        HTTPException: If the agent with the given hostname is not found or if the velociraptor_id is not available.
    """
    logger.info(f"Getting velociraptor_id from hostname {hostname}")
    result = await session.execute(select(Agents).filter(Agents.hostname == hostname))
    agent = result.scalars().first()

    if not agent:
        raise HTTPException(
            status_code=404,
            detail=f"Agent with hostname {hostname} not found",
        )

    if agent.velociraptor_id == "n/a":
        raise HTTPException(
            status_code=404,
            detail=f"Velociraptor ID for hostname {hostname} is not available",
        )

    logger.info(f"velociraptor_id for hostname {hostname} is {agent.velociraptor_id}")
    return agent.velociraptor_id


async def get_velociraptor_org(session: AsyncSession, hostname: str) -> str:
    """
    Retrieves the velociraptor_org associated with the given hostname.

    Args:
        session (AsyncSession): The database session.
        hostname (str): The hostname of the agent.

    Returns:
        str: The velociraptor_org associated with the hostname.

    Raises:
        HTTPException: If the agent with the given hostname is not found or if the velociraptor_org is not available.
    """
    logger.info(f"Getting velociraptor_org from hostname {hostname}")
    result = await session.execute(select(Agents).filter(Agents.hostname == hostname))
    agent = result.scalars().first()

    if not agent:
        raise HTTPException(
            status_code=404,
            detail=f"Agent with hostname {hostname} not found",
        )

    if agent.velociraptor_org is None:
        raise HTTPException(
            status_code=404,
            detail=f"Velociraptor ORG for hostname {hostname} is not available",
        )

    logger.info(f"velociraptor_org for hostname {hostname} is {agent.velociraptor_org}")
    return agent.velociraptor_org


def format_file_path_for_os(file_path: str, os_prefix: str) -> str:
    """
    Format the file path based on the operating system prefix.

    For Windows OS:
    - Prepends "Glob\n" to the file path
    - Escapes backslashes (single \ becomes \\\\)
    - Appends "\n" at the end

    For Linux/MacOS:
    - Prepends "Glob\n" to the file path
    - Appends "\n" at the end
    - Forward slashes are kept as-is

    Args:
        file_path (str): The original file path to format.
        os_prefix (str): The OS prefix (e.g., "Windows", "Linux", "MacOS", "Generic.Client").

    Returns:
        str: The formatted file path.

    Examples:
        >>> format_file_path_for_os("Users\\Administrator\\Downloads\\LICENSE.txt", "Windows")
        'Glob\\nUsers\\\\\\\\Administrator\\\\\\\\Downloads\\\\\\\\LICENSE.txt\\n'

        >>> format_file_path_for_os("/home/user/document.txt", "Linux")
        'Glob\\n/home/user/document.txt\\n'

        >>> format_file_path_for_os("/Users/user/document.txt", "MacOS")
        'Glob\\n/Users/user/document.txt\\n'
    """
    logger.info(f"Formatting file path '{file_path}' for OS prefix '{os_prefix}'")

    # Check if the OS is Windows
    if os_prefix.lower() in ["windows", "windows."]:
        # Escape backslashes: single \ becomes \\\\
        # This is because we need double escaping: once for Python string, once for Velociraptor
        escaped_path = file_path.replace("\\", "\\\\")

        # Format with Glob prefix and newline suffix
        formatted_path = f"Glob\n{escaped_path}\n"

        logger.info(f"Formatted Windows path: '{formatted_path}'")
        return formatted_path

    # For Linux, MacOS, or other Unix-based systems
    # Also add Glob prefix and newline suffix, but keep forward slashes as-is
    formatted_path = f"Glob\n{file_path}\n"

    logger.info(f"Formatted {os_prefix} path: '{formatted_path}'")
    return formatted_path


async def resolve_target_host(session: AsyncSession, user: User, hostname: str) -> Agents:
    """The one agent row a response or collection route acts on, after the caller's access to it.

    The access check, the client id and the org used to come from separate, unordered
    ``.first()`` lookups by hostname, so with a hostname shared across customers they could come
    from different rows. Every row with the hostname is read once: each must belong to a tenant
    the caller may see, and if they name more than one client, org or customer the request is
    refused with a 409 (as file analysis's ``resolve_endpoint`` does) instead of picking one.
    """
    agents = (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().all()
    if not agents:
        raise HTTPException(status_code=404, detail=f"Agent with hostname {hostname} not found")
    for agent in agents:
        await enforce_owned_object_access(user, agent.customer_code, session, subject=f"host {hostname}")
    if len({(agent.velociraptor_id, agent.velociraptor_org, agent.customer_code) for agent in agents}) > 1:
        raise HTTPException(status_code=409, detail=f"Hostname {hostname} matches more than one agent")
    return agents[0]


def velociraptor_target(agent: Agents, hostname: str):
    """The resolved agent's Velociraptor client id and org, with the 404s the lookups gave."""
    if not agent.velociraptor_id or agent.velociraptor_id == "n/a":
        raise HTTPException(status_code=404, detail=f"Velociraptor ID for hostname {hostname} is not available")
    if agent.velociraptor_org is None:
        raise HTTPException(status_code=404, detail=f"Velociraptor ORG for hostname {hostname} is not available")
    return agent.velociraptor_id, agent.velociraptor_org


async def update_agent_quarantine_status(
    session: AsyncSession,
    quarantine_body: QuarantineBody,
    quarantine_response: QuarantineResponse,
):
    """
    Updates the quarantine status of an agent.

    Args:
        session (AsyncSession): The database session.
        quarantine_body (QuarantineBody): The body of the quarantine request.
        quarantine_response (QuarantineResponse): The response of the quarantine request.

    Raises:
        HTTPException: If the agent with the specified hostname is not found or if the quarantine action fails.

    Returns:
        None
    """
    logger.info(
        f"Updating agent quarantine status for hostname {quarantine_body.hostname}",
    )
    result = await session.execute(
        select(Agents).filter(Agents.hostname == quarantine_body.hostname),
    )
    agent = result.scalars().first()

    if not agent:
        raise HTTPException(
            status_code=404,
            detail=f"Agent with hostname {quarantine_body.hostname} not found",
        )

    if quarantine_body.action == "quarantine":
        if quarantine_response.success:
            agent.quarantined = True
        else:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to quarantine hostname {quarantine_body.hostname}",
            )
    elif quarantine_body.action == "remove_quarantine":
        if quarantine_response.success:
            agent.quarantined = False
        else:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to remove quarantine for hostname {quarantine_body.hostname}",
            )

    await session.commit()

    logger.info(
        f"Agent quarantine status for hostname {quarantine_body.hostname} updated to {agent.quarantined}",
    )

    return None


@dataclass(frozen=True)
class StartedFlow:
    """A Velociraptor flow a collection or command started: its validated id, and where it runs."""

    flow_id: str
    client_id: str
    org_id: str
    artifact: str


async def start_collection_as(
    current_user: User,
    collect_artifact_body: CollectArtifactBody,
    request: Optional[Request],
    session: AsyncSession,
    literal_values: bool = False,
    require_built_in: bool = False,
    analyst_policy: bool = True,
    limits: Optional[FlowLimits] = None,
    audit_values: Optional[Dict[str, Any]] = None,
    target: Optional[Agents] = None,
) -> StartedFlow:
    """``/collect``'s checks and its ``ARTIFACT_COLLECT`` audit event, once, then the collection
    started without waiting: the flow id back. The route waits for it and reads its results after
    this; an approved Talon v2 ``collect_artifact`` doesn't (talon-analyst D84 a).

    The checks, in order: the caller's access to the host (it is named in the body, so no path
    dependency guards it); the one agent the host name resolves to; the artifact in the host's OS
    list; the analyst artifact policy (``collection_policy``; admins and responders are not held
    to it); the parameter names against the artifact's, in the host's org.

    `literal_values` (Talon v2): the parameter values are passed as written, not VQL-unescaped as
    ``/collect``'s clients expect, so what runs is what the approver read. `require_built_in`
    (Talon v2): the artifact and its dependencies must be Velociraptor's built-in definitions in the
    host's org, whatever the caller's role.

    `analyst_policy=False` (only the Talon service account on ``/collect/start``, talon-analyst
    EA-4b and AP-6a): the analyst allowlist is replaced by the stricter checks the caller has already
    made (level 1's auto-run allowlist, ``talon_catalogue.auto_run_violation``; level 2's approval
    and the customer's list, ``talon_catalogue.level_2_violation``) and by
    ``enforce_auto_run_definitions``; pass `require_built_in` with it. With the analyst policy (every
    other caller: ``/collect``, an approved Talon collection) the Talon service account is refused,
    whatever its role, so its allowlist can't be stepped around (``talon_service_account``).
    `limits`: the flow's resource limits on the endpoint (``FlowLimits``). `audit_values`: more
    validated values for the audit event's ``new_value`` (a bound Talon start's alert and trigger,
    ``talon_triggers.Binding``). `target` (only ``/collect``): the agent the request named by its id,
    which the caller may act on (``require_agent``): its host name needn't be the only one.
    """
    if not analyst_policy and not require_built_in:
        raise ValueError("the analyst artifact policy is only replaced together with require_built_in")
    if analyst_policy:
        await refuse_talon_service_account(current_user, session)
    if target is None:
        # The host is named in the body, so no path dependency can guard it: collecting an
        # artifact runs code on someone's endpoint, which a scoped analyst must not reach.
        await enforce_hostname_access(current_user, collect_artifact_body.hostname, session)
        target = await resolve_target_host(session, current_user, collect_artifact_body.hostname)
        result = await get_all_artifacts_for_hostname(
            collect_artifact_body.hostname,
            session,
        )
    else:
        result = await get_all_artifacts_for_agent(target)
    artifact_names = [artifact.name for artifact in result.artifacts]

    if collect_artifact_body.artifact_name not in artifact_names:
        raise HTTPException(
            status_code=400,
            detail=f"Artifact name {collect_artifact_body.artifact_name} does not apply for hostname {collect_artifact_body.hostname} or does not exist",
        )

    collect_artifact_body.velociraptor_id, collect_artifact_body.velociraptor_org = velociraptor_target(
        target,
        collect_artifact_body.hostname,
    )

    # The host's artifact list includes the command and remediation artifacts, which /command
    # and /quarantine keep to admins and responders: an analyst may only collect what the
    # analyst allowlist admits, judged by the definition in the host's own org.
    if analyst_policy:
        await enforce_collect_artifact_policy(
            current_user,
            collect_artifact_body.artifact_name,
            collect_artifact_body.velociraptor_org,
            collect_artifact_body.parameters,
        )
    if not analyst_policy:
        await enforce_auto_run_definitions(collect_artifact_body.artifact_name, collect_artifact_body.velociraptor_org)
    elif require_built_in:
        await enforce_built_in_definitions(collect_artifact_body.artifact_name, collect_artifact_body.velociraptor_org)

    # Validate parameters if provided, against the definition in the host's org
    await validate_artifact_parameters(
        collect_artifact_body.artifact_name,
        collect_artifact_body.parameters,
        collect_artifact_body.velociraptor_org,
    )

    await record_audit_event(
        action=AuditAction.ARTIFACT_COLLECT,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        entity_type="agent",
        entity_id=collect_artifact_body.hostname,
        new_value={
            "artifact_name": collect_artifact_body.artifact_name,
            "velociraptor_id": collect_artifact_body.velociraptor_id,
            **(audit_values or {}),
        },
        request=request,
    )
    flow_id = await start_artifact_collection(collect_artifact_body, literal_values=literal_values, limits=limits)
    return StartedFlow(
        flow_id=flow_id,
        client_id=collect_artifact_body.velociraptor_id,
        org_id=collect_artifact_body.velociraptor_org,
        artifact=collect_artifact_body.artifact_name,
    )


#: The one artifact ``start_file_collection_as`` starts.
FILE_COLLECTOR = "Generic.Collectors.File"
SPEC_REFUSED = "not started: CoPilot could not build a collection spec that is exactly the requested file"


async def start_file_collection_as(
    current_user: User,
    hostname: str,
    os_name: str,
    canonical_path: str,
    request: Optional[Request],
    session: AsyncSession,
    pins: Mapping[str, str],
    limits: FlowLimits,
    audit_values: Optional[Dict[str, Any]] = None,
) -> StartedFlow:
    """One file, collected with ``Generic.Collectors.File`` for Talon (talon-analyst plan AP-6f, SPEC
    D107), started without waiting: the flow id back.

    ``start_collection_as``'s host checks (the caller's access to every row of the host, the one
    agent the name resolves to, its client and org), but not the host's artifact list or the
    analyst policy: the caller has made level 2's file checks (``talon_collections``), and the
    artifact's definitions are held to ``enforce_auto_run_definitions``. The spec and the root are
    built **literally** from the canonical path (``talon_file_paths.collection_spec``) and parsed back
    as Velociraptor will parse them: exactly one ``Glob`` row, which with the root is the path, else
    nothing starts. The ``ARTIFACT_COLLECT`` audit event names the path; then the flow starts with
    the pins (``FILE_PIN_VARIABLES``) and the limits.
    """
    await enforce_hostname_access(current_user, hostname, session)
    target = await resolve_target_host(session, current_user, hostname)
    client_id, org_id = velociraptor_target(target, hostname)
    await enforce_auto_run_definitions(FILE_COLLECTOR, org_id)
    try:
        spec, root = talon_file_paths.collection_spec(os_name, canonical_path)
        rows = talon_file_paths.spec_rows(spec)
        built = talon_file_paths.spec_path(os_name, root, rows[0]) if len(rows) == 1 else None
    except talon_file_paths.PathRefused:
        built = None
    if built != canonical_path:
        logger.error(f"Refused a file collection on {client_id}: the spec isn't exactly the requested path")
        raise HTTPException(status_code=400, detail=SPEC_REFUSED)
    await record_audit_event(
        action=AuditAction.ARTIFACT_COLLECT,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        entity_type="agent",
        entity_id=hostname,
        new_value={
            "artifact_name": FILE_COLLECTOR,
            "velociraptor_id": client_id,
            "file_path": canonical_path,
            **(audit_values or {}),
        },
        request=request,
    )
    flow_id = await start_file_collection(
        CollectFileBody(
            hostname=hostname,
            velociraptor_id=client_id,
            velociraptor_org=org_id,
            artifact_name=FILE_COLLECTOR,
            file=spec,
            root_disk=root,
        ),
        literal_values=True,
        pins=dict(pins),
        limits=limits,
    )
    return StartedFlow(flow_id=flow_id, client_id=client_id, org_id=org_id, artifact=FILE_COLLECTOR)


async def start_command_as(
    current_user: User,
    run_command_body: RunCommandBody,
    request: Optional[Request],
    session: AsyncSession,
    literal_values: bool = False,
) -> StartedFlow:
    """``/command``'s checks and its ``RESPONSE_COMMAND_EXECUTE`` audit event (the artifact and the
    client, never the command), once, then the command started without waiting: the flow id back.
    The route waits for it and reads its results after this; an approved Talon v2
    ``endpoint_command`` doesn't (talon-analyst D84 a). The caller's role is the route's
    ``Security`` dependency (admin, responder), or D47 for Talon.

    `literal_values` (Talon v2): the command is passed exactly as written, not VQL-unescaped as
    ``/command``'s clients expect, so what runs is what the approver read.
    """
    # A responder is scoped to their customers (#1219): the host is named in the body.
    await enforce_hostname_access(current_user, run_command_body.hostname, session)
    target = await resolve_target_host(session, current_user, run_command_body.hostname)
    result = await get_all_artifacts_for_hostname(run_command_body.hostname, session)
    artifact_names = [artifact.name for artifact in result.artifacts]
    if run_command_body.artifact_name not in artifact_names:
        raise HTTPException(
            status_code=400,
            detail=f"Artifact name {run_command_body.artifact_name.value} does not apply for hostname {run_command_body.hostname} or does not exist",
        )
    # Add the velociraptor_id to the run_command_body object
    run_command_body.velociraptor_id, run_command_body.velociraptor_org = velociraptor_target(target, run_command_body.hostname)
    artifact = getattr(run_command_body.artifact_name, "value", run_command_body.artifact_name)
    await record_audit_event(
        action=AuditAction.RESPONSE_COMMAND_EXECUTE,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        entity_type="agent",
        entity_id=run_command_body.hostname,
        # Record the artifact + host only; the raw command is intentionally NOT stored.
        new_value={
            "artifact_name": artifact,
            "velociraptor_id": run_command_body.velociraptor_id,
        },
        request=request,
    )
    flow_id = await start_remote_command(run_command_body, literal=literal_values)
    return StartedFlow(
        flow_id=flow_id,
        client_id=run_command_body.velociraptor_id,
        org_id=run_command_body.velociraptor_org,
        artifact=artifact,
    )


@velociraptor_artifacts_router.get(
    "",
    response_model=ArtifactsResponse,
    description="Get all artifacts",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_all_artifacts() -> ArtifactsResponse:
    """
    Retrieve all artifacts.

    Returns:
        ArtifactsResponse: The response containing all artifacts.
    """
    logger.info("Fetching all artifacts")
    return await get_artifacts()


@velociraptor_artifacts_router.get(
    "/{os_prefix}",
    response_model=ArtifactsResponse,
    description="Get all artifacts for a specific OS prefix",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_all_artifacts_for_os_prefix(
    os_prefix: str = Depends(verify_os_prefix_exists),
) -> ArtifactsResponse:
    """
    Fetches all artifacts for a specific OS prefix.

    Args:
        os_prefix (str): The OS prefix to filter the artifacts.

    Returns:
        ArtifactsResponse: The response containing the success status, message, and artifacts.
    """
    logger.info(f"Fetching all artifacts for OS prefix {os_prefix}")
    # Get all the artifacts names that begin with the OS prefix
    artifacts = await get_artifacts()
    artifacts = artifacts.artifacts
    # Match artifacts that start with the OS prefix OR start with "Custom." followed by the OS prefix
    artifacts_for_os_prefix = [
        artifact for artifact in artifacts if artifact.name.startswith(os_prefix) or artifact.name.startswith(f"Custom.{os_prefix}")
    ]
    return ArtifactsResponse(
        success=True,
        message=f"All artifacts for OS prefix {os_prefix} retrieved",
        artifacts=artifacts_for_os_prefix,
    )


@velociraptor_artifacts_router.get(
    "/artifact/{artifact_name}",
    response_model=ArtifactsResponse,
    description="Get a specific artifact by name",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_artifact_by_name_route(artifact_name: str) -> ArtifactsResponse:
    """
    Retrieve a specific artifact by its name.

    Args:
        artifact_name (str): The name of the artifact to retrieve.

    Returns:
        ArtifactsResponse: The response containing the specific artifact.
    """
    logger.info(f"Fetching artifact by name: {artifact_name}")
    return await get_artifact_by_name(artifact_name)


@velociraptor_artifacts_router.get(
    "/artifact/{artifact_name}/parameters/{parameter_prefix}",
    response_model=ArtifactParametersResponse,
    description="Get parameters from an artifact that match a specific prefix",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_artifact_parameters_by_prefix(artifact_name: str, parameter_prefix: str) -> ArtifactParametersResponse:
    """
    Retrieve parameters from a specific artifact that start with the given prefix.

    Args:
        artifact_name (str): The name of the artifact to retrieve parameters from.
        parameter_prefix (str): The prefix to filter parameters by (e.g., "T1552.001").

    Returns:
        ArtifactParametersResponse: The response containing matching parameters.
    """
    logger.info(f"Fetching parameters with prefix '{parameter_prefix}' from artifact '{artifact_name}'")
    return await get_artifact_parameters_by_prefix_service(artifact_name, parameter_prefix)


@velociraptor_artifacts_router.get(
    "/hostname/{hostname}",
    response_model=ArtifactsResponse,
    description="Get all artifacts for a specific host's OS prefix",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_host_artifacts_route(
    hostname: str,
    agent_id: Optional[str] = Query(None, description="The host's agent, when several hosts have this name"),
    customer_code: Optional[str] = Query(None, description="With agent_id: the agent's customer"),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ArtifactsResponse:
    """
    Retrieve all artifacts for a specific host's OS prefix.

    Args:
        hostname (str): The hostname of the host.
        agent_id (str): The host's agent, when several hosts have this name.
        customer_code (str): With agent_id, the agent's customer.
        current_user (User): The authenticated user.
        session (AsyncSession): The database session.

    Returns:
        ArtifactsResponse: The response containing the retrieved artifacts.
    """
    if agent_id is not None:
        agent = await require_agent(session, current_user, agent_id, customer_code=customer_code, hostname=hostname)
        return await get_all_artifacts_for_agent(agent)
    await enforce_hostname_access(current_user, hostname, session)
    return await get_all_artifacts_for_hostname(hostname, session)


async def get_all_artifacts_for_hostname(hostname: str, session: AsyncSession) -> ArtifactsResponse:
    """The artifacts for the OS of the agent with this host name."""
    logger.info(f"Fetching all artifacts for hostname {hostname}")

    # Asynchronous query to find the agent
    agent_result = await session.execute(
        select(Agents).filter(Agents.hostname == hostname),
    )
    agent = agent_result.scalars().first()

    if not agent:
        raise HTTPException(
            status_code=404,
            detail=f"Agent with hostname {hostname} not found",
        )

    return await get_all_artifacts_for_agent(agent)


async def get_all_artifacts_for_agent(agent: Agents) -> ArtifactsResponse:
    """The artifacts for the agent's OS."""
    os_prefix = get_os_prefix_from_os_name(os_name=agent.os.lower())
    if not os_prefix:
        raise HTTPException(
            status_code=404,
            detail=f"OS prefix of {agent.os.lower()} for hostname {agent.hostname} not found",
        )

    # Assuming get_all_artifacts_for_os_prefix is an async function
    result = await get_all_artifacts_for_os_prefix(os_prefix)

    return ArtifactsResponse(
        success=True,
        message=f"All available artifacts that can be ran for hostname {agent.hostname} retrieved",
        artifacts=result.artifacts,
    )


@velociraptor_artifacts_router.post(
    "/collect",
    response_model=CollectArtifactResponse,
    description="Run an analyzer",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def collect_artifact(
    collect_artifact_body: CollectArtifactBody,
    request: Request,
    agent_id: Annotated[Optional[str], Query(description="The host's agent, when several hosts have this name")] = None,
    customer_code: Annotated[Optional[str], Query(description="With agent_id: the agent's customer")] = None,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CollectArtifactResponse:
    """
    Collects an artifact for a given hostname.

    A host name that several agents answer to is refused, unless ``agent_id`` (with ``customer_code``)
    says which of them: the results are then filed under that agent.

    Args:
        collect_artifact_body (CollectArtifactBody): The request body containing the hostname and artifact name.
        agent_id (str): The host's agent, when several hosts have this name.
        customer_code (str): With agent_id, the agent's customer.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CollectArtifactResponse: The response containing the collected artifact.
    """
    logger.info(f"Received request to collect artifact {collect_artifact_body}")
    agent = None
    if agent_id is not None:
        await refuse_talon_service_account(current_user, session)
        agent = await require_agent(
            session,
            current_user,
            agent_id,
            customer_code=customer_code,
            hostname=collect_artifact_body.hostname,
        )
    started = await start_collection_as(current_user, collect_artifact_body, request, session, target=agent)
    return await finish_artifact_collection(collect_artifact_body, started.flow_id, session, agent=agent)


@velociraptor_artifacts_router.post(
    "/command",
    response_model=RunCommandResponse,
    description="Run a remote command",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "responder")), Depends(refuse_talon_service_account_dependency)],
)
async def run_command(
    run_command_body: RunCommandBody,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> RunCommandResponse:
    """
    Run a remote command.

    Args:
        run_command_body (RunCommandBody): The request body containing the command details.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        RunCommandResponse: The response containing the result of the command execution.
    """
    # Never the command itself in a log (or the audit): the artifact and the host only.
    logger.info(
        f"Received request to run {getattr(run_command_body.artifact_name, 'value', run_command_body.artifact_name)} on {run_command_body.hostname}",
    )
    started = await start_command_as(current_user, run_command_body, request, session)
    return await finish_remote_command(run_command_body, started.flow_id)


@velociraptor_artifacts_router.post(
    "/quarantine",
    response_model=QuarantineResponse,
    description="Quarantine a host, or release it (action=remove_quarantine)",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "responder")), Depends(refuse_talon_service_account_dependency)],
)
async def quarantine(
    quarantine_body: QuarantineBody,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> QuarantineResponse:
    """
    Quarantine a host.

    Args:
        quarantine_body (QuarantineBody): The body of the request containing the hostname and artifact name.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        QuarantineResponse: The response containing the result of the quarantine operation.
    """
    logger.info(f"Received request to quarantine host {quarantine_body}")
    # A responder is scoped to their customers (#1219): the host is named in the body.
    await enforce_hostname_access(current_user, quarantine_body.hostname, session)
    target = await resolve_target_host(session, current_user, quarantine_body.hostname)
    result = await get_all_artifacts_for_hostname(quarantine_body.hostname, session)
    artifact_names = [artifact.name for artifact in result.artifacts]
    # Resolve any configured custom-artifact override (e.g.
    # Custom.Linux.Remediation.Quarantine) BEFORE validating existence, so we
    # check that the artifact CoPilot will actually invoke is present on the host
    # rather than the built-in name it replaces. See issue #913.
    effective_artifact = resolve_quarantine_artifact(quarantine_body.artifact_name)
    if effective_artifact not in artifact_names:
        raise HTTPException(
            status_code=400,
            detail=f"Artifact name {effective_artifact} does not apply for hostname {quarantine_body.hostname} or does not exist",
        )
    quarantine_body.artifact_name = effective_artifact
    # Add the velociraptor_id to the run_command_body object
    # Add the velociraptor_id to the quarantine_body object
    quarantine_body.velociraptor_id, quarantine_body.velociraptor_org = velociraptor_target(target, quarantine_body.hostname)

    # Quarantine the host
    quarantine_response = await quarantine_host(quarantine_body)

    # If the host was successfully quarantined, update the database
    await update_agent_quarantine_status(session, quarantine_body, quarantine_response)

    await record_audit_event(
        action=AuditAction.RESPONSE_QUARANTINE,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        entity_type="agent",
        entity_id=quarantine_body.hostname,
        new_value={
            "action": getattr(quarantine_body.action, "value", quarantine_body.action),
            "artifact_name": quarantine_body.artifact_name,
            "velociraptor_id": quarantine_body.velociraptor_id,
        },
        request=request,
    )

    return quarantine_response


# Add this new route after the existing collect_file route


@velociraptor_artifacts_router.post(
    "/collect/file/agent/{agent_id}",
    response_model=CollectArtifactResponse,
    description="Collect a file from an agent using agent ID",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_dependency),
    ],
)
async def collect_file_by_agent_id(
    agent_id: str,
    collect_file_body: FileCollectionBody,
    customer_code: Optional[str] = Query(None, description="The agent's customer: an agent id is unique per Wazuh manager only"),
    hostname: Optional[str] = Query(None, description="The agent's host name, when one customer has more than one agent with this id"),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CollectArtifactResponse:
    """
    Collects a file from an agent using the agent ID.

    An agent ID is unique per Wazuh manager only: ``customer_code`` and ``hostname`` say which agent,
    and an ID that more than one of the caller's agents still answers is a 409.

    Args:
        agent_id (str): The agent ID to collect the file from.
        collect_file_body (FileCollectionBody): The request body containing file path and root disk.
        customer_code (str): The agent's customer.
        hostname (str): The agent's host name.
        current_user (User): The authenticated user.
        session (AsyncSession): The database session.

    Returns:
        CollectArtifactResponse: The response containing the collection status.

    Raises:
        HTTPException: If the agent is not found or velociraptor details are not available.
    """
    logger.info(f"Received request to collect file for agent ID {agent_id}")

    agent = await require_agent(session, current_user, agent_id, customer_code=customer_code, hostname=hostname)

    # Verify hostname exists
    if not agent.hostname:
        raise HTTPException(
            status_code=404,
            detail=f"Hostname for agent {agent_id} is not available",
        )

    # Verify velociraptor_id exists and is valid
    if not agent.velociraptor_id or agent.velociraptor_id == "n/a":
        raise HTTPException(
            status_code=404,
            detail=f"Velociraptor ID for agent {agent_id} is not available",
        )

    # Verify velociraptor_org exists
    if not agent.velociraptor_org:
        raise HTTPException(
            status_code=404,
            detail=f"Velociraptor ORG for agent {agent_id} is not available",
        )

    # Collect the agent os
    os_prefix = get_os_prefix_from_os_name(os_name=agent.os.lower())

    logger.info(f"OS prefix for agent ID {agent_id} is {os_prefix}")
    # Format the file path based on the OS
    original_file_path = collect_file_body.file
    formatted_file_path = format_file_path_for_os(original_file_path, os_prefix)

    logger.info(f"Original file path: '{original_file_path}'")
    logger.info(f"Formatted file path: '{formatted_file_path}'")

    # Update the file path in the request body
    collect_file_body.file = formatted_file_path
    return await run_file_collection(
        CollectFileBody(
            hostname=agent.hostname,
            velociraptor_id=agent.velociraptor_id,
            velociraptor_org=agent.velociraptor_org,
            artifact_name="Generic.Collectors.File",
            file=collect_file_body.file,
            root_disk=collect_file_body.root_disk,
        ),
        session,
        agent=agent,
    )
