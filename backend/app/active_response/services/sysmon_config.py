import os
import re
import tempfile
import xml.etree.ElementTree as ET
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import urlparse

import aiohttp
from fastapi import HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.active_response.schema.sysmon_config import SysmonConfigDeploymentResult
from app.active_response.services.sysmon_health import sidecar_settings
from app.data_store.data_store_operations import download_sysmon_config
from app.utils import get_connector_attribute

# The Windows installer's build-time placeholders (socfortress/Client-Kickstart-Automated build.ps1). Its committed
# sysmon_config.xml carries them; only the copy rendered by a customer's build is deployable. Listed explicitly, not
# matched as any __NAME__: a detection config can legitimately match cmd.exe's %__APPDIR__% or %__CD__%.
INSTALLER_TOKEN_RE = re.compile(r"__INSTALLDIRNAME__")
INSTALL_DIR_PLACEHOLDER = "__INSTALLDIRNAME__"
# What the Wazuh sidecar (WAZUH-UTILS) accepts for one uploaded sysmon_config.xml
MAX_SYSMON_CONFIG_BYTES = 5 * 1024 * 1024
# A name that can stand for the install folder: the installer's own rule for InstallDirName (build.ps1 in
# socfortress/Client-Kickstart-Automated), at most 64 characters (the column), never only dots ("." and ".." are no
# folder names). Nothing else is ever written into the XML, or templatized.
_INSTALL_DIR_RE = re.compile(r"(?!\.+$)[A-Za-z0-9._-]{1,64}")
INSTALL_DIR_RULE = "letters, digits, '.', '_' and '-', at most 64 characters, not only dots"


def usable_as_install_dir(name: Optional[str]) -> bool:
    """Whether a name can stand for the install folder (a customer code, a customer's install folder, or
    SYSMON_INSTALL_DIR_NAME): the installer's own rule for InstallDirName."""
    return bool(name) and name != INSTALL_DIR_PLACEHOLDER and bool(_INSTALL_DIR_RE.fullmatch(name))


def render_default_config(template: str, install_dir: str) -> str:
    """This CoPilot's default config for one customer: each install-folder placeholder becomes the customer's install
    folder (app/active_response/services/sysmon_install_dir.py says which)."""
    return template.replace(INSTALL_DIR_PLACEHOLDER, install_dir)


def templatize_install_dir(content: str, install_dir: Optional[str]) -> Tuple[str, int]:
    r"""
    Undo render_default_config: turn the install-folder paths back into the installer's placeholder.

    Only the exact (case-sensitive) path segment \Program Files\<install_dir>\ is replaced, so the name anywhere else in
    the config (a rule matching a file or host name) is left alone. A no-op for an empty name, or one that is no install
    folder name (usable_as_install_dir). Returns the content and how many paths were turned back.
    """
    if not usable_as_install_dir(install_dir):
        return content, 0
    rendered = f"\\Program Files\\{install_dir}\\"
    count = content.count(rendered)
    if not count:
        return content, 0
    return content.replace(rendered, f"\\Program Files\\{INSTALL_DIR_PLACEHOLDER}\\"), count


def _unrendered_tokens(root: ET.Element) -> List[str]:
    """Installer tokens in element text and attribute values. Comments are dropped by the parser, so they never count."""
    found = set()
    for element in root.iter():
        for value in [element.text, element.tail, *element.attrib.values()]:
            if value:
                found.update(INSTALLER_TOKEN_RE.findall(value))
    return sorted(found)


def _filters_something(event_filtering: ET.Element) -> bool:
    """
    Whether any event-filter element (ProcessCreate, NetworkConnect, ...) has a child filter.

    An empty onmatch="exclude" also counts: Sysmon reads it as "log every event of this type". The skeleton that
    "Add new Configuration" creates, one empty RuleGroup, has neither.
    """
    events = [child for child in event_filtering if child.tag != "RuleGroup"]
    for rule_group in event_filtering.findall("RuleGroup"):
        events.extend(rule_group)
    return any(len(event) or event.attrib.get("onmatch", "").strip().lower() == "exclude" for event in events)


async def validate_sysmon_config(xml_content: str, allow_installer_tokens: bool = False) -> ET.Element:
    """
    Validate a Sysmon configuration XML string. Returns its root element, so a caller never parses it again.

    allow_installer_tokens skips only the installer-token check: this CoPilot's default config is the installer's
    template, so it keeps its __INSTALLDIRNAME__ placeholders. A customer's config (upload, deploy) never does.
    """
    try:
        root = ET.fromstring(xml_content)

        # Verify root element
        if root.tag != "Sysmon":
            raise HTTPException(status_code=400, detail="Root element must be 'Sysmon'")

        # Verify EventFiltering element
        event_filtering = root.find("EventFiltering")
        if event_filtering is None:
            raise HTTPException(status_code=400, detail="Missing required 'EventFiltering' element")

        # Check for direct text content in EventFiltering
        if event_filtering.text and event_filtering.text.strip():
            raise HTTPException(status_code=400, detail="Invalid text content found directly in EventFiltering element")

        # Check for RuleGroup elements
        rule_groups = event_filtering.findall("RuleGroup")
        if not rule_groups:
            raise HTTPException(status_code=400, detail="EventFiltering must contain at least one RuleGroup")

        # Check that each RuleGroup has required attributes
        for rule_group in rule_groups:
            if not rule_group.attrib.get("groupRelation"):
                raise HTTPException(status_code=400, detail="RuleGroup must have 'groupRelation' attribute")

        # An installer template (e.g. a path with __INSTALLDIRNAME__ in it) would never match on an endpoint
        tokens = [] if allow_installer_tokens else _unrendered_tokens(root)
        if tokens:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"The config contains unrendered installer token(s) {', '.join(tokens)}: it is the installer's template. "
                    "Use the rendered sysmon_config artifact from the customer's installer build instead, or replace each "
                    "token with the customer's InstallDirName (customer.json on their installer branch)."
                ),
            )

        # The empty skeleton would replace the endpoints' config with one that filters nothing
        if not _filters_something(event_filtering):
            raise HTTPException(
                status_code=400,
                detail=(
                    "The config has no event filters: no event element (ProcessCreate, NetworkConnect, ...) in any RuleGroup "
                    "has a filter. Deploying it would replace the endpoints' Sysmon config with an empty one."
                ),
            )

        return root
    except ET.ParseError as e:
        raise HTTPException(status_code=400, detail=f"Invalid XML syntax: {str(e)}")


async def check_config_exists(customer_code: str) -> bool:
    """
    Check if a sysmon config exists for the given customer.
    Creates the bucket if it doesn't exist.
    """
    from app.data_store.data_store_session import create_session

    bucket_name = "sysmon-configs"
    object_name = f"{customer_code}/sysmon_config.xml"

    try:
        # Get MinIO client
        client = await create_session()

        # Create bucket if it doesn't exist
        if not await client.bucket_exists(bucket_name):
            logger.info(f"Bucket {bucket_name} doesn't exist. Creating it.")
            await client.make_bucket(bucket_name)
            return False

        # Check if object exists directly using stat_object
        try:
            await client.stat_object(bucket_name, object_name)
            logger.info(f"Found existing sysmon config for customer {customer_code}")
            return True
        except Exception as e:
            # If stat_object fails, the file doesn't exist
            logger.info(f"No existing sysmon config found for customer {customer_code} - {str(e)}")
            return False

    except Exception as e:
        logger.error(f"Error checking if config exists for customer {customer_code}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error checking config existence: {str(e)}")


async def fetch_sysmon_config(customer_code: str) -> bytes:
    """Fetch a customer's sysmon config from MinIO storage."""
    try:
        config_data = await download_sysmon_config(customer_code)
        logger.info(f"Successfully fetched Sysmon config for {customer_code} from storage")
        return config_data
    except Exception as e:
        logger.error(f"Failed to fetch Sysmon config for {customer_code}: {str(e)}")
        raise


async def save_to_temp_file(data: bytes) -> str:
    """Save binary data to a temporary file and return the path."""
    temp_fd, temp_path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(temp_fd, "wb") as temp_file:
            temp_file.write(data)
        logger.info(f"Saved data to temporary file: {temp_path}")
        return temp_path
    except Exception as e:
        # Clean up if we fail to write
        if os.path.exists(temp_path):
            os.remove(temp_path)
        logger.error(f"Failed to save to temporary file: {str(e)}")
        raise


async def get_wazuh_endpoint(session: AsyncSession) -> str:
    """Get the WAZUH-UTILS endpoint for deploying sysmon configs.

    With WAZUH_UTILS_API_KEY set, the authenticated sidecar at WAZUH_UTILS_URL (https) is used; this refuses rather
    than fall back to sending the key over plain http. Without a key, the legacy unauthenticated
    http://<Wazuh-Manager host>:5003 is kept for sidecars that have not been upgraded yet.
    """
    if os.environ.get("WAZUH_UTILS_API_KEY", "").strip():
        endpoint, refusal, _ = sidecar_settings("/provision_worker/sysmon-config")
        if refusal:
            raise ValueError(refusal)
        return endpoint

    # Get the base URL from connector
    wazuh_api_base_url = await get_connector_attribute(column_name="connector_url", connector_name="Wazuh-Manager", session=session)

    # Parse the URL to extract hostname
    parsed_url = urlparse(wazuh_api_base_url)
    hostname = parsed_url.netloc.split(":")[0]

    # Create endpoint with correct port and path
    endpoint = f"http://{hostname}:5003/provision_worker/sysmon-config"
    logger.info(f"Constructed Wazuh API endpoint: {endpoint}")

    return endpoint


async def upload_to_wazuh(endpoint: str, customer_code: str, file_path: str) -> Tuple[bool, dict, Optional[str]]:
    """Upload a sysmon config file to the Wazuh master."""
    # Replace spaces with underscores
    wazuh_customer_code = customer_code.replace(" ", "_")

    logger.info(f"Uploading Sysmon config for customer {wazuh_customer_code} to {endpoint}")

    async with aiohttp.ClientSession() as http_session:
        # Create form data
        form_data = aiohttp.FormData()
        form_data.add_field("customer_code", wazuh_customer_code)

        # Add the file
        with open(file_path, "rb") as file_to_upload:
            form_data.add_field("sysmon_config", file_to_upload, filename="sysmon_config.xml", content_type="application/xml")

            # Send the POST request (with the bearer token and TLS settings once the sidecar is authenticated)
            token = os.environ.get("WAZUH_UTILS_API_KEY", "").strip()
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            context = sidecar_settings("/provision_worker/sysmon-config")[2] if token else None
            async with http_session.post(endpoint, data=form_data, headers=headers, ssl=context) as response:
                if response.status == 200:
                    response_data = await response.json()
                    return True, response_data, None
                else:
                    error_text = await response.text()
                    return False, {}, error_text


async def deploy_sysmon_config_to_worker(customer_code: str, session: AsyncSession) -> SysmonConfigDeploymentResult:
    """
    Fetch and deploy a customer's sysmon config to the Wazuh master.

    Args:
        customer_code: The customer code to deploy config for
        session: Database session for connector lookup

    Returns:
        SysmonConfigDeploymentResult: Results of the deployment operation
    """
    temp_path = None

    try:
        # Step 1: Fetch the config file
        try:
            config_data = await fetch_sysmon_config(customer_code)
        except Exception as fetch_error:
            return SysmonConfigDeploymentResult(
                success=False,
                message=f"Failed to fetch Sysmon config for {customer_code}",
                customer_code=customer_code,
                error_detail=str(fetch_error),
            )

        # Validate what is about to ship, with the upload's checks: the stored copy may predate them
        try:
            await validate_sysmon_config(config_data.decode("utf-8"))
        except UnicodeDecodeError:
            return SysmonConfigDeploymentResult(
                success=False,
                message="Not deployed: the stored Sysmon config is not valid UTF-8 text",
                customer_code=customer_code,
                error_detail="The stored Sysmon config is not valid UTF-8 text",
            )
        except HTTPException as invalid:
            logger.warning(f"Refusing to deploy the stored Sysmon config for {customer_code}: {invalid.detail}")
            return SysmonConfigDeploymentResult(
                success=False,
                message=f"Not deployed: {invalid.detail}",
                customer_code=customer_code,
                error_detail=str(invalid.detail),
            )

        # Step 2: Save to temporary file
        try:
            temp_path = await save_to_temp_file(config_data)
        except Exception as temp_error:
            return SysmonConfigDeploymentResult(
                success=False,
                message="Failed to create temporary file",
                customer_code=customer_code,
                error_detail=str(temp_error),
            )

        # Step 3: Get Wazuh endpoint
        try:
            endpoint = await get_wazuh_endpoint(session)
        except Exception as endpoint_error:
            return SysmonConfigDeploymentResult(
                success=False,
                message="Failed to get Wazuh endpoint",
                customer_code=customer_code,
                error_detail=str(endpoint_error),
            )

        # Step 4: Upload to Wazuh via the agent group shared folder
        success, response_data, error_text = await upload_to_wazuh(endpoint, customer_code, temp_path)

        if success:
            logger.info(f"Successfully deployed Sysmon config to Wazuh for {customer_code}")
            return SysmonConfigDeploymentResult(
                success=True,
                message=f"Sysmon config successfully deployed for {customer_code}",
                customer_code=customer_code,
                worker_success=response_data.get("success", True),
                worker_message=response_data.get("message", "Deployed successfully"),
            )
        else:
            logger.error(f"Failed to deploy Sysmon config to Wazuh: {error_text}")
            return SysmonConfigDeploymentResult(
                success=False,
                message="Error from Wazuh master when deploying Sysmon config",
                customer_code=customer_code,
                error_detail=error_text,
            )

    except Exception as e:
        error_msg = f"Error deploying Sysmon config: {str(e)}"
        logger.error(error_msg)
        return SysmonConfigDeploymentResult(
            success=False,
            message="Exception occurred during Sysmon config deployment",
            customer_code=customer_code,
            error_detail=str(e),
        )

    finally:
        # Clean up the temporary file
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
                logger.debug(f"Cleaned up temporary file: {temp_path}")
            except Exception as cleanup_error:
                logger.warning(f"Failed to clean up temporary file {temp_path}: {str(cleanup_error)}")
