from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool
from sqlmodel import SQLModel

from alembic import context

# from app.db.all_models import *
from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAgentSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceAgentVulnerability
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceExclusion
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceGlobal
from app.attack_surface.models.attack_surface import AttackSurfaceMatchSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.audit.models.audit import AuditLog
from app.auth.models.passkey import UserPasskey
from app.auth.models.passkey import WebAuthnChallenge
from app.auth.models.users import User
from app.cloud_assessment.models.cloud_assessment import CloudAssessmentAccount
from app.cloud_assessment.models.cloud_assessment import CloudAssessmentCheckResult
from app.cloud_assessment.models.cloud_assessment import CloudAssessmentFinding
from app.cloud_assessment.models.cloud_assessment import CloudAssessmentScan
from app.connectors.models import Connectors
from app.connectors.talon.models.talon_v2 import TalonActionRequest
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings
from app.connectors.wazuh_indexer.models.sigma import SigmaQuery
from app.connectors.wazuh_indexer.models.snapshot_and_restore import SnapshotSchedule
from app.connectors.wazuh_manager.models.rules import DisabledRule

# from app.integrations.sap_siem.models.sap_siem import SapSiemMultipleLogins
from app.customer_provisioning.models.default_settings import (
    CustomerProvisioningDefaultSettings,
)

# from app.connectors.sublime.models.alerts import SublimeAlerts
from app.db.mysql_compat import install_fk_relaxation
from app.db.universal_models import Agents
from app.db.universal_models import Customers
from app.db.universal_models import CustomersMeta
from app.db.universal_models import LogEntry
from app.incidents.models import Alert
from app.incidents.models import AlertContext
from app.incidents.models import AlertTag
from app.incidents.models import AlertTitleFieldName
from app.incidents.models import AlertToIoC
from app.incidents.models import AlertToTag
from app.incidents.models import Asset
from app.incidents.models import AssetFieldName
from app.incidents.models import Case
from app.incidents.models import CaseAlertLink
from app.incidents.models import CaseDataStore
from app.incidents.models import CaseReportTemplateDataStore
from app.incidents.models import Comment
from app.incidents.models import CustomerCodeFieldName
from app.incidents.models import FieldName
from app.incidents.models import IoC
from app.incidents.models import IoCFieldName
from app.incidents.models import Notification
from app.integrations.acronis.models.collection import AcronisCollectionCursor
from app.integrations.alert_creation_settings.models.alert_creation_settings import (
    AlertCreationSettings,
)
from app.integrations.github_audit.model import GitHubAuditBaseline
from app.integrations.github_audit.model import GitHubAuditCheckExclusion
from app.integrations.github_audit.model import GitHubAuditConfig
from app.integrations.github_audit.model import GitHubAuditReport
from app.integrations.models.customer_integration_settings import CustomerIntegrations
from app.integrations.monitoring_alert.models.monitoring_alert import MonitoringAlerts
from app.network_connectors.models.network_connectors import AvailableNetworkConnectors
from app.network_connectors.models.network_connectors import (
    AvailableNetworkConnectorsKeys,
)
from app.network_connectors.models.network_connectors import CustomerNetworkConnectors
from app.network_connectors.models.network_connectors import (
    CustomerNetworkConnectorsMeta,
)
from app.network_connectors.models.network_connectors import NetworkConnectorsConfig
from app.network_connectors.models.network_connectors import NetworkConnectorsService
from app.network_connectors.models.network_connectors import (
    NetworkConnectorsSubscription,
)
from app.playbooks.models.runs import ResponsePlaybookNodeRun
from app.playbooks.models.runs import ResponsePlaybookRun
from app.playbooks.models.saved import ResponsePlaybook
from app.schedulers.models.scheduler import JobMetadata
from app.siem.models.event_search import EventSearchColumns
from app.siem.models.event_search import EventSearchColumnTemplate
from app.siem.models.event_search import EventSearchRecentQuery
from app.siem.models.event_search import EventSearchSavedQuery
from app.soc_management.models.sla import AlertSlaTracking
from app.soc_management.models.sla import CaseSlaTracking
from app.soc_management.models.sla import SlaCalendar
from app.soc_management.models.sla import SlaPolicy

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = SQLModel.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    # MySQL 8.4 refuses foreign keys to non-unique keys, and ALTERs on the tables they point at,
    # unless the session allows them; CoPilot's earlier migrations make such keys to
    # customers.customer_code and agents.agent_id (app/db/mysql_compat.py).
    install_fk_relaxation(connectable)

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
