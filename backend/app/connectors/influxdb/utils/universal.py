import os
from typing import Any
from typing import Dict
from typing import Optional

import httpx
from fastapi import HTTPException
from influxdb_client.client.influxdb_client_async import InfluxDBClientAsync
from loguru import logger

from app.connectors.utils import get_connector_info_from_db
from app.db.db_session import get_db_session


async def verify_influxdb_credentials(attributes: Dict[str, Any]) -> Dict[str, Any]:
    """
    Verifies the connection to InfluxDB service.

    Returns:
        dict: A dictionary containing 'connectionSuccessful' status and 'authToken' if the connection is successful.
    """
    logger.info(f"Verifying the InfluxDB connection to {attributes['connector_url']}")
    organization = await get_influxdb_organization()
    influxdb_client = InfluxDBClientAsync(
        url=attributes["connector_url"],
        token=attributes["connector_api_key"],
        org=organization,
        verify_ssl=False,
    )
    try:
        ping = await influxdb_client.ping()
        logger.info(f"Response from InfluxDB: {ping}")
        if ping:
            logger.info(f"Connection to {attributes['connector_url']} successful")
            # Now check that the token can read the check statuses
            await check_status_query(influxdb_client, organization)
            return {
                "connectionSuccessful": True,
                "message": "InfluxDB connection successful",
            }
        else:
            logger.error(f"Connection to {attributes['connector_url']} failed")
            return {
                "connectionSuccessful": False,
                "message": f"Connection to {attributes['connector_url']} failed",
            }
    except Exception as e:
        logger.error(
            f"Connection to {attributes['connector_url']} failed with error: {e}",
        )
        return {
            "connectionSuccessful": False,
            "message": f"Connection to {attributes['connector_url']} failed with error: {e}",
        }
    finally:
        # Make sure to close the client session
        await influxdb_client.close()


async def verify_influxdb_connection(connector_name: str) -> str:
    """
    Returns the authentication token for the InfluxDB service.

    Returns:
        str: Authentication token for the InfluxDB service.
    """
    async with get_db_session() as session:  # This will correctly enter the context manager
        attributes = await get_connector_info_from_db(connector_name, session)
    logger.info(f"Verifying the InfluxDB connection to {attributes['connector_url']}")
    if attributes is None:
        logger.error("No InfluxDB connector found in the database")
        return None
    return await verify_influxdb_credentials(attributes)


async def create_influxdb_client(connector_name: str) -> InfluxDBClientAsync:
    """
    Returns an InfluxDBClientAsync client for the InfluxDB service.

    Returns:
        InfluxDBClientAsync: InfluxDBClientAsync client for the InfluxDB service.
    """
    # attributes = get_connector_info_from_db(connector_name)
    async with get_db_session() as session:  # This will correctly enter the context manager
        attributes = await get_connector_info_from_db(connector_name, session)
    if attributes is None:
        raise HTTPException(
            status_code=500,
            detail=f"No {connector_name} connector found in the database",
        )
    try:
        return InfluxDBClientAsync(
            url=attributes["connector_url"],
            token=attributes["connector_api_key"],
            org=await get_influxdb_organization(),
            verify_ssl=False,
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create InfluxDB client: {e}",
        )


async def get_influxdb_attributes() -> Dict[str, Any]:
    """
    Read the InfluxDB connector row from the database.

    Returns:
        Dict[str, Any]: The connector attributes (url, api key, extra data, ...).

    Raises:
        HTTPException: If the InfluxDB connector is not configured.
    """
    async with get_db_session() as session:  # This will correctly enter the context manager
        attributes = await get_connector_info_from_db("InfluxDB", session)
    if attributes is None:
        raise HTTPException(
            status_code=500,
            detail="No InfluxDB connector found in the database",
        )
    return attributes


async def get_influxdb_organization() -> str:
    """
    Read the `connector_extra_data` from the database and return the organization name.
    which is the first item. For example: `SOCFORTRESS,telegraf`.
    """
    attributes = await get_influxdb_attributes()
    return attributes["connector_extra_data"].split(",")[0]


async def get_influxdb_bucket() -> str:
    """
    Read the `connector_extra_data` from the database and return the bucket name,
    which is the second item. For example: `SOCFORTRESS,telegraf`.

    Returns:
        str: The bucket holding the Telegraf metrics.

    Raises:
        HTTPException: If `connector_extra_data` is not in the expected `ORG,BUCKET` format.
    """
    attributes = await get_influxdb_attributes()
    parts = attributes["connector_extra_data"].split(",")
    if len(parts) < 2:
        raise HTTPException(
            status_code=500,
            detail="Invalid connector_extra_data format for InfluxDB. Expected 'ORG,BUCKET'.",
        )
    return parts[1].strip()


async def get_influxdb_org_id() -> str:
    """
    Resolve the InfluxDB organization *ID* from the organization *name* stored on the connector.

    The connector only persists the org name (`connector_extra_data`), but the InfluxDB
    `/api/v2/checks` API keys everything off the org ID, so it has to be looked up.

    Returns:
        str: The InfluxDB organization ID.

    Raises:
        HTTPException: If the organization cannot be found.
    """
    org_name = await get_influxdb_organization()
    response = await send_get_request("/api/v2/orgs", params={"org": org_name})
    orgs = response.get("orgs", [])
    for org in orgs:
        if org.get("name") == org_name:
            logger.info(f"Resolved InfluxDB organization {org_name} to ID {org['id']}")
            return org["id"]
    raise HTTPException(
        status_code=404,
        detail=f"InfluxDB organization {org_name} not found",
    )


# ! HTTP HELPERS FOR THE INFLUXDB v2 REST API
# The `influxdb_client` async client only wraps the query/write APIs — the checks,
# notification endpoint and notification rule APIs are not exposed on it, so anything
# touching those has to go over plain HTTP.
#
# TLS verification is OFF by default, matching `create_influxdb_client()` above: InfluxDB
# in a SOCFortress stack is a co-located appliance that effectively always serves a
# self-signed certificate, so verifying would fail every provisioning call out of the box.
# Deployments that front InfluxDB with a certificate from a trusted CA should set
# INFLUXDB_VERIFY_SSL=True.


def _influxdb_verify_ssl() -> bool:
    """Whether to verify TLS certificates when calling the InfluxDB REST API."""
    return os.getenv("INFLUXDB_VERIFY_SSL", "False").lower() in ("true", "1", "yes")


async def _influxdb_request(
    method: str,
    endpoint: str,
    params: Optional[Dict[str, Any]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Any:
    """
    Send a request to the InfluxDB v2 REST API using the stored connector credentials.

    Args:
        method (str): The HTTP method to use.
        endpoint (str): The API endpoint, e.g. `/api/v2/checks`.
        params (Optional[Dict[str, Any]]): Optional query string parameters.
        data (Optional[Dict[str, Any]]): Optional JSON body.

    Returns:
        Any: The decoded JSON response, or None for empty (204) responses.

    Raises:
        HTTPException: If InfluxDB is unreachable or returns a non-2xx response.
    """
    attributes = await get_influxdb_attributes()
    url = f"{attributes['connector_url'].rstrip('/')}{endpoint}"
    headers = {
        "Authorization": f"Token {attributes['connector_api_key']}",
        "Content-Type": "application/json",
    }
    logger.info(f"Sending {method} request to InfluxDB: {url}")
    try:
        async with httpx.AsyncClient(verify=_influxdb_verify_ssl(), timeout=60.0) as client:
            response = await client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=data,
            )
    except Exception as e:
        logger.error(f"Failed to reach InfluxDB at {url}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to reach InfluxDB: {e}",
        )

    if response.status_code >= 300:
        logger.error(f"InfluxDB {method} {endpoint} failed ({response.status_code}): {response.text}")
        raise HTTPException(
            status_code=500,
            detail=f"InfluxDB request failed ({response.status_code}): {response.text}",
        )

    if not response.content:
        return None
    return response.json()


async def send_get_request(endpoint: str, params: Optional[Dict[str, Any]] = None) -> Any:
    """Send a GET request to the InfluxDB v2 REST API."""
    return await _influxdb_request("GET", endpoint, params=params)


async def send_post_request(endpoint: str, data: Dict[str, Any]) -> Any:
    """Send a POST request to the InfluxDB v2 REST API."""
    return await _influxdb_request("POST", endpoint, data=data)


async def send_put_request(endpoint: str, data: Dict[str, Any]) -> Any:
    """Send a PUT request to the InfluxDB v2 REST API."""
    return await _influxdb_request("PUT", endpoint, data=data)


async def send_delete_request(endpoint: str) -> Any:
    """Send a DELETE request to the InfluxDB v2 REST API."""
    return await _influxdb_request("DELETE", endpoint)


# ! RUN A TEST QUERY TO VERIFY THE CONNECTION
# The bucket InfluxDB writes check statuses to, which the health check alerts are read from.
BUCKET_NAME = "_monitoring"


async def check_status_query(client: InfluxDBClientAsync, org: str) -> None:
    """
    Run a one-row query on the check statuses, to prove that the token can read them.

    `ping` needs no credentials, so on its own it would accept a wrong token. The row itself is
    not looked at: turning statuses into alerts is `services/alerts.py`'s job, and having no
    statuses yet is a working connection too.

    Args:
        client (InfluxDBClientAsync): The client to verify.
        org (str): The InfluxDB organization name.

    Raises:
        Exception: Whatever the client raises if InfluxDB refuses the query.
    """
    query = f"""
        from(bucket: "{BUCKET_NAME}")
        |> range(start: -1h)
        |> filter(fn: (r) => r._measurement == "statuses" and r._field == "_message")
        |> group()
        |> limit(n: 1)
    """
    await client.query_api().query(org=org, query=query)
