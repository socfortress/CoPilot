import io
from typing import List
from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import File
from fastapi import Form
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import UploadFile
from fastapi import status
from fastapi.responses import StreamingResponse
from loguru import logger
from sqlalchemy import desc
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.services.agent_lookup import require_agents
from app.agents.services.agent_rows import file_rows
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_files_dependency,
)
from app.data_store.data_store_operations import delete_file
from app.data_store.data_store_operations import download_data_store
from app.data_store.data_store_operations import upload_file_to_datastore
from app.data_store.data_store_schema import AgentDataStoreData
from app.data_store.data_store_schema import AgentDataStoreListResponse
from app.data_store.data_store_schema import AgentDataStoreResponse
from app.data_store.data_store_schema import FileUploadResponse
from app.db.db_session import get_db
from app.db.universal_models import AgentDataStore
from app.db.universal_models import Agents
from app.middleware.customer_access import customer_access_handler

agent_data_store_router = APIRouter()

UPLOAD_ADMIN_ONLY = "Only an admin can upload to the data store"


# An agent id is unique per Wazuh manager only (#1414), so these routes take it as any of the caller's
# agents with that id. Which files are an agent's: ``agent_rows.file_rows``.


async def _files_of(agents: List[Agents], user: User, session: AsyncSession):
    """The condition picking the files of ``agents`` that ``user`` may see."""
    admin = "*" in await customer_access_handler.get_user_accessible_customers(user, session)
    return or_(*(file_rows(agent, admin=admin) for agent in agents))


async def _agent_file(agent_id: str, artifact_id: int, user: User, session: AsyncSession) -> AgentDataStore:
    """One file of the caller's agents with ``agent_id``; a 404 otherwise."""
    agents = await require_agents(session, user, agent_id)
    query = select(AgentDataStore).where(AgentDataStore.id == artifact_id, await _files_of(agents, user, session))
    artifact = (await session.execute(query)).scalars().first()
    if not artifact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Artifact {artifact_id} not found for agent {agent_id}",
        )
    return artifact


def _file_data(artifact: AgentDataStore, agent_id: str) -> AgentDataStoreData:
    """The file as a response shows it: with its agent's present Wazuh id, not the one it was collected
    under."""
    data = AgentDataStoreData.model_validate(artifact)
    data.agent_id = agent_id
    return data


async def _admin_only(current_user: User = Depends(AuthHandler().get_current_user)) -> None:
    """By the role in the database too: a token issued before a demotion still says admin."""
    if current_user.role_id != RoleEnum.admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=UPLOAD_ADMIN_ONLY)


@agent_data_store_router.post(
    "/upload",
    response_model=FileUploadResponse,
    description="Upload a file to any bucket of the data store, under any name. Admins only.",
    # An admin's alone (GHSA-6j26-wcv6-gp3f took it from portal users): the caller names the bucket and the
    # file, so this can write over any customer's files, and CoPilot's own. A feature that stores a file has a
    # route of its own, which checks whose it is, as the case files' upload does. No page uses this one.
    dependencies=[
        Depends(AuthHandler().require_any_scope("admin")),
        Depends(refuse_talon_service_account_files_dependency),
        Depends(_admin_only),
    ],
)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    bucket_name: str = Form(...),
    object_name: str = Form(...),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> FileUploadResponse:
    """
    Upload a file to the specified bucket and object path in the data store.

    Args:
        file: The file to upload
        bucket_name: The name of the bucket to upload to
        object_name: The object path/name within the bucket (e.g., "folder/subfolder/file.txt")

    Returns:
        FileUploadResponse with upload details
    """
    try:
        logger.info(f"Uploading file {file.filename} to bucket {bucket_name} as {object_name}")

        if not file.filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File name is required",
            )

        # Upload the file to MinIO
        upload_result = await upload_file_to_datastore(
            file=file,
            bucket_name=bucket_name,
            object_name=object_name,
        )
        await record_audit_event(
            action=AuditAction.DATASTORE_FILE_CREATE,
            actor_user_id=current_user.id,
            actor_username=current_user.username,
            entity_type="stored_file",
            entity_id=object_name[:256],
            new_value={key: upload_result[key] for key in ("bucket_name", "object_key", "file_name", "file_size", "file_hash")},
            request=request,
        )

        return FileUploadResponse(
            success=True,
            message=f"File {file.filename} uploaded successfully",
            bucket_name=upload_result["bucket_name"],
            object_key=upload_result["object_key"],
            file_name=upload_result["file_name"],
            file_size=upload_result["file_size"],
            file_hash=upload_result["file_hash"],
            content_type=upload_result.get("content_type"),
        )

    except Exception as e:
        logger.error(f"Failed to upload file: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload file: {str(e)}",
        )


@agent_data_store_router.get(
    "/agent/{agent_id}/artifacts",
    response_model=AgentDataStoreListResponse,
    description="List all artifact files for an agent",
    dependencies=[
        Depends(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def list_agent_artifacts(
    agent_id: str,
    flow_id: Optional[str] = None,
    customer_code: Optional[str] = Query(None, description="The agent's customer: an agent id is unique per Wazuh manager only"),
    hostname: Optional[str] = Query(None, description="The agent's host name, when one customer has more than one agent with this id"),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AgentDataStoreListResponse:
    """
    List all artifact collection files for a specific agent.
    Optionally filter by flow_id.

    Without `customer_code` and `hostname`, the files of every agent of the caller's customers with this id.
    """
    agents = await require_agents(session, current_user, agent_id, customer_code=customer_code, hostname=hostname)
    try:
        query = select(AgentDataStore).where(await _files_of(agents, current_user, session))

        if flow_id:
            query = query.where(AgentDataStore.flow_id == flow_id)

        query = query.order_by(desc(AgentDataStore.collection_time))

        result = await session.execute(query)
        artifacts = result.scalars().all()

        artifact_data = [_file_data(artifact, agent_id) for artifact in artifacts]

        return AgentDataStoreListResponse(
            success=True,
            message=f"Found {len(artifact_data)} artifacts for agent {agent_id}",
            data=artifact_data,
            total=len(artifact_data),
        )

    except Exception as e:
        logger.error(f"Failed to list agent artifacts: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list agent artifacts: {str(e)}",
        )


@agent_data_store_router.get(
    "/agent/{agent_id}/artifacts/{artifact_id}",
    response_model=AgentDataStoreResponse,
    description="Get details of a specific artifact file",
    dependencies=[
        Depends(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def get_agent_artifact_details(
    agent_id: str,
    artifact_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AgentDataStoreResponse:
    """Get details of a specific artifact collection file."""
    try:
        artifact = await _agent_file(agent_id, artifact_id, current_user, session)

        return AgentDataStoreResponse(
            success=True,
            message="Artifact details retrieved successfully",
            data=_file_data(artifact, agent_id),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get artifact details: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get artifact details: {str(e)}",
        )


@agent_data_store_router.get(
    "/agent/{agent_id}/artifacts/{artifact_id}/download",
    description="Download an artifact file",
    dependencies=[
        Depends(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def download_agent_artifact(
    agent_id: str,
    artifact_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Download a specific artifact collection file."""
    try:
        artifact = await _agent_file(agent_id, artifact_id, current_user, session)

        # Download from MinIO
        file_data = await download_data_store(artifact.bucket_name, artifact.object_key)

        return StreamingResponse(
            io.BytesIO(file_data),
            media_type=artifact.content_type,
            headers={
                "Content-Disposition": f"attachment; filename={artifact.file_name}",
                "Content-Length": str(artifact.file_size),
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to download artifact: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to download artifact: {str(e)}",
        )


@agent_data_store_router.delete(
    "/agent/{agent_id}/artifacts/{artifact_id}",
    description="Delete an artifact file",
    dependencies=[
        Depends(AuthHandler().require_any_scope("admin")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def delete_agent_artifact(
    agent_id: str,
    artifact_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Delete a specific artifact collection file."""
    try:
        artifact = await _agent_file(agent_id, artifact_id, current_user, session)

        # Delete from MinIO
        await delete_file(artifact.bucket_name, artifact.object_key)

        # Delete from database
        await session.delete(artifact)
        await session.commit()

        logger.info(f"Deleted artifact {artifact_id} for agent {agent_id}")

        return {
            "success": True,
            "message": f"Artifact {artifact_id} deleted successfully",
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete artifact: {e}")
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete artifact: {str(e)}",
        )
