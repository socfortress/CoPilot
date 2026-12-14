import os

from dotenv import load_dotenv
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.auth.models.users import Role
from app.auth.models.users import RoleEnum
from app.connectors import cache as connector_cache
from app.connectors.models import ConnectorHistory
from app.connectors.models import Connectors
from app.integrations.models.customer_integration_settings import AvailableIntegrations
from app.integrations.models.customer_integration_settings import (
    AvailableIntegrationsAuthKeys,
)
from app.network_connectors.models.network_connectors import AvailableNetworkConnectors
from app.network_connectors.models.network_connectors import (
    AvailableNetworkConnectorsKeys,
)

load_dotenv()


def load_connector_data(
    connector_name,
    connector_type,
    accepts_key,
    description,
    extra_data_key=None,
):
    """
    Load connector data from environment variables.

    Args:
        connector_name (str): The name of the connector.
        connector_type (str): The type of the connector.
        accepts_key (str): The type of key the connector accepts.
        description (str): The description of the connector.
        extra_data_key (str, optional): The key for extra data. Defaults to None.

    Returns:
        dict: A dictionary containing the connector data.
    """
    env_prefix = connector_name.upper().replace("-", "_").replace(" ", "_")
    url = os.getenv(f"{env_prefix}_URL")
    logger.info(
        f"Loading connector data for {connector_name} from environment variables with URL: {url}",
    )
    return {
        "connector_name": connector_name,
        "connector_type": connector_type,
        # `connectors.connector_url` is NOT NULL, and every missing connector is
        # inserted in one commit at startup. A deployment that upgrades without
        # adding a new connector's `<NAME>_URL` to `.env` would otherwise fail
        # that insert and refuse to boot. An empty URL just leaves the connector
        # to be filled in from the Connectors page.
        "connector_url": url or "",
        "connector_username": os.getenv(f"{env_prefix}_USERNAME"),
        "connector_password": os.getenv(f"{env_prefix}_PASSWORD"),
        "connector_api_key": os.getenv(f"{env_prefix}_API_KEY"),
        "connector_description": description,
        "connector_supports": os.getenv(f"{env_prefix}_SUPPORTS", "Not specified."),
        "connector_configured": True,
        "connector_verified": bool(os.getenv(f"{env_prefix}_VERIFIED", False)),
        "connector_accepts_host_only": accepts_key == "host_only",
        "connector_accepts_api_key": accepts_key == "api_key",
        "connector_accepts_username_password": accepts_key == "username_password",
        "connector_accepts_file": accepts_key == "file",
        "connector_accepts_extra_data": True if extra_data_key else False,
        "connector_extra_data": os.getenv(extra_data_key) if extra_data_key else None,
    }


def get_connectors_list():
    """
    Get a list of connectors with their respective versions and authentication methods.

    Returns:
        list: A list of connector data, where each item contains the connector name, version, and authentication method.
    """
    connectors = [
        ("Wazuh-Indexer", "4.4.1", "username_password", "Connection to Wazuh-Indexer."),
        (
            "Wazuh-Manager",
            "4.4.1",
            "username_password",
            "Connection to Wazuh-Manager. Default is wazuh-wui:wazuh-wui",
        ),
        ("Graylog", "5.0.7", "username_password", "Connection to Graylog."),
        ("Shuffle", "1.1.0", "api_key", "Connection to Shuffle."),
        # ("DFIR-IRIS", "2.0", "api_key", "Connection to DFIR-IRIS."),
        (
            "Velociraptor",
            "0.6.8",
            "file",
            "Connection to Velociraptor. Make sure you have generated the api file first.",
        ),
        ("Sublime", "3", "api_key", "Connection to Sublime."),
        (
            "InfluxDB",
            "3",
            "api_key",
            "Connection to InfluxDB.",
            "INFLUXDB_ORG_AND_BUCKET",
        ),
        # (
        #     "AskSocfortress",
        #     "3",
        #     "api_key",
        #     "Connection to AskSocfortress. Make sure you have requested an API key.",
        # ),
        # (
        #     "SocfortressThreatIntel",
        #     "3",
        #     "api_key",
        #     "Connection to Socfortress Threat Intel. Make sure you have requested an API key.",
        # ),
        # (
        #     "Cortex",
        #     "3",
        #     "api_key",
        #     "Connection to Cortex. Make sure you have created an API key.",
        # ),
        ("Grafana", "3", "username_password", "Connection to Grafana."),
        # ! TODO - LOOK TO REMOVE WAZUH WORKER PROVISIONING FROM CONNECTORS LIST ! #
        (
            "Wazuh Worker Provisioning",
            "3",
            "host_only",
            (
                "Connection to Wazuh Worker Provisioning. Make sure you have "
                "deployed the Wazuh Worker Provisioning Application provided by "
                "SOCFortress: https://github.com/socfortress/Customer-Provisioning-Worker"
            ),
        ),
        (
            "Event Shipper",
            "3",
            "host_only",
            "Connection to Graylog GELF Input to receive events from integrations. Make sure you have created a GELF Input in Graylog.",
            "GELF_INPUT_PORT",
        ),
        (
            "HAProxy Provisioning",
            "3",
            "host_only",
            (
                "Connection to HAProxy Provisioning. Make sure you have deployed the "
                "HAProxy Provisioning Application provided by "
                "SOCFortress: https://github.com/socfortress/Customer-Provisioning-Worker"
            ),
        ),
        (
            "VirusTotal",
            "3",
            "api_key",
            "Connection to VirusTotal. Make sure you have created an API key.",
        ),
        ("Portainer", "3", "username_password", "Connection to Portainer.", "PORTAINER_ENDPOINT_ID"),
        (
            "Graylog-Network",
            "5.0.7",
            "username_password",
            "Connection to Graylog. If you only have one Graylog instance, set this to the same as Graylog.",
        ),
        (
            "Resend",
            "1",
            "api_key",
            (
                "Connection to Resend for transactional email notifications. Requires an API key and a verified "
                "sending domain. The default From address is read from RESEND_FROM_ADDRESS and can be overridden "
                "per notification route."
            ),
            "RESEND_FROM_ADDRESS",
        ),
        (
            "Talon",
            "3",
            "api_key",
            "Talon is an automated AI SOC analyst built by SOCfortress for the CoPilot stack. It runs as a background service alongside CoPilot — pulling raw events from your Wazuh/OpenSearch SIEM, enriching them with threat intelligence, correlating across your environment, and writing structured investigation reports with severity assessments and recommended actions directly back into CoPilot.",
        ),
        (
            "OpenCTI",
            "7",
            "api_key",
            (
                "Connection to OpenCTI's GraphQL API for threat intelligence lookups — IOC enrichment, indicators, "
                "reports and threat entities. Set the URL to the platform address (e.g. http://opencti:8080) and the "
                "API key to an OpenCTI user's API token. Optionally set the public URL analysts open OpenCTI at "
                "(e.g. https://cti.example.com) when it differs from the address CoPilot calls."
            ),
            "OPENCTI_PUBLIC_URL",
        ),
        (
            "SOCFortress UBA",
            "1",
            "api_key",
            (
                "Connection to SOCFortress UBA (user behavior analytics): entities ranked by risk, their signals and "
                "alerts, suppressions and verdicts. Set the URL to the UBA API (e.g. http://172.17.0.1:8010) and the "
                "API key to one created with `uba-admin api-keys create --name copilot --scope write`."
            ),
        ),
        (
            "Talon Phoenix",
            "20.20",
            "api_key",
            (
                "Read-only connection to talon-analyst's Phoenix (traces of Talon's AI investigations), for the run "
                "timeline on an alert's AI analysis. Set the URL to Phoenix on CoPilot's Docker network (e.g. "
                "http://talon-analyst-phoenix:6006) and the API key to a Phoenix VIEWER user's key: the check passes "
                "only for a viewer key. A viewer key can read every customer's project, so CoPilot checks the "
                "user's access to the customer before every read."
            ),
        ),
        # ... Add more connectors as needed ...
    ]

    return [load_connector_data(*connector) for connector in connectors]


def delete_connectors_list():
    """
    The names of retired connectors, whose rows startup deletes from deployments that still have them.

    ``add_connectors_if_not_exist`` only ever inserts, so a connector taken out of ``get_connectors_list``
    keeps its row until it is named here: take it out of one and add it here in the same change.
    Alert Creation Provisioning left the seed list in February 2024 (#149) and stayed on older
    deployments' Connectors page until it was added here (#1392).

    Returns:
        list: The retired connectors' names.
    """
    connectors = [
        "DFIR-IRIS",
        "AskSocfortress",
        "SocfortressThreatIntel",
        "Cortex",
        "Alert Creation Provisioning",
    ]

    return connectors


async def add_connectors_if_not_exist(session: AsyncSession):
    """
    Adds connectors to the database if they do not already exist.

    Args:
        session (AsyncSession): The database session.

    Returns:
        None
    """
    connector_list = get_connectors_list()
    logger.info("Checking for existence of connectors.")

    for connector_data in connector_list:
        logger.info(f"Checking for existence of connector {connector_data['connector_name']}")
        query = select(Connectors).where(
            Connectors.connector_name == connector_data["connector_name"],
        )
        result = await session.execute(query)
        existing_connector = result.scalars().first()

        if existing_connector is None:
            new_connector = Connectors(**connector_data)
            session.add(new_connector)
            logger.info(f"Added new connector: {connector_data['connector_name']}")
        elif connector_data["connector_accepts_extra_data"] and not existing_connector.connector_accepts_extra_data:
            # A connector that gained an optional extra field after it was first
            # seeded (OpenCTI's public URL, #1221). The flag is what shows the field
            # on the Connectors page; the stored value is left alone.
            existing_connector.connector_accepts_extra_data = True
            logger.info(f"Connector {connector_data['connector_name']} now accepts extra data")

    await session.commit()
    # Startup runs before the first request, so nothing can be cached yet. Kept
    # anyway so this stays correct if it is ever called from anywhere else
    # (#1072, level 4).
    connector_cache.invalidate_all()


async def delete_connectors_if_exist(session: AsyncSession):
    """
    Deletes the rows of retired connectors (``delete_connectors_list``) that a deployment still has.

    Each row's ``connectorhistory`` rows go first: ``connector_id`` is NOT NULL with a plain foreign key, so
    an ORM delete of the connector would try to null them and fail. Never fatal: this runs at every startup,
    and a retired row left behind only shows under "Other" on the Connectors page, so a failure is logged
    and everything is left as it was rather than stopping CoPilot from starting.

    Args:
        session (AsyncSession): The database session.

    Returns:
        None
    """
    retired = delete_connectors_list()
    logger.info("Checking for retired connectors to delete.")

    try:
        result = await session.execute(
            select(Connectors.id, Connectors.connector_name).where(Connectors.connector_name.in_(retired)),
        )
        found = result.all()
        for connector_id, connector_name in found:
            await session.execute(delete(ConnectorHistory).where(ConnectorHistory.connector_id == connector_id))
            await session.execute(delete(Connectors).where(Connectors.id == connector_id))
            logger.info(f"Deleted retired connector: {connector_name}")
        await session.commit()
    except Exception as e:
        logger.warning(f"Could not delete the retired connectors; their rows stay until the next start: {e}")
        await session.rollback()
        return

    if found:
        connector_cache.invalidate_all()


async def add_roles_if_not_exist(session: AsyncSession) -> None:
    """
    Adds roles to the database if they do not already exist.

    Each role is inserted with its ``RoleEnum`` id: ids are what ``user.role_id`` and
    ``role_tag_access.role_id`` store, so they cannot depend on insertion order. The
    roles migration (c1219a2b3c4d) seeds the same rows first; this only fills gaps.

    Args:
        session (AsyncSession): The database session.

    Returns:
        None
    """
    for role_id, name, description in ROLES:
        logger.info(f"Checking for existence of role {name}")
        result = await session.execute(select(Role).where(Role.name == name))
        if result.scalars().first() is None:
            session.add(Role(id=role_id, name=name, description=description))
            logger.info(f"Added new role: {name}")

    await session.commit()  # Commit the transaction
    logger.info("Role check and addition completed.")


# (id, name, description): the ids are RoleEnum's.
ROLES = [
    (RoleEnum.admin.value, "admin", "Administrator"),
    (RoleEnum.analyst.value, "analyst", "SOC Analyst"),
    (RoleEnum.scheduler.value, "scheduler", "Scheduler for automated tasks"),
    (RoleEnum.customer_user.value, "customer_user", "Customer user with limited access to their own data"),
    (RoleEnum.responder.value, "responder", "SOC Analyst who may also run response actions on their assigned customers"),
]


# ! AVAILABLE THIRD PARTY INTEGRATIONS ! #
def load_available_integrations_data(
    integration_name: str,
    description: str,
    integration_details: str,
):
    """
    Load available integrations data from environment variables.

    Args:
        integration_name (str): The name of the integration.
        description (str): The description of the integration.

    Returns:
        dict: A dictionary containing the integration data.
    """
    logger.info(f"Loading available integrations data for {integration_name}.")
    return {
        "integration_name": integration_name,
        "description": description,
        "integration_details": integration_details,
    }


def load_markdown_for_integration(integration_name: str) -> str:
    """
    Load markdown content for a given integration from a file.

    Args:
        integration_name (str): The name of the integration.

    Returns:
        str: The content of the markdown file.
    """
    # file_path = os.path.join("integrations_markdown", f"{integration_name.lower()}.md")
    # if space in the integration name, replace it with underscore
    if " " in integration_name:
        integration_name = integration_name.replace(" ", "_")
    file_path = os.path.join(
        "app",
        "integrations",
        "markdown",
        f"{integration_name.lower()}.md",
    )
    try:
        with open(file_path, "r") as file:
            return file.read()
    except FileNotFoundError:
        return "No deployment instructions available."


def get_available_integrations_list():
    """
    Get a list of available integrations.

    Returns:
        list: A list of available integrations data, where each item contains the integration name, description, and markdown details.
    """
    available_integrations = [
        ("Office365", "Integrate Office365 with SOCFortress."),
        ("Mimecast", "Integrate Mimecast with SOCFortress."),
        ("SAP SIEM", "Integrate SAP SIEM with SOCFortress."),
        ("Huntress", "Integrate Huntress with SOCFortress."),
        ("CarbonBlack", "Integrate CarbonBlack with SOCFortress."),
        ("Crowdstrike", "Integrate Crowdstrike with SOCFortress."),
        ("DUO", "Integrate DUO with SOCFortress."),
        ("Darktrace", "Integrate Darktrace with SOCFortress."),
        ("BitDefender", "Integrate BitDefender with SOCFortress."),
        ("CATO", "Integrate CATO NETWORKS with SOCFortress."),
        ("DefenderForEndpoint", "Integrate DefenderForEndpoint with SOCFortress."),
        ("SOCFortress MDR", "Forward alerts to the SOCFortress MDR server for this customer."),
        ("AWS", "Integrate AWS with SOCFortress."),
        ("Acronis", "Integrate Acronis Cyber Protect Cloud (EDR incidents and security alerts) with SOCFortress."),
        # ... Add more available integrations as needed ...
    ]

    return [
        load_available_integrations_data(
            integration_name,
            description,
            load_markdown_for_integration(integration_name),
        )
        for integration_name, description in available_integrations
    ]


async def add_available_integrations_if_not_exist(session: AsyncSession):
    """
    Adds available integrations to the database if they do not already exist.

    Args:
        session (AsyncSession): The database session.

    Returns:
        None
    """
    available_integrations_list = get_available_integrations_list()

    for available_integration_data in available_integrations_list:
        try:
            query = select(AvailableIntegrations).where(
                AvailableIntegrations.integration_name == available_integration_data["integration_name"],
            )
            result = await session.execute(query)
            existing_available_integration = result.scalars().first()

            if existing_available_integration is None:
                new_available_integration = AvailableIntegrations(
                    **available_integration_data,
                )
                logger.info(f"New available integration: {available_integration_data}")
                session.add(new_available_integration)
                logger.info(
                    f"Added new available integration: {available_integration_data['integration_name']}",
                )
            else:
                # Check if the integration details need to be updated
                if existing_available_integration.integration_details == "No deployment instructions available.":
                    new_integration_details = load_markdown_for_integration(available_integration_data["integration_name"])
                    if new_integration_details != "No deployment instructions available.":
                        existing_available_integration.integration_details = new_integration_details
                        logger.info(
                            f"Updated integration details for {available_integration_data['integration_name']}",
                        )
        except Exception as e:
            logger.error(f"Error adding available integration: {e}")
            await session.rollback()
            raise e
    await session.commit()
    # Close the session
    await session.close()


def load_available_integrations_auth_keys(
    integration_id: int,
    integration_name: str,
    auth_key_name: str,
):
    """
    Load available integrations auth keys from environment variables.

    Args:
        integration_id (int): The ID of the integration.
        integration_name (str): The name of the integration.
        auth_key_name (str): The name of the auth key.

    Returns:
        dict: A dictionary containing the auth key data.
    """
    logger.info(
        f"Loading available integrations auth keys data for {integration_name}.",
    )
    return {
        "integration_id": integration_id,
        "integration_name": integration_name,
        "auth_key_name": auth_key_name,
    }


async def get_available_integrations_auth_keys_list(session: AsyncSession):
    """
    Get a list of available integrations auth keys with their corresponding integration IDs.

    Args:
        session (AsyncSession): The database session.

    Returns:
        list: A list of available integrations auth keys data, where each item contains the integration ID, integration name, and auth key name.
    """
    available_integrations_auth_keys = []
    available_integrations = [
        ("Office365", "TENANT_ID"),
        ("Office365", "CLIENT_ID"),
        ("Office365", "CLIENT_SECRET"),
        ("Office365", "API_TYPE"),
        ("Mimecast", "APP_ID"),
        ("Mimecast", "APP_KEY"),
        ("Mimecast", "EMAIL_ADDRESS"),
        ("Mimecast", "ACCESS_KEY"),
        ("Mimecast", "SECRET_KEY"),
        ("SAP SIEM", "API_KEY"),
        ("SAP SIEM", "SECRET_KEY"),
        ("SAP SIEM", "USER_KEY"),
        ("SAP SIEM", "API_DOMAIN"),
        ("Huntress", "API_KEY"),
        ("Huntress", "API_SECRET"),
        ("CarbonBlack", "API_KEY"),
        ("CarbonBlack", "API_URL"),
        ("CarbonBlack", "API_ID"),
        ("CarbonBlack", "ORGANIZATION_KEY"),
        ("Crowdstrike", "CLIENT_ID"),
        ("Crowdstrike", "CLIENT_SECRET"),
        ("Crowdstrike", "BASE_URL"),
        ("Crowdstrike", "SYSLOG_PORT"),
        ("DUO", "API_HOSTNAME"),
        ("DUO", "INTEGRATION_KEY"),
        ("DUO", "SECRET_KEY"),
        ("Darktrace", "PUBLIC_TOKEN"),
        ("Darktrace", "PRIVATE_TOKEN"),
        ("Darktrace", "HOST"),
        ("Darktrace", "PORT"),
        ("BitDefender", "BASIC_AUTH_USERNAME"),
        ("BitDefender", "BASIC_AUTH_PASSWORD"),
        ("BitDefender", "WEBSERVER_HOSTNAME"),
        ("BitDefender", "WEBSERVER_PORT"),
        ("BitDefender", "GRAYLOG_PORT"),
        ("BitDefender", "API_KEY"),
        ("CATO", "API_KEY"),
        ("CATO", "ACCOUNT_ID"),
        ("CATO", "EVENT_TYPES"),
        ("CATO", "EVENT_SUB_TYPES"),
        ("DefenderForEndpoint", "TENANT_ID"),
        ("DefenderForEndpoint", "CLIENT_ID"),
        ("DefenderForEndpoint", "CLIENT_SECRET"),
        ("DefenderForEndpoint", "SYSLOG_PORT"),
        ("SOCFortress MDR", "COLLECTOR_UUID"),
        # SERVICES is `service[:s3-prefix]` per entry, e.g. `cloudtrail,guardduty:guardduty`; see
        # app/integrations/aws/utils/services.py. ALIAS, ORGANIZATION_ID and ONLY_LOGS_AFTER may be empty.
        ("AWS", "ACCESS_KEY_ID"),
        ("AWS", "SECRET_ACCESS_KEY"),
        ("AWS", "AWS_ACCOUNT_ID"),
        ("AWS", "AWS_ACCOUNT_ALIAS"),
        ("AWS", "AWS_ORGANIZATION_ID"),
        ("AWS", "BUCKET_NAME"),
        ("AWS", "SERVICES"),
        ("AWS", "ONLY_LOGS_AFTER"),
        ("Acronis", "BASE_URL"),
        ("Acronis", "CLIENT_ID"),
        ("Acronis", "CLIENT_SECRET"),
        # ... Add more available integrations auth keys as needed ...
    ]
    logger.info("Getting available integrations auth keys.")
    try:
        for integration_name, auth_key_name in available_integrations:
            query = select(AvailableIntegrations.id).where(
                AvailableIntegrations.integration_name == integration_name,
            )
            result = await session.execute(query)
            integration_id = result.scalars().first()
            logger.info(f"Integration ID for {integration_name}: {integration_id}")
            if integration_id:
                logger.info(f"Found integration ID for {integration_name}: {integration_id}")
                available_integrations_auth_keys.append(
                    load_available_integrations_auth_keys(
                        integration_id,
                        integration_name,
                        auth_key_name,
                    ),
                )

        return available_integrations_auth_keys
    except Exception as e:
        logger.error(f"Error getting available integrations auth keys: {e}")
        await session.rollback()
        raise e


async def add_available_integrations_auth_keys_if_not_exist(session: AsyncSession):
    """
    Adds available integrations auth keys to the database if they do not already exist.

    Args:
        session (AsyncSession): The database session.

    Returns:
        None
    """
    logger.info("Checking for existence of available integrations auth keys.")
    available_integrations_auth_keys_list = await get_available_integrations_auth_keys_list(session=session)
    logger.info("Adding available integrations auth keys to the database.")
    for available_integration_auth_keys_data in available_integrations_auth_keys_list:
        try:
            query = select(AvailableIntegrations).where(
                AvailableIntegrations.integration_name == available_integration_auth_keys_data["integration_name"],
            )
            result = await session.execute(query)
            existing_integration = result.scalars().first()

            if existing_integration:
                available_integration_auth_keys_data["integration_id"] = existing_integration.id
                auth_key_query = select(AvailableIntegrationsAuthKeys).where(
                    and_(
                        AvailableIntegrationsAuthKeys.integration_id == existing_integration.id,
                        AvailableIntegrationsAuthKeys.auth_key_name == available_integration_auth_keys_data["auth_key_name"],
                    ),
                )
                auth_key_result = await session.execute(auth_key_query)
                existing_auth_key = auth_key_result.scalars().first()

                if existing_auth_key is None:
                    new_auth_key = AvailableIntegrationsAuthKeys(
                        **available_integration_auth_keys_data,
                    )
                    session.add(new_auth_key)
                    logger.info(
                        f"Added new available integration auth keys: "
                        f"{available_integration_auth_keys_data['auth_key_name']} for "
                        f"{available_integration_auth_keys_data['integration_name']}",
                    )
        except Exception as e:
            logger.error(f"Error adding available integration auth keys: {e}")
            raise e
    await session.commit()


# ! AVAILABLE NETWORK CONNECTORS ! #
def load_available_network_connectors_data(
    network_connector_name: str,
    description: str,
    network_connector_details: str,
):
    """
    Load available network_connectors data from environment variables.

    Args:
        network_connector_name (str): The name of the network_connector.
        description (str): The description of the network_connector.

    Returns:
        dict: A dictionary containing the network_connector data.
    """
    logger.info(f"Loading available network_connectors data for {network_connector_name}.")
    return {
        "network_connector_name": network_connector_name,
        "description": description,
        "network_connector_details": network_connector_details,
    }


def load_markdown_for_network_connector(network_connector_name: str) -> str:
    """
    Load markdown content for a given network_connector from a file.

    Args:
        network_connector_name (str): The name of the network_connector.

    Returns:
        str: The content of the markdown file.
    """
    # file_path = os.path.join("network_connectors_markdown", f"{network_connector_name.lower()}.md")
    # if space in the network_connector name, replace it with underscore
    if " " in network_connector_name:
        network_connector_name = network_connector_name.replace(" ", "_")
    file_path = os.path.join(
        "app",
        "network_connectors",
        "markdown",
        f"{network_connector_name.lower()}.md",
    )
    try:
        with open(file_path, "r") as file:
            return file.read()
    except FileNotFoundError:
        return "No deployment instructions available."


def get_available_network_connectors_list():
    """
    Get a list of available network_connectors.

    Returns:
        list: A list of available network_connectors data, where each item contains the network_connector name, description, and markdown details.
    """
    available_network_connectors = [
        ("Fortinet", "Integrate Fortinet with SOCFortress."),
        ("Sonicwall", "Integrate Sonicwall with SOCFortress."),
        ("Sentinelone", "Integrate Sentinelone with SOCFortress."),
        # ... Add more available network_connectors as needed ...
    ]

    return [
        load_available_network_connectors_data(
            network_connector_name,
            description,
            load_markdown_for_network_connector(network_connector_name),
        )
        for network_connector_name, description in available_network_connectors
    ]


async def add_available_network_connectors_if_not_exist(session: AsyncSession):
    """
    Adds available network_connectors to the database if they do not already exist.

    Args:
        session (AsyncSession): The database session.

    Returns:
        None
    """
    available_network_connectors_list = get_available_network_connectors_list()

    for available_network_connector_data in available_network_connectors_list:
        try:
            query = select(AvailableNetworkConnectors).where(
                AvailableNetworkConnectors.network_connector_name == available_network_connector_data["network_connector_name"],
            )
            result = await session.execute(query)
            existing_available_network_connector = result.scalars().first()

            if existing_available_network_connector is None:
                new_available_network_connector = AvailableNetworkConnectors(
                    **available_network_connector_data,
                )
                logger.info(f"New available network_connector: {available_network_connector_data}")
                session.add(new_available_network_connector)
                logger.info(
                    f"Added new available network_connector: {available_network_connector_data['network_connector_name']}",
                )
        except Exception as e:
            logger.error(f"Error adding available network_connector: {e}")
            await session.rollback()
            raise e
    await session.commit()
    # Close the session
    await session.close()


def load_available_network_connectors_auth_keys(
    network_connector_id: int,
    network_connector_name: str,
    auth_key_name: str,
):
    """
    Load available network_connectors auth keys from environment variables.

    Args:
        network_connector_id (int): The ID of the network_connector.
        network_connector_name (str): The name of the network_connector.
        auth_key_name (str): The name of the auth key.

    Returns:
        dict: A dictionary containing the auth key data.
    """
    logger.info(
        f"Loading available network_connectors auth keys data for {network_connector_name}.",
    )
    return {
        "network_connector_id": network_connector_id,
        "network_connector_name": network_connector_name,
        "auth_key_name": auth_key_name,
    }


async def get_available_network_connectors_auth_keys_list(session: AsyncSession):
    """
    Get a list of available network_connectors auth keys with their corresponding network_connector IDs.

    Args:
        session (AsyncSession): The database session.

    Returns:
        list: A list of available network_connectors auth keys data, where each item contains the network_connector ID, network_connector name, and auth key name.
    """
    available_network_connectors_auth_keys = []
    available_network_connectors = [
        ("Fortinet", "SYSLOG_PORT"),
        ("Sonicwall", "SYSLOG_PORT"),
        ("Sonicwall", "TLS_CERT_FILE"),
        ("Sonicwall", "TLS_KEY_FILE"),
        ("Sentinelone", "SYSLOG_PORT"),
        ("Sentinelone", "TLS_CERT_FILE"),
        ("Sentinelone", "TLS_KEY_FILE"),
        # ... Add more available network_connectors auth keys as needed ...
    ]
    logger.info("Getting available network_connectors auth keys.")
    try:
        for network_connector_name, auth_key_name in available_network_connectors:
            query = select(AvailableNetworkConnectors.id).where(
                AvailableNetworkConnectors.network_connector_name == network_connector_name,
            )
            result = await session.execute(query)
            network_connector_id = result.scalars().first()
            logger.info(f"Network Connector ID for {network_connector_name}: {network_connector_id}")
            if network_connector_id:
                logger.info(f"Found network_connector ID for {network_connector_name}: {network_connector_id}")
                available_network_connectors_auth_keys.append(
                    load_available_network_connectors_auth_keys(
                        network_connector_id,
                        network_connector_name,
                        auth_key_name,
                    ),
                )

        return available_network_connectors_auth_keys
    except Exception as e:
        logger.error(f"Error getting available network_connectors auth keys: {e}")
        await session.rollback()
        raise e


async def add_available_network_connectors_auth_keys_if_not_exist(session: AsyncSession):
    """
    Adds available network_connectors auth keys to the database if they do not already exist.

    Args:
        session (AsyncSession): The database session.

    Returns:
        None
    """
    logger.info("Checking for existence of available network_connectors auth keys.")
    available_network_connectors_auth_keys_list = await get_available_network_connectors_auth_keys_list(session=session)
    logger.info("Adding available network_connectors auth keys to the database.")
    for available_network_connector_auth_keys_data in available_network_connectors_auth_keys_list:
        try:
            query = select(AvailableNetworkConnectors).where(
                AvailableNetworkConnectors.network_connector_name == available_network_connector_auth_keys_data["network_connector_name"],
            )
            result = await session.execute(query)
            existing_network_connector = result.scalars().first()

            if existing_network_connector:
                available_network_connector_auth_keys_data["network_connector_id"] = existing_network_connector.id
                auth_key_query = select(AvailableNetworkConnectorsKeys).where(
                    and_(
                        AvailableNetworkConnectorsKeys.network_connector_id == existing_network_connector.id,
                        AvailableNetworkConnectorsKeys.auth_key_name == available_network_connector_auth_keys_data["auth_key_name"],
                    ),
                )
                auth_key_result = await session.execute(auth_key_query)
                existing_auth_key = auth_key_result.scalars().first()

                if existing_auth_key is None:
                    new_auth_key = AvailableNetworkConnectorsKeys(
                        **available_network_connector_auth_keys_data,
                    )
                    session.add(new_auth_key)
                    logger.info(
                        f"Added new available network_connector auth keys: "
                        f"{available_network_connector_auth_keys_data['auth_key_name']} for "
                        f"{available_network_connector_auth_keys_data['network_connector_name']}",
                    )
        except Exception as e:
            logger.error(f"Error adding available network_connector auth keys: {e}")
            raise e
    await session.commit()
