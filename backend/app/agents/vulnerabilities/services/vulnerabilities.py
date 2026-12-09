import asyncio
import csv
import hashlib
import io
import json
from collections import Counter
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import desc
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import report_contexts
from app.agents.asset_context.services.asset_context import report_tags
from app.agents.vulnerabilities.schema.vulnerabilities import (
    AgentVulnerabilitiesResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import AgentVulnerabilityOut
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityReportGenerateRequest,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityReportGenerateResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityReportListResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityReportResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilitySearchItem
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilityStatsResponse
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilitySyncResponse
from app.agents.vulnerabilities.schema.vulnerabilities import WazuhVulnerabilityData
from app.agents.vulnerabilities.services.findings import NO_SCORES
from app.agents.vulnerabilities.services.findings import FindingFilters
from app.agents.vulnerabilities.services.findings import export_findings
from app.agents.vulnerabilities.services.findings import finding
from app.agents.vulnerabilities.services.findings import resolve_scope
from app.auth.models.users import User
from app.connectors.wazuh_indexer.utils.universal import collect_indices
from app.connectors.wazuh_indexer.utils.universal import (
    create_wazuh_indexer_client_async,
)
from app.csv_utils import csv_cell
from app.data_store.data_store_operations import store_file_in_minio
from app.db.universal_models import Agents
from app.db.universal_models import AgentVulnerabilities
from app.db.universal_models import Customers
from app.db.universal_models import VulnerabilityReport
from app.middleware.customer_access import customer_access_handler
from app.threat_intel.services import epss_scores


def process_wazuh_document(document: Dict[str, Any]) -> WazuhVulnerabilityData:
    """
    Process a single Wazuh vulnerability document from Indexer

    Args:
        document: Raw document from Wazuh Indexer index

    Returns:
        WazuhVulnerabilityData: Processed vulnerability data
    """
    logger.info(f"Processing vulnerability document ID: {document.get('_id', 'unknown')}")
    try:
        source = document.get("_source", {})
        vuln_data = source.get("vulnerability", {})
        package_data = source.get("package", {})
        score_data = vuln_data.get("score", {})

        # Parse detected_at timestamp
        detected_at_str = vuln_data.get("detected_at")
        detected_at = datetime.fromisoformat(detected_at_str.replace("Z", "+00:00")) if detected_at_str else datetime.utcnow()

        # Parse published_at timestamp if available
        published_at_str = vuln_data.get("published_at")
        published_at = None
        if published_at_str:
            try:
                published_at = datetime.fromisoformat(published_at_str.replace("Z", "+00:00"))
            except ValueError:
                logger.warning(f"Could not parse published_at: {published_at_str}")

        # Parse and limit references to first 5 items if comma-separated
        references_raw = vuln_data.get("reference")
        references = None
        if references_raw:
            if isinstance(references_raw, str) and "," in references_raw:
                # Split by comma, take first 5 items, and rejoin
                reference_list = [ref.strip() for ref in references_raw.split(",")]
                references = ", ".join(reference_list[:5])
            else:
                references = str(references_raw)

            # Also ensure the references field doesn't exceed database column limit (2048 chars)
            if len(references) > 2048:
                references = references[:2045] + "..."

        return WazuhVulnerabilityData(
            cve_id=vuln_data.get("id", "UNKNOWN_CVE"),
            severity=vuln_data.get("severity", "UNKNOWN"),
            title=package_data.get("name", "Unknown Package"),
            references=references,
            detected_at=detected_at,
            published_at=published_at,
            base_score=score_data.get("base"),
            package_name=package_data.get("name"),
            package_version=package_data.get("version"),
            package_architecture=package_data.get("architecture"),
        )
    except Exception as e:
        logger.error(f"Error processing vulnerability document: {e}")
        logger.error(f"Document: {document}")
        raise


async def get_vulnerabilities_indices() -> List[str]:
    """Get all vulnerability indices from Wazuh Indexer"""
    try:
        indices = await collect_indices(all_indices=True)
        vuln_indices = [index for index in indices.indices_list if index.startswith("wazuh-states-vulnerabilities")]
        logger.info(f"Found {len(vuln_indices)} vulnerability indices")
        return vuln_indices
    except Exception as e:
        logger.error(f"Error collecting vulnerability indices: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to collect vulnerability indices: {e}")


async def fetch_vulnerabilities_from_indexer(
    agent_name: Optional[str] = None,
    customer_code: Optional[str] = None,
    severity_filter: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Fetch vulnerabilities from Wazuh Indexer indices

    Args:
        agent_name: Optional agent name filter
        customer_code: Optional customer code filter (used for index filtering)
        severity_filter: Optional list of severities to filter by

    Returns:
        List of vulnerability documents
    """
    es_client = None
    try:
        es_client = await create_wazuh_indexer_client_async("Wazuh-Indexer")
        indices = await get_vulnerabilities_indices()

        if not indices:
            logger.warning("No vulnerability indices found")
            return []

        vulnerabilities = []

        # Build query
        query = {"query": {"bool": {"must": []}}}

        if agent_name:
            query["query"]["bool"]["must"].append({"match": {"agent.name": agent_name}})

        if severity_filter:
            query["query"]["bool"]["must"].append({"terms": {"vulnerability.severity": severity_filter}})

        # If no filters, match all
        if not query["query"]["bool"]["must"]:
            query = {"query": {"match_all": {}}}

        # Search across all vulnerability indices
        for index in indices:
            try:
                # Use scroll for large result sets
                page = await es_client.search(index=index, body=query, scroll="2m", size=1000)
                scroll_id = page["_scroll_id"]
                scroll_size = len(page["hits"]["hits"])

                vulnerabilities.extend(page["hits"]["hits"])

                # Continue scrolling through results
                while scroll_size > 0:
                    page = await es_client.scroll(scroll_id=scroll_id, scroll="2m")
                    scroll_id = page["_scroll_id"]
                    scroll_size = len(page["hits"]["hits"])
                    vulnerabilities.extend(page["hits"]["hits"])

                # Clear the scroll context when done with this index
                try:
                    await es_client.clear_scroll(scroll_id=scroll_id)
                except Exception as clear_error:
                    logger.warning(f"Could not clear scroll context: {clear_error}")

            except Exception as index_error:
                logger.error(f"Error querying index {index}: {index_error}")
                continue

        logger.info(f"Fetched {len(vulnerabilities)} vulnerabilities from Indexer")
        return vulnerabilities

    except Exception as e:
        logger.error(f"Error fetching vulnerabilities from Indexer: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch vulnerabilities: {e}")
    finally:
        # Ensure the Elasticsearch client session is properly closed
        if es_client:
            try:
                await es_client.close()
            except Exception as close_error:
                logger.warning(f"Error closing Elasticsearch client: {close_error}")


async def get_agent_by_name(db_session: AsyncSession, agent_name: str) -> Optional[Agents]:
    """Get agent from database by hostname/name"""
    try:
        result = await db_session.execute(select(Agents).filter(Agents.hostname == agent_name))
        return result.scalars().first()
    except Exception as e:
        logger.error(f"Error fetching agent {agent_name}: {e}")
        return None


async def _sync_vulnerabilities_bulk_mode(
    db_session: AsyncSession,
    agent_id: str,
    agent_name: str,
    customer_code: str,
    vulnerability_docs: List[Dict[str, Any]],
) -> "VulnerabilitySyncResponse":
    """
    Ultra-fast bulk mode for processing large numbers of vulnerabilities.
    Uses SQLAlchemy bulk operations for maximum performance.
    """
    from app.agents.vulnerabilities.schema.vulnerabilities import (
        VulnerabilitySyncResponse,
    )

    try:
        logger.info(f"BULK MODE: Processing {len(vulnerability_docs)} vulnerabilities for agent {agent_name}")

        # Process all documents first
        processed_vulns = []
        errors = []

        for doc in vulnerability_docs:
            try:
                vuln_data = process_wazuh_document(doc)
                processed_vulns.append(vuln_data)
            except Exception as doc_error:
                error_msg = f"Error processing vulnerability {doc.get('_id', 'unknown')}: {doc_error}"
                logger.error(error_msg)
                errors.append(error_msg)

        if not processed_vulns:
            return VulnerabilitySyncResponse(
                success=True,
                message=f"No valid vulnerabilities to process for agent {agent_name}",
                synced_count=0,
                errors=errors,
            )

        # Get existing vulnerabilities for comparison
        existing_vulns_result = await db_session.execute(select(AgentVulnerabilities).filter(AgentVulnerabilities.agent_id == agent_id))
        existing_vulns = existing_vulns_result.scalars().all()

        # Create lookup for existing vulnerabilities
        existing_lookup = {}
        for vuln in existing_vulns:
            key = f"{vuln.cve_id}_{vuln.package_name or 'None'}"
            existing_lookup[key] = vuln

        # Prepare bulk operations
        new_vulnerabilities = []
        update_data = []

        for vuln_data in processed_vulns:
            key = f"{vuln_data.cve_id}_{vuln_data.package_name or 'None'}"

            if key in existing_lookup:
                # Prepare for bulk update
                existing_vuln = existing_lookup[key]
                update_data.append(
                    {
                        "id": existing_vuln.id,
                        "severity": vuln_data.severity,
                        "title": vuln_data.title,
                        "references": vuln_data.references,
                        "discovered_at": vuln_data.detected_at,
                        "epss_score": str(vuln_data.base_score)
                        if hasattr(vuln_data, "base_score") and vuln_data.base_score
                        else existing_vuln.epss_score,
                        "package_name": vuln_data.package_name,
                    },
                )
            else:
                # Prepare for bulk insert
                new_vuln = AgentVulnerabilities.create_from_model(
                    vulnerability_data=vuln_data,
                    agent_id=agent_id,
                    customer_code=customer_code,
                )
                new_vulnerabilities.append(new_vuln)

        # Execute bulk operations
        inserted_count = 0
        updated_count = 0

        if new_vulnerabilities:
            db_session.add_all(new_vulnerabilities)
            inserted_count = len(new_vulnerabilities)
            logger.info(f"BULK MODE: Prepared {inserted_count} new vulnerabilities for insertion")

        if update_data:
            # Use bulk update for existing vulnerabilities
            from sqlalchemy import update

            for data in update_data:
                stmt = (
                    update(AgentVulnerabilities)
                    .where(AgentVulnerabilities.id == data["id"])
                    .values(
                        {
                            "severity": data["severity"],
                            "title": data["title"],
                            "references": data["references"],
                            "discovered_at": data["discovered_at"],
                            "epss_score": data["epss_score"],
                            "package_name": data["package_name"],
                        },
                    )
                )
                await db_session.execute(stmt)
            updated_count = len(update_data)
            logger.info(f"BULK MODE: Executed {updated_count} vulnerability updates")

        # Single commit for all operations
        await db_session.commit()

        total_synced = inserted_count + updated_count
        logger.info(f"BULK MODE: Successfully synced {total_synced} vulnerabilities ({inserted_count} new, {updated_count} updated)")

        return VulnerabilitySyncResponse(
            success=True,
            message=f"BULK MODE: Successfully synced {total_synced} vulnerabilities for agent {agent_name} ({inserted_count} new, {updated_count} updated)",
            synced_count=total_synced,
            errors=errors,
        )

    except Exception as e:
        await db_session.rollback()
        logger.error(f"BULK MODE: Error syncing vulnerabilities for agent {agent_name}: {e}")
        return VulnerabilitySyncResponse(
            success=False,
            message=f"BULK MODE: Failed to sync vulnerabilities for agent {agent_name}: {e}",
            synced_count=0,
            errors=[str(e)],
        )


async def sync_vulnerabilities_for_agent(
    db_session: AsyncSession,
    agent_name: str,
    customer_code: Optional[str] = None,
    batch_size: int = 100,
    use_bulk_mode: bool = False,
) -> VulnerabilitySyncResponse:
    """
    Sync vulnerabilities for a specific agent

    Args:
        db_session: Database session to use
        agent_name: Name of the agent to sync vulnerabilities for
        customer_code: Optional customer code override
        batch_size: Number of vulnerabilities to process in each batch (default: 100)
        use_bulk_mode: If True, use ultra-fast bulk operations (default: False)

    Returns:
        VulnerabilitySyncResponse with sync results
    """
    try:
        # Get agent from database using the session
        result = await db_session.execute(select(Agents).filter(Agents.hostname == agent_name))
        agent = result.scalars().first()

        if not agent:
            return VulnerabilitySyncResponse(
                success=False,
                message=f"Agent {agent_name} not found in database",
                synced_count=0,
                errors=[f"Agent {agent_name} not found"],
            )

        # Use agent's customer code if not provided
        if not customer_code:
            customer_code = agent.customer_code

        # Cache agent values to prevent lazy loading issues in the loop
        agent_id = agent.agent_id

        # Fetch vulnerabilities from Indexer
        vulnerability_docs = await fetch_vulnerabilities_from_indexer(agent_name=agent_name)

        logger.info(f"Fetched {len(vulnerability_docs)} vulnerabilities for agent {agent_name}")

        if not vulnerability_docs:
            return VulnerabilitySyncResponse(
                success=True,
                message=f"No vulnerabilities found for agent {agent_name}",
                synced_count=0,
                errors=[],
            )

        synced_count = 0
        errors = []

        # Choose processing mode based on use_bulk_mode flag
        if use_bulk_mode:
            logger.info(f"Using BULK MODE for {len(vulnerability_docs)} vulnerabilities for agent {agent_name}")
            return await _sync_vulnerabilities_bulk_mode(db_session, agent_id, agent_name, customer_code, vulnerability_docs)

        # OPTIMIZATION: Process vulnerabilities in batches for better performance
        logger.info(f"Using BATCH MODE (batch_size={batch_size}) for {len(vulnerability_docs)} vulnerabilities for agent {agent_name}")

        # First, get all existing vulnerabilities for this agent to do bulk comparison
        logger.info(f"Fetching existing vulnerabilities for agent {agent_name} for comparison")
        existing_vulns_result = await db_session.execute(select(AgentVulnerabilities).filter(AgentVulnerabilities.agent_id == agent_id))
        existing_vulns = existing_vulns_result.scalars().all()

        # Create a lookup dictionary for fast comparison (agent_id + cve_id + package_name)
        existing_vulns_lookup = {}
        for vuln in existing_vulns:
            key = f"{vuln.agent_id}_{vuln.cve_id}_{vuln.package_name or 'None'}"
            existing_vulns_lookup[key] = vuln

        logger.info(f"Found {len(existing_vulns_lookup)} existing vulnerabilities for agent {agent_name}")

        # Process vulnerabilities in batches
        for batch_start in range(0, len(vulnerability_docs), batch_size):
            batch_end = min(batch_start + batch_size, len(vulnerability_docs))
            batch_docs = vulnerability_docs[batch_start:batch_end]

            logger.info(
                f"Processing batch {batch_start // batch_size + 1}: vulnerabilities {batch_start + 1}-{batch_end} of {len(vulnerability_docs)} for agent {agent_name}",
            )

            try:
                batch_updates = []
                batch_inserts = []
                batch_errors = []

                # Process each document in the batch
                for i, doc in enumerate(batch_docs):
                    try:
                        # Process the vulnerability document
                        vuln_data = process_wazuh_document(doc)

                        # Create lookup key
                        lookup_key = f"{agent_id}_{vuln_data.cve_id}_{vuln_data.package_name or 'None'}"

                        if lookup_key in existing_vulns_lookup:
                            # Update existing vulnerability
                            existing_vuln = existing_vulns_lookup[lookup_key]
                            existing_vuln.severity = vuln_data.severity
                            existing_vuln.title = vuln_data.title
                            existing_vuln.references = vuln_data.references
                            existing_vuln.discovered_at = vuln_data.detected_at
                            if hasattr(vuln_data, "base_score") and vuln_data.base_score:
                                existing_vuln.epss_score = str(vuln_data.base_score)
                            if hasattr(vuln_data, "package_name"):
                                existing_vuln.package_name = vuln_data.package_name

                            db_session.add(existing_vuln)
                            batch_updates.append(vuln_data.cve_id)
                        else:
                            # Create new vulnerability record
                            new_vuln = AgentVulnerabilities.create_from_model(
                                vulnerability_data=vuln_data,
                                agent_id=agent_id,
                                customer_code=customer_code,
                            )
                            db_session.add(new_vuln)
                            batch_inserts.append(vuln_data.cve_id)

                            # Add to lookup to avoid duplicates within the same batch
                            existing_vulns_lookup[lookup_key] = new_vuln

                    except Exception as doc_error:
                        error_msg = f"Error processing vulnerability {doc.get('_id', 'unknown')}: {doc_error}"
                        logger.error(error_msg)
                        batch_errors.append(error_msg)
                        continue

                # Commit the entire batch at once
                await db_session.commit()

                batch_synced = len(batch_updates) + len(batch_inserts)
                synced_count += batch_synced
                errors.extend(batch_errors)

                logger.info(
                    f"Batch {batch_start // batch_size + 1} completed: {len(batch_updates)} updates, {len(batch_inserts)} inserts, {len(batch_errors)} errors",
                )

            except Exception as batch_error:
                await db_session.rollback()
                error_msg = f"Error processing batch {batch_start}-{batch_end}: {batch_error}"
                logger.error(error_msg)
                errors.append(error_msg)
                continue

        return VulnerabilitySyncResponse(
            success=True,
            message=f"Successfully synced {synced_count} vulnerabilities for agent {agent_name} ({len(errors)}",
            synced_count=synced_count,
            errors=errors,
        )

    except Exception as e:
        await db_session.rollback()
        logger.error(f"Error syncing vulnerabilities for agent {agent_name}: {e}")
        return VulnerabilitySyncResponse(
            success=False,
            message=f"Failed to sync vulnerabilities for agent {agent_name}: {e}",
            synced_count=0,
            errors=[str(e)],
        )


async def sync_all_vulnerabilities(
    db_session: AsyncSession,
    customer_code: Optional[str] = None,
    batch_size: int = 100,
    use_bulk_mode: bool = False,
) -> VulnerabilitySyncResponse:
    """
    Sync vulnerabilities for all agents or agents of a specific customer with performance options

    Args:
        db_session: Database session to use
        customer_code: Optional customer code to filter agents by.
                      If None, syncs vulnerabilities for all agents in database.
        batch_size: Number of vulnerabilities to process in each batch (default: 100)
        use_bulk_mode: Use ultra-fast bulk operations for large datasets (default: False)

    Returns:
        VulnerabilitySyncResponse with sync results
    """
    try:
        mode_info = "bulk mode" if use_bulk_mode else f"batch mode (size: {batch_size})"
        logger.info(f"Starting bulk vulnerability sync for customer: {customer_code or 'all agents'} using {mode_info}")

        # Build query to get agents using the session
        if customer_code:
            query = select(Agents).filter(Agents.customer_code == customer_code)
        else:
            query = select(Agents)

        # Execute query using the session
        result = await db_session.execute(query)
        agents = result.scalars().all()

        if not agents:
            message = "No agents found" + (f" for customer {customer_code}" if customer_code else " in database")
            return VulnerabilitySyncResponse(success=True, message=message, synced_count=0, errors=[])

        total_synced = 0
        all_errors = []

        # Process each agent synchronously to maintain session consistency
        for agent in agents:
            # Cache agent values to prevent lazy loading issues
            agent_hostname = agent.hostname
            agent_customer_code = agent.customer_code

            if not agent_hostname:
                continue

            try:
                logger.info(f"Starting sync for agent: {agent_hostname} using {mode_info}")
                result = await sync_vulnerabilities_for_agent(
                    db_session=db_session,
                    agent_name=agent_hostname,
                    customer_code=agent_customer_code,
                    batch_size=batch_size,
                    use_bulk_mode=use_bulk_mode,
                )

                total_synced += result.synced_count
                all_errors.extend(result.errors)

            except Exception as agent_error:
                error_msg = f"Error syncing agent {agent_hostname}: {agent_error}"
                logger.error(error_msg)
                all_errors.append(error_msg)

        success_message = f"Completed vulnerability sync for {len(agents)} agents using {mode_info}"
        if customer_code:
            success_message += f" (customer: {customer_code})"
        else:
            success_message += " (all agents in database)"

        return VulnerabilitySyncResponse(success=True, message=success_message, synced_count=total_synced, errors=all_errors)

    except Exception as e:
        logger.error(f"Error in bulk vulnerability sync: {e}")
        return VulnerabilitySyncResponse(success=False, message=f"Failed to sync vulnerabilities: {e}", synced_count=0, errors=[str(e)])


async def get_vulnerabilities_by_agent(
    db_session: AsyncSession,
    agent_id: str,
    severity_filter: Optional[List[str]] = None,
) -> AgentVulnerabilitiesResponse:
    """
    Get vulnerabilities for a specific agent from database

    Args:
        db_session: Database session to use
        agent_id: Agent ID to get vulnerabilities for
        severity_filter: Optional list of severities to filter by

    Returns:
        AgentVulnerabilitiesResponse with vulnerabilities
    """
    try:
        query = select(AgentVulnerabilities).filter(AgentVulnerabilities.agent_id == agent_id)

        if severity_filter:
            query = query.filter(AgentVulnerabilities.severity.in_(severity_filter))

        result = await db_session.execute(query)
        vulnerabilities = result.scalars().all()

        vuln_list = [
            AgentVulnerabilityOut(
                id=vuln.id,
                cve_id=vuln.cve_id,
                severity=vuln.severity,
                title=vuln.title,
                references=vuln.references,
                status=vuln.status,
                discovered_at=vuln.discovered_at,
                remediated_at=vuln.remediated_at,
                epss_score=vuln.epss_score,
                epss_percentile=vuln.epss_percentile,
                package_name=vuln.package_name,
                agent_id=vuln.agent_id,
                customer_code=vuln.customer_code,
            )
            for vuln in vulnerabilities
        ]

        return AgentVulnerabilitiesResponse(
            vulnerabilities=vuln_list,
            success=True,
            message=f"Retrieved {len(vuln_list)} vulnerabilities for agent {agent_id}",
            total_count=len(vuln_list),
        )

    except Exception as e:
        logger.error(f"Error getting vulnerabilities for agent {agent_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get vulnerabilities for agent {agent_id}: {e}")


async def get_vulnerability_statistics(
    db_session: AsyncSession,
    customer_code: Optional[str] = None,
    accessible_customers: Optional[List[str]] = None,
) -> VulnerabilityStatsResponse:
    """
    Get vulnerability statistics

    Args:
        db_session: Database session to use
        customer_code: Optional customer code to filter by

    Returns:
        VulnerabilityStatsResponse with statistics
    """
    try:
        query = select(AgentVulnerabilities)
        if customer_code:
            query = query.filter(AgentVulnerabilities.customer_code == customer_code)
        elif accessible_customers is not None and "*" not in accessible_customers:
            # Unfiltered stats must still be bounded by the caller's tenants.
            query = query.filter(AgentVulnerabilities.customer_code.in_(accessible_customers))

        result = await db_session.execute(query)
        vulnerabilities = result.scalars().all()

        # Calculate statistics
        total = len(vulnerabilities)
        critical = sum(1 for v in vulnerabilities if v.severity.lower() == "critical")
        high = sum(1 for v in vulnerabilities if v.severity.lower() == "high")
        medium = sum(1 for v in vulnerabilities if v.severity.lower() == "medium")
        low = sum(1 for v in vulnerabilities if v.severity.lower() == "low")

        # Group by customer if no specific customer requested
        by_customer = {}
        if not customer_code:
            for vuln in vulnerabilities:
                if vuln.customer_code:
                    by_customer[vuln.customer_code] = by_customer.get(vuln.customer_code, 0) + 1

        return VulnerabilityStatsResponse(
            total_vulnerabilities=total,
            critical_count=critical,
            high_count=high,
            medium_count=medium,
            low_count=low,
            by_customer=by_customer,
            success=True,
            message="Vulnerability statistics retrieved successfully",
        )

    except Exception as e:
        logger.error(f"Error getting vulnerability statistics: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get vulnerability statistics: {e}")


async def delete_vulnerabilities(db_session: AsyncSession, agent_name: Optional[str] = None, customer_code: Optional[str] = None):
    """
    Delete vulnerabilities based on scope:
    - If neither agent_name nor customer_code provided: Delete ALL vulnerabilities
    - If agent_name provided: Delete vulnerabilities for that specific agent
    - If customer_code provided: Delete vulnerabilities for all agents of that customer

    Args:
        db_session: Database session to use
        agent_name: Optional agent name to delete vulnerabilities for
        customer_code: Optional customer code to delete vulnerabilities for

    Returns:
        VulnerabilityDeleteResponse with deletion results
    """
    from app.agents.vulnerabilities.schema.vulnerabilities import (
        VulnerabilityDeleteResponse,
    )

    try:
        deleted_count = 0

        if agent_name:
            # Delete vulnerabilities for specific agent
            logger.info(f"Deleting vulnerabilities for agent: {agent_name}")

            # First get the agent to validate it exists and get agent_id
            agent_result = await db_session.execute(select(Agents).filter(Agents.hostname == agent_name))
            agent = agent_result.scalars().first()

            if not agent:
                return VulnerabilityDeleteResponse(
                    success=False,
                    message=f"Agent {agent_name} not found in database",
                    deleted_count=0,
                    errors=[f"Agent {agent_name} not found"],
                )

            # Delete vulnerabilities for this agent
            from sqlalchemy import delete

            delete_stmt = delete(AgentVulnerabilities).where(AgentVulnerabilities.agent_id == agent.agent_id)
            result = await db_session.execute(delete_stmt)
            deleted_count = result.rowcount
            await db_session.commit()

            return VulnerabilityDeleteResponse(
                success=True,
                message=f"Successfully deleted {deleted_count} vulnerabilities for agent {agent_name}",
                deleted_count=deleted_count,
                errors=[],
            )

        elif customer_code:
            # Delete vulnerabilities for all agents of specific customer
            logger.info(f"Deleting vulnerabilities for customer: {customer_code}")

            from sqlalchemy import delete

            delete_stmt = delete(AgentVulnerabilities).where(AgentVulnerabilities.customer_code == customer_code)
            result = await db_session.execute(delete_stmt)
            deleted_count = result.rowcount
            await db_session.commit()

            return VulnerabilityDeleteResponse(
                success=True,
                message=f"Successfully deleted {deleted_count} vulnerabilities for customer {customer_code}",
                deleted_count=deleted_count,
                errors=[],
            )

        else:
            # Delete ALL vulnerabilities
            logger.warning("Deleting ALL vulnerabilities from database")

            from sqlalchemy import delete

            delete_stmt = delete(AgentVulnerabilities)
            result = await db_session.execute(delete_stmt)
            deleted_count = result.rowcount
            await db_session.commit()

            return VulnerabilityDeleteResponse(
                success=True,
                message=f"Successfully deleted ALL {deleted_count} vulnerabilities from database",
                deleted_count=deleted_count,
                errors=[],
            )

    except Exception as e:
        await db_session.rollback()
        logger.error(f"Error deleting vulnerabilities: {e}")
        return VulnerabilityDeleteResponse(
            success=False,
            message=f"Failed to delete vulnerabilities: {e}",
            deleted_count=0,
            errors=[str(e)],
        )


REPORT_BUCKET = "vulnerability-reports"
REPORT_COLUMNS = (
    "CVE ID",
    "Severity",
    "Title",
    "Agent Name",
    "Customer Code",
    "Package Name",
    "Package Version",
    "Package Architecture",
    "Detected At",
    "Published At",
    "Base Score",
)
REPORT_EPSS_COLUMNS = ("EPSS Score", "EPSS Percentile")
#: After the columns reports already had, so those keep their place.
REPORT_ASSET_COLUMNS = ("Criticality", "Role", "Owner", "Business Unit")
#: Last, and only with ``include_tags`` (#1434): the SOC's tags, people's and automatic.
REPORT_TAG_COLUMNS = ("Tags",)
#: Between an agent's tags in their cell. A tag can hold a comma, and a semicolon less often.
TAG_SEPARATOR = "; "


class ReportProblem(Exception):
    """Why a report can't be generated: the text its card shows."""


def report_filters(request: VulnerabilityReportGenerateRequest) -> Dict[str, Any]:
    """What the report was asked for, as its row keeps it."""
    names = ("agent_name", "severity", "cve_id", "package_name", "criticality", "tags", "epss_min")
    asked = {name: getattr(request, name) for name in names}
    in_use = {name: value for name, value in asked.items() if value not in (None, "", [])}
    return {**in_use, "sort_by": request.sort_by.value, "include_epss": request.include_epss, "include_tags": request.include_tags}


async def check_report_customer(db_session: AsyncSession, current_user: User, customer_code: str) -> None:
    """A 403 for another customer's report, a 404 for an unknown customer's."""
    await customer_access_handler.enforce_customer_access(current_user, customer_code, db_session)
    known = await db_session.execute(select(Customers.id).where(Customers.customer_code == customer_code))
    if known.first() is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_code} not found")


def new_report(request: VulnerabilityReportGenerateRequest, current_user: User) -> VulnerabilityReport:
    """The row of a report being generated."""
    report_name = request.report_name or f"vulnerability_report_{datetime.utcnow():%Y%m%d_%H%M%S}"
    return VulnerabilityReport(
        report_name=report_name,
        customer_code=request.customer_code,
        bucket_name=REPORT_BUCKET,
        object_key=f"{request.customer_code}/{report_name}.csv",
        file_name=f"{report_name}.csv",
        file_size=0,
        file_hash="pending",
        generated_by=current_user.id,
        filters_json=json.dumps(report_filters(request)),
        status="processing",
    )


async def build_vulnerability_csv(
    db_session: AsyncSession,
    current_user: User,
    request: VulnerabilityReportGenerateRequest,
) -> Tuple[bytes, Counter]:
    """The report's CSV and its findings per severity. Raises ``ReportProblem`` or ``IncompleteExport``."""
    filters = FindingFilters(
        customer_codes=[request.customer_code],
        agent_name=request.agent_name,
        severity=request.severity,
        cve_id=request.cve_id,
        package_name=request.package_name,
        criticality=request.criticality,
        tags=request.tags,
        epss_min=request.epss_min,
    )
    scope, scores = await resolve_scope(current_user, filters, db_session), await epss_scores.current()
    if request.epss_min is not None and scores is None:
        raise ReportProblem(NO_SCORES)
    contexts = await report_contexts(request.customer_code, db_session)
    tags = await report_tags(request.customer_code, db_session) if request.include_tags else {}
    output, severities = io.StringIO(), Counter()
    writer = csv.writer(output)
    writer.writerow(
        [
            *REPORT_COLUMNS,
            *(REPORT_EPSS_COLUMNS if request.include_epss else ()),
            "References",
            *REPORT_ASSET_COLUMNS,
            *(REPORT_TAG_COLUMNS if request.include_tags else ()),
        ],
    )

    def write(batch: List[dict]) -> None:
        for source in batch:
            owner = scope.owner(source)
            found = finding(source, owner, scores)
            severities[found.severity] += 1
            context, agent_tags = (contexts.get(owner.row_id), tags.get(owner.row_id)) if owner else (None, None)
            writer.writerow(_report_row(found, context, agent_tags, request.include_epss, request.include_tags))

    if scope.agents:
        async for batch in export_findings(scope, filters, request.sort_by, scores):
            await asyncio.to_thread(write, batch)  # 5,000 rows would hold the event loop for 0.15 s
    if not severities:
        left_out = f" (agents without a criticality left out: {scope.unassessed})" if scope.unassessed else ""
        raise ReportProblem(f"No vulnerabilities found matching criteria{left_out}")
    return output.getvalue().encode("utf-8"), severities


def _report_row(
    found: VulnerabilitySearchItem,
    context: Optional[Tuple[Optional[str], ...]],
    tags: Optional[List[str]],
    include_epss: bool,
    include_tags: bool,
) -> List[Any]:
    return [
        found.cve_id,
        found.severity,
        csv_cell(found.title),
        csv_cell(found.agent_name),
        csv_cell(found.customer_code),
        csv_cell(found.package_name),
        csv_cell(found.package_version),
        csv_cell(found.package_architecture),
        found.detected_at.isoformat(),
        found.published_at.isoformat() if found.published_at else "",
        found.base_score or "",
        *((found.epss_score or "", found.epss_percentile or "") if include_epss else ()),
        csv_cell(found.references),
        found.criticality or "Not set",
        *(csv_cell(value) for value in context or (None, None, None)),
        *((csv_cell(TAG_SEPARATOR.join(tags or [])),) if include_tags else ()),
    ]


async def generate_vulnerability_csv_report(
    db_session: AsyncSession,
    current_user: User,
    request: VulnerabilityReportGenerateRequest,
    report_id: Optional[int] = None,
) -> VulnerabilityReportGenerateResponse:
    """
    Generate a CSV vulnerability report for a specific customer and store it in MinIO

    Args:
        db_session: Database session
        current_user: Current authenticated user
        request: Report generation request with filters
        report_id: The row a background report was queued with; without it one is created once the file is stored

    Returns:
        VulnerabilityReportGenerateResponse with report details. A report that fails is not stored, and a
        queued one's row says why.
    """
    try:
        report = await db_session.get(VulnerabilityReport, report_id) if report_id else new_report(request, current_user)
        if report is None:
            raise ReportProblem(f"Report ID {report_id} not found")
        await check_report_customer(db_session, current_user, request.customer_code)
        content, severities = await build_vulnerability_csv(db_session, current_user, request)
        stored = await store_file_in_minio(
            file_content=content,
            bucket_name=report.bucket_name,
            object_key=report.object_key,
            content_type="text/csv",
        )
        if not stored["success"]:
            raise ReportProblem(f"Failed to store report in MinIO: {stored.get('error', 'Unknown error')}")
        report.file_size = len(content)
        report.file_hash = hashlib.sha256(content).hexdigest()
        report.total_vulnerabilities = sum(severities.values())
        report.critical_count = severities["Critical"]
        report.high_count = severities["High"]
        report.medium_count = severities["Medium"]
        report.low_count = severities["Low"]
        report.status = "completed"
        report.error_message = None
        db_session.add(report)
        await db_session.commit()
        await db_session.refresh(report)
    except Exception as e:
        problem = str(e.detail) if isinstance(e, HTTPException) else str(e)
        logger.error(f"Vulnerability report for customer {request.customer_code} failed: {problem}")
        await _mark_report_failed(db_session, report_id, problem)
        return VulnerabilityReportGenerateResponse(success=False, message=problem, error=problem)

    logger.info(f"Generated vulnerability report {report.report_name} (ID: {report.id}): {report.total_vulnerabilities} vulnerabilities")
    return VulnerabilityReportGenerateResponse(
        success=True,
        message=f"Successfully generated report with {report.total_vulnerabilities} vulnerabilities",
        report=report_out(report),
    )


async def _mark_report_failed(db_session: AsyncSession, report_id: Optional[int], problem: str) -> None:
    """Best effort: without it a queued report's card would say "processing" for ever."""
    if not report_id:
        return
    try:
        await db_session.rollback()
        report = await db_session.get(VulnerabilityReport, report_id)
        if report:
            report.status, report.error_message = "failed", problem
            await db_session.commit()
    except Exception as e:
        logger.error(f"Failed to update report status: {e}")


def report_out(report: VulnerabilityReport) -> VulnerabilityReportResponse:
    return VulnerabilityReportResponse(
        id=report.id,
        report_name=report.report_name,
        customer_code=report.customer_code,
        file_name=report.file_name,
        file_size=report.file_size,
        generated_at=report.generated_at,
        generated_by=report.generated_by,
        total_vulnerabilities=report.total_vulnerabilities,
        critical_count=report.critical_count,
        high_count=report.high_count,
        medium_count=report.medium_count,
        low_count=report.low_count,
        filters_applied=json.loads(report.filters_json or "{}"),
        status=report.status,
        error_message=report.error_message,
        download_url=f"/api/v1/vulnerabilities/reports/{report.id}/download",
    )


async def list_vulnerability_reports(
    db_session: AsyncSession,
    current_user: User,
    customer_codes: Optional[List[str]] = None,
) -> VulnerabilityReportListResponse:
    """
    List available vulnerability reports

    Args:
        db_session: Database session
        current_user: Current authenticated user
        customer_codes: Optional filter by one or more customer codes

    Returns:
        VulnerabilityReportListResponse with list of reports
    """
    try:
        # Get accessible customers
        accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db_session)

        # Build query
        query = select(VulnerabilityReport).order_by(desc(VulnerabilityReport.generated_at))

        # Apply customer filtering
        if "*" not in accessible_customers:
            query = query.filter(VulnerabilityReport.customer_code.in_(accessible_customers))

        if customer_codes:
            # Deny rather than silently narrowing — matches the single-customer behavior
            # this replaced, so a caller asking for a customer it cannot see still knows.
            if "*" not in accessible_customers:
                denied = [code for code in customer_codes if code not in accessible_customers]
                if denied:
                    return VulnerabilityReportListResponse(
                        reports=[],
                        total_count=0,
                        success=True,
                        message=f"Access denied to customer {', '.join(denied)}",
                    )
            query = query.filter(VulnerabilityReport.customer_code.in_(customer_codes))

        result = await db_session.execute(query)
        reports = result.scalars().all()

        report_list = [report_out(report) for report in reports]

        return VulnerabilityReportListResponse(
            reports=report_list,
            total_count=len(report_list),
            success=True,
            message=f"Found {len(report_list)} vulnerability reports",
        )

    except Exception as e:
        logger.error(f"Error listing vulnerability reports: {e}")
        return VulnerabilityReportListResponse(
            reports=[],
            total_count=0,
            success=False,
            message=f"Failed to list reports: {e}",
        )


async def get_vulnerability_report_download(
    db_session: AsyncSession,
    current_user: User,
    report_id: int,
) -> Dict[str, Any]:
    """
    Get vulnerability report for download

    Args:
        db_session: Database session
        current_user: Current authenticated user
        report_id: Report ID to download

    Returns:
        Dict with file_content, file_name, and content_type
    """
    try:
        # Get report record
        result = await db_session.execute(select(VulnerabilityReport).filter(VulnerabilityReport.id == report_id))
        report = result.scalars().first()

        if not report:
            raise HTTPException(status_code=404, detail="Report not found")

        # Verify customer access
        accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db_session)

        if "*" not in accessible_customers and report.customer_code not in accessible_customers:
            raise HTTPException(status_code=403, detail="Access denied to this report")

        # Retrieve file from MinIO
        from app.data_store.data_store_operations import retrieve_file_from_minio

        file_data = await retrieve_file_from_minio(
            bucket_name=report.bucket_name,
            object_key=report.object_key,
        )

        if not file_data["success"]:
            raise HTTPException(status_code=500, detail="Failed to retrieve report file")

        return {
            "file_content": file_data["file_content"],
            "file_name": report.file_name,
            "content_type": "text/csv",
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrieving vulnerability report: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve report: {e}")


async def delete_vulnerability_report(
    db_session: AsyncSession,
    current_user: User,
    report_id: int,
) -> Dict[str, Any]:
    """
    Delete a vulnerability report and its associated file from MinIO.

    Args:
        db_session: Database session
        current_user: Current authenticated user
        report_id: ID of the report to delete

    Returns:
        Dict with success status and details
    """
    from app.data_store.data_store_operations import delete_file_from_minio

    try:
        # Get the report record
        stmt = select(VulnerabilityReport).filter(VulnerabilityReport.id == report_id)
        result = await db_session.execute(stmt)
        report = result.scalars().first()

        if not report:
            return {
                "success": False,
                "error": f"Report with ID {report_id} not found",
            }

        # Verify customer access
        accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db_session)

        if "*" not in accessible_customers and report.customer_code not in accessible_customers:
            return {
                "success": False,
                "error": f"Access denied to delete report for customer {report.customer_code}",
            }

        logger.info(f"Deleting vulnerability report ID {report_id} for customer {report.customer_code}")

        # Delete file from MinIO
        minio_result = await delete_file_from_minio(
            bucket_name=report.bucket_name,
            object_key=report.object_key,
        )

        if not minio_result["success"]:
            logger.warning(
                f"Failed to delete file from MinIO for report {report_id}: {minio_result.get('error')}. "
                "Proceeding with database deletion.",
            )

        # Store report details before deletion
        report_name = report.report_name
        customer_code = report.customer_code

        # Delete database record
        await db_session.delete(report)
        await db_session.commit()

        logger.info(f"Successfully deleted vulnerability report ID {report_id}")

        return {
            "success": True,
            "message": f"Report '{report_name}' deleted successfully",
            "report_id": report_id,
            "report_name": report_name,
            "customer_code": customer_code,
        }

    except Exception as e:
        logger.error(f"Error deleting vulnerability report {report_id}: {e}")
        return {
            "success": False,
            "error": str(e),
        }
