from datetime import date
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from uuid import uuid4

from loguru import logger
from sqlalchemy import JSON
from sqlalchemy import Column
from sqlalchemy import Float
from sqlalchemy import ForeignKey
from sqlalchemy import Index
from sqlalchemy import Integer
from sqlalchemy import LargeBinary
from sqlalchemy import String
from sqlalchemy import Text
from sqlalchemy import UniqueConstraint
from sqlalchemy import false
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlmodel import Field
from sqlmodel import Relationship
from sqlmodel import SQLModel

from app.time_utils import now_utc


class Customers(SQLModel, table=True):
    id: Optional[int] = Field(primary_key=True)
    # Unique (migration 38c2e85a670a): MySQL 8.4 needs it for the foreign keys pointing here.
    customer_code: str = Field(sa_column_kwargs={"index": True, "unique": True}, max_length=50, nullable=False)
    parent_customer_code: Optional[str] = Field(max_length=11)
    customer_name: str = Field(max_length=50, nullable=False)
    contact_last_name: Optional[str] = Field(max_length=50)
    contact_first_name: Optional[str] = Field(max_length=50)
    phone: Optional[str] = Field(max_length=50)
    address_line1: Optional[str] = Field(max_length=1024)
    address_line2: Optional[str] = Field(max_length=1024)
    city: Optional[str] = Field(max_length=50)
    state: Optional[str] = Field(max_length=50)
    postal_code: Optional[str] = Field(max_length=15)
    country: Optional[str] = Field(max_length=50)
    customer_type: Optional[str] = Field(max_length=50)
    logo_file: Optional[str] = Field(max_length=64)
    created_at: datetime = Field(default=datetime.utcnow())

    agents: list["Agents"] = Relationship(back_populates="customer")
    meta: Optional["CustomersMeta"] = Relationship(back_populates="customer")

    def update_from_model(self, customer):
        self.customer_code = customer.customer_code
        self.parent_customer_code = customer.parent_customer_code
        self.customer_name = customer.customer_name
        self.contact_last_name = customer.contact_last_name
        self.contact_first_name = customer.contact_first_name
        self.phone = customer.phone
        self.address_line1 = customer.address_line1
        self.address_line2 = customer.address_line2
        self.city = customer.city
        self.state = customer.state
        self.postal_code = customer.postal_code
        self.country = customer.country
        self.customer_type = customer.customer_type
        self.logo_file = customer.logo_file


class CustomersMeta(SQLModel, table=True):
    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(foreign_key="customers.customer_code", nullable=False)
    customer_name: str = Field(max_length=255)
    customer_meta_graylog_index: str = Field(max_length=1024)
    customer_meta_graylog_stream: str = Field(max_length=1024)
    customer_meta_grafana_org_id: str = Field(max_length=1024)
    customer_meta_wazuh_group: str = Field(max_length=1024)
    customer_meta_index_retention: Optional[str] = Field()
    customer_meta_wazuh_registration_port: Optional[str] = Field()
    customer_meta_wazuh_log_ingestion_port: Optional[str] = Field()
    customer_meta_wazuh_api_port: Optional[str] = Field()
    customer_meta_wazuh_auth_password: Optional[str] = Field(max_length=1024)
    customer_meta_iris_customer_id: Optional[int] = Field()
    customer_meta_office365_organization_id: Optional[str] = Field(max_length=1024)
    customer_meta_portainer_stack_id: Optional[int] = Field()

    # Link back to Customers
    customer: Optional["Customers"] = Relationship(back_populates="meta")

    def update_from_model(self, customer_meta):
        if hasattr(customer_meta, "customer_code"):
            self.customer_code = customer_meta.customer_code
        if hasattr(customer_meta, "customer_name"):
            self.customer_name = customer_meta.customer_name
        self.customer_meta_graylog_index = customer_meta.customer_meta_graylog_index
        self.customer_meta_graylog_stream = customer_meta.customer_meta_graylog_stream
        self.customer_meta_grafana_org_id = customer_meta.customer_meta_grafana_org_id
        self.customer_meta_wazuh_group = customer_meta.customer_meta_wazuh_group
        self.customer_meta_index_retention = customer_meta.customer_meta_index_retention
        self.customer_meta_wazuh_registration_port = customer_meta.customer_meta_wazuh_registration_port
        self.customer_meta_wazuh_log_ingestion_port = customer_meta.customer_meta_wazuh_log_ingestion_port
        self.customer_meta_wazuh_api_port = customer_meta.customer_meta_wazuh_api_port
        self.customer_meta_wazuh_auth_password = customer_meta.customer_meta_wazuh_auth_password
        self.customer_meta_iris_customer_id = customer_meta.customer_meta_iris_customer_id
        self.customer_meta_office365_organization_id = customer_meta.customer_meta_office365_organization_id
        self.customer_meta_portainer_stack_id = customer_meta.customer_meta_portainer_stack_id


class Agents(SQLModel, table=True):
    id: Optional[int] = Field(primary_key=True)
    agent_id: str = Field(index=True, max_length=256)
    ip_address: str = Field(max_length=256)
    os: str = Field(max_length=256)
    # Indexed, with lower(hostname) and the client id's claim key as functional indexes beside it
    # (migration d5b11a2b3c4d): the Talon action re-check locks a host's rows by them (M5-11a).
    hostname: str = Field(max_length=256, index=True)
    label: str = Field(max_length=256)
    # Always equal to criticality == "Critical": talon-analyst reads it over its read-only MySQL
    # user, and older clients still send /critical and /noncritical (#1410).
    critical_asset: bool = Field(default=False)
    # Low, Medium, High or Critical; None until someone assesses the asset, so Not set never reads as
    # Low (#1410). Only `app.agents.asset_context.services.criticality` writes it and `critical_asset`.
    criticality: Optional[str] = Field(default=None, max_length=16, index=True)
    wazuh_last_seen: datetime
    velociraptor_id: Optional[str] = Field(max_length=256)
    velociraptor_last_seen: Optional[datetime]
    wazuh_agent_version: str = Field(max_length=256)
    wazuh_agent_status: str = Field("not found", max_length=256)
    velociraptor_agent_version: Optional[str] = Field(max_length=256)
    customer_code: Optional[str] = Field(foreign_key="customers.customer_code", max_length=256)
    quarantined: bool = Field(default=False)
    velociraptor_org: Optional[str] = Field(max_length=256)
    # Set when an analyst enters the id by hand: the sync then resolves the agent by this
    # client id only and never re-matches it by hostname (#1195). It goes with the id when
    # another customer's machine takes the agent's name in Wazuh.
    velociraptor_id_pinned: bool = Field(default=False)

    customer: Optional[Customers] = Relationship(back_populates="agents")
    # Read-only: `app.agents.services.agent_rows` keeps both tables' rows. The vulnerabilities are joined
    # on agent_id, which is unique per Wazuh manager only: another row may carry the same id, and no
    # foreign key backs it (#1414).
    vulnerabilities: Optional[list["AgentVulnerabilities"]] = Relationship(
        sa_relationship_kwargs={"primaryjoin": "Agents.agent_id == foreign(AgentVulnerabilities.agent_id)", "viewonly": True},
    )
    data_store: list["AgentDataStore"] = Relationship(sa_relationship_kwargs={"viewonly": True})

    @classmethod
    def create_from_model(cls, wazuh_agent, velociraptor_agent, customer_code):
        # Check if agent_last_seen is 'Unknown' and set wazuh_last_seen accordingly
        if wazuh_agent.agent_last_seen in ("Unknown", "1970-01-01T00:00:00+00:00"):
            wazuh_last_seen_value = datetime.strptime(
                "1970-01-01T00:00:00+00:00",
                "%Y-%m-%dT%H:%M:%S%z",
            ).replace(tzinfo=None)
        else:
            wazuh_last_seen_value = wazuh_agent.agent_last_seen_as_datetime

        return cls(
            agent_id=wazuh_agent.agent_id,
            hostname=wazuh_agent.agent_name,
            ip_address=wazuh_agent.agent_ip,
            os=wazuh_agent.agent_os,
            label=wazuh_agent.agent_label,
            wazuh_last_seen=wazuh_last_seen_value,
            wazuh_agent_version=wazuh_agent.wazuh_agent_version,
            wazuh_agent_status=wazuh_agent.wazuh_agent_status if wazuh_agent.wazuh_agent_status else "not found",
            velociraptor_id=velociraptor_agent.client_id if velociraptor_agent and velociraptor_agent.client_id else None,
            velociraptor_last_seen=velociraptor_agent.client_last_seen_as_datetime
            if velociraptor_agent and velociraptor_agent.client_last_seen_as_datetime
            else None,
            velociraptor_agent_version=velociraptor_agent.client_version
            if velociraptor_agent and velociraptor_agent.client_version
            else None,
            customer_code=customer_code,
            velociraptor_org=velociraptor_agent.client_org if velociraptor_agent and velociraptor_agent.client_org else None,
        )

    @classmethod
    def create_wazuh_agent_from_model(cls, wazuh_agent, customer_code):
        if wazuh_agent.agent_last_seen in ("Unknown", "1970-01-01T00:00:00+00:00"):
            wazuh_last_seen_value = datetime.strptime(
                "1970-01-01T00:00:00+00:00",
                "%Y-%m-%dT%H:%M:%S%z",
            ).replace(tzinfo=None)
        else:
            wazuh_last_seen_value = wazuh_agent.agent_last_seen_as_datetime

        return cls(
            agent_id=wazuh_agent.agent_id,
            hostname=wazuh_agent.agent_name,
            ip_address=wazuh_agent.agent_ip,
            os=wazuh_agent.agent_os,
            label=wazuh_agent.agent_label,
            wazuh_last_seen=wazuh_last_seen_value,
            wazuh_agent_version=wazuh_agent.wazuh_agent_version,
            wazuh_agent_status=wazuh_agent.wazuh_agent_status if wazuh_agent.wazuh_agent_status else "not found",
            customer_code=customer_code,
        )

    def update_from_model(self, wazuh_agent, velociraptor_agent, customer_code):
        if wazuh_agent.agent_last_seen == "Unknown" or wazuh_agent.agent_last_seen == "1970-01-01T00:00:00+00:00":
            wazuh_last_seen_value = datetime.strptime(
                "1970-01-01T00:00:00+00:00",
                "%Y-%m-%dT%H:%M:%S%z",
            )  # default datetime value
        else:
            wazuh_last_seen_value = wazuh_agent.agent_last_seen_as_datetime

        self.agent_id = wazuh_agent.agent_id
        self.hostname = wazuh_agent.agent_name
        self.ip_address = wazuh_agent.agent_ip
        self.os = wazuh_agent.agent_os
        self.label = wazuh_agent.agent_label
        self.wazuh_last_seen = wazuh_last_seen_value
        self.wazuh_agent_version = wazuh_agent.wazuh_agent_version
        self.wazuh_agent_status = wazuh_agent.wazuh_agent_status if wazuh_agent.wazuh_agent_status else "not found"
        self.velociraptor_id = velociraptor_agent.client_id if velociraptor_agent and velociraptor_agent.client_id else None
        self.velociraptor_last_seen = (
            velociraptor_agent.client_last_seen_as_datetime
            if velociraptor_agent and velociraptor_agent.client_last_seen_as_datetime
            else None
        )
        self.velociraptor_agent_version = (
            velociraptor_agent.client_version if velociraptor_agent and velociraptor_agent.client_version else None
        )
        self.customer_code = customer_code
        self.velociraptor_org = velociraptor_agent.client_org if velociraptor_agent and velociraptor_agent.client_org else None

    def update_wazuh_agent_from_model(self, wazuh_agent, customer_code):
        if wazuh_agent.agent_last_seen == "Unknown" or wazuh_agent.agent_last_seen == "1970-01-01T00:00:00+00:00":
            wazuh_last_seen_value = datetime.strptime(
                "1970-01-01T00:00:00+00:00",
                "%Y-%m-%dT%H:%M:%S%z",
            )
        else:
            wazuh_last_seen_value = wazuh_agent.agent_last_seen_as_datetime

        self.agent_id = wazuh_agent.agent_id
        self.hostname = wazuh_agent.agent_name
        self.ip_address = wazuh_agent.agent_ip
        self.os = wazuh_agent.agent_os
        self.label = wazuh_agent.agent_label
        self.wazuh_last_seen = wazuh_last_seen_value
        self.wazuh_agent_version = wazuh_agent.wazuh_agent_version
        self.wazuh_agent_status = wazuh_agent.wazuh_agent_status if wazuh_agent.wazuh_agent_status else "not found"
        self.customer_code = customer_code

    def update_velociraptor_details(self, velociraptor_agent):
        logger.info(f"Updating Velociraptor details for agent {self}")
        self.velociraptor_id = velociraptor_agent.client_id if velociraptor_agent and velociraptor_agent.client_id else None
        self.velociraptor_last_seen = (
            velociraptor_agent.client_last_seen_as_datetime
            if velociraptor_agent and velociraptor_agent.client_last_seen_as_datetime
            else None
        )
        self.velociraptor_agent_version = (
            velociraptor_agent.client_version if velociraptor_agent and velociraptor_agent.client_version else None
        )
        logger.info(f"Updated with Velociraptor details: {self}")
        self.velociraptor_org = velociraptor_agent.client_org if velociraptor_agent and velociraptor_agent.client_org else None


class AgentDataStore(SQLModel, table=True):
    """A file collected from an agent: the bytes are in MinIO, this row says where and whose they are.

    It keeps the agent and the customer it was collected for. An agent's row can become another machine's
    (the next one to register with its host name in Wazuh), so being linked to the row isn't enough to
    show a file: `app.agents.services.agent_rows` has the rules.
    """

    __tablename__ = "agent_datastore"

    id: Optional[int] = Field(primary_key=True)

    # Agent information
    # The agent's row; NULL once it is deleted, and where the migration couldn't tell whose the file is.
    agent_row_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True),
    )
    # The customer; NULL for an agent without one, and where the migration couldn't tell. Only an admin
    # sees a file of no customer.
    customer_code: Optional[str] = Field(default=None, max_length=50, nullable=True)
    # The Wazuh agent id it was collected under, which object_key starts with. The agent may have another
    # by now, and another agent the same: an id is unique per Wazuh manager only, so it is no foreign key
    # (#1414).
    agent_id: str = Field(
        sa_column=Column(
            String(256),
            index=True,
            nullable=False,
        ),
    )
    velociraptor_id: str = Field(max_length=256, nullable=False)

    # Artifact collection details
    artifact_name: str = Field(max_length=255, nullable=False, index=True)
    flow_id: str = Field(max_length=255, nullable=False, index=True)
    collection_time: datetime = Field(default_factory=datetime.utcnow, index=True)

    # MinIO storage details
    bucket_name: str = Field(max_length=255, nullable=False, default="velociraptor-artifacts")
    object_key: str = Field(max_length=1024, nullable=False)  # Path: agent_id/flow_id/filename.zip
    file_name: str = Field(max_length=255, nullable=False)  # Original file name
    content_type: str = Field(max_length=100, default="application/zip")
    file_size: int = Field(nullable=False)  # File size in bytes
    file_hash: str = Field(max_length=128, nullable=False)  # SHA-256 hash

    # Metadata
    uploaded_by: Optional[int] = Field(default=None)  # User ID who initiated the collection
    notes: Optional[str] = Field(sa_column=Column(Text, nullable=True))

    # Status tracking
    status: str = Field(max_length=50, default="completed", index=True)  # completed, failed, processing
    error_message: Optional[str] = Field(sa_column=Column(Text, nullable=True))

    agent: Optional["Agents"] = Relationship(sa_relationship_kwargs={"viewonly": True})


class AgentAssetContext(SQLModel, table=True):
    """What the SOC records about one agent (#1410): its role, the services it hosts, its owner and
    business unit, and notes. The criticality is a column of ``agents`` itself.

    One row per agent, keyed by the agent's row id: the Wazuh sync updates an agent in place (by host
    name), so the row survives a re-registration, and deleting the agent deletes it. No relationship
    is declared on ``Agents`` (``back_populates`` under ``AsyncSession`` is a MissingGreenlet waiting to
    happen); the services query it explicitly.

    ``customer_code`` is the customer the context was written for. It is shown only while that is still
    the agent's customer, so when the sync moves an agent to another customer, the new customer never
    sees the old one's context, and the next save replaces it. ``version`` rises on every change, so two
    edits can't undo each other.

    SOC-side: the Customer Portal reads role, services, owner and business unit through its own narrower
    route (``customer_portal/services/asset_context.py``); notes never reach it. Not a column of
    ``agents`` for the same reason: the portal receives whole ``agents`` rows.
    """

    __tablename__ = "agent_asset_context"

    agent_row_id: int = Field(
        sa_column=Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True, autoincrement=False),
    )
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False, index=True),
    )
    role: Optional[str] = Field(default=None, max_length=64, nullable=True)
    services: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    owner: Optional[str] = Field(default=None, max_length=128, nullable=True)
    business_unit: Optional[str] = Field(default=None, max_length=128, nullable=True)
    notes: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    version: int = Field(default=1, nullable=False)
    created_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_by_user_id: Optional[int] = Field(default=None, nullable=True)
    updated_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)


class AgentAssetTag(SQLModel, table=True):
    """A tag on an agent (#1410): a plain label (``tag_value`` is '') or a key and a value.

    Like ``AgentAssetContext``, it carries the customer it was written for and is shown only while that
    is still the agent's customer. SOC-only: the Customer Portal never reads it. Unique per agent; the
    service compares case-insensitively first, so ``Env=prod`` and ``env=prod`` are one tag whatever the
    database's collation.
    """

    __tablename__ = "agent_asset_tag"
    __table_args__ = (
        UniqueConstraint("agent_row_id", "tag_key", "tag_value", name="uq_agent_asset_tag"),
        Index("ix_agent_asset_tag_customer_key_value", "customer_code", "tag_key", "tag_value"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    agent_row_id: int = Field(sa_column=Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False))
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False),
    )
    tag_key: str = Field(max_length=64, nullable=False)
    tag_value: str = Field(default="", max_length=128, nullable=False)
    created_at: datetime = Field(default_factory=now_utc, nullable=False)
    created_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)


class AgentAutomaticTag(SQLModel, table=True):
    """A tag CoPilot put on an agent because of the software it found there (#1434), or because external
    scans reach it (#1468), beside the ones people add (``AgentAssetTag``). Only
    ``asset_context/services/automatic_tags.py`` writes these.

    Like people's tags, it carries the customer it was found for, is shown only while that is still the
    agent's customer, and never reaches the Customer Portal.
    """

    __tablename__ = "agent_automatic_tag"
    __table_args__ = (
        UniqueConstraint("agent_row_id", "tag_key", "tag_value", name="uq_agent_automatic_tag"),
        Index("ix_agent_automatic_tag_customer_key_value", "customer_code", "tag_key", "tag_value"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    agent_row_id: int = Field(sa_column=Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False))
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False),
    )
    tag_key: str = Field(max_length=64, nullable=False)
    tag_value: str = Field(default="", max_length=128, nullable=False)
    #: What it's based on (``utils/software.py:describe`` puts it into words).
    evidence: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    #: Whether the software answers other machines. Stays true while none of its ports are seen.
    listens_on_network: bool = Field(default=False, nullable=False)
    found_at: datetime = Field(default_factory=now_utc, nullable=False)
    #: The days the agent has reported without the software since it was last seen, and the last of them.
    missing_days: int = Field(default=0, nullable=False)
    missing_on: Optional[date] = Field(default=None, nullable=True)


class AgentInventoryCheck(SQLModel, table=True):
    """When an agent was last checked for automatic tags, and how far Wazuh's inventory allowed it
    (``utils/software.py``'s states). Without it, an agent Wazuh says nothing about would look like one
    that runs nothing. Not columns of ``agents``: the portal receives whole ``agents`` rows."""

    __tablename__ = "agent_inventory_check"

    agent_row_id: int = Field(
        sa_column=Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True, autoincrement=False),
    )
    status: str = Field(max_length=16, nullable=False)
    checked_at: datetime = Field(default_factory=now_utc, nullable=False)


class CriticalityRule(SQLModel, table=True):
    """Gives its level to every agent with one of its tags (#1434): ``asset_context/utils/criticality_rules.py``
    says which agents match, and which rule counts when several do. One list for the whole deployment, an
    admin's. Four come with CoPilot, switched off (migration c1434b0d2e3f)."""

    __tablename__ = "criticality_rule"
    __table_args__ = (UniqueConstraint("name", name="uq_criticality_rule_name"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(max_length=64, nullable=False)
    level: str = Field(max_length=16, nullable=False)
    #: ``[{"key": "database", "value": ""}]``: without a value, the tag counts whatever its value.
    tags: List[Dict[str, str]] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    servers_only: bool = Field(default=False, nullable=False)
    listening_only: bool = Field(default=False, nullable=False)
    #: ``all``, or ``only`` or ``except`` the customers in ``customer_codes``.
    customer_scope: str = Field(default="all", max_length=8, nullable=False)
    customer_codes: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    enabled: bool = Field(default=False, nullable=False)
    version: int = Field(default=1, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)


class AgentRuleLevel(SQLModel, table=True):
    """The level a criticality rule gave an agent (#1434). An agent whose level has no row here, or a row
    with another level, was set by hand, and the rules leave it alone: so does every level from before the
    rules. Only ``asset_context/services/criticality.py`` writes these, with ``agents.criticality``.

    ``rule_id`` has no ON DELETE: a rule deleted under its agents would leave their levels reading as set by
    hand. Not columns of ``agents``: the portal receives whole ``agents`` rows."""

    __tablename__ = "agent_rule_level"

    agent_row_id: int = Field(
        sa_column=Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True, autoincrement=False),
    )
    rule_id: int = Field(sa_column=Column(Integer, ForeignKey("criticality_rule.id"), nullable=False, index=True))
    level: str = Field(max_length=16, nullable=False)
    set_at: datetime = Field(default_factory=now_utc, nullable=False)


class LogEntry(SQLModel, table=True):
    __tablename__ = "log_entries"
    id: Optional[int] = Field(primary_key=True)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    event_type: str = Field(default="Info", max_length=256)
    user_id: int = Field(default=None, nullable=True)
    route: str = Field(default=None, nullable=True, max_length=256)
    method: str = Field(default=None, nullable=True, max_length=256)
    status_code: int
    message: str = Field(default=None, nullable=True, max_length=5024)
    additional_info: str = Field(default=None, nullable=True, max_length=5024)


class License(SQLModel, table=True):
    __tablename__ = "license"
    id: Optional[int] = Field(primary_key=True)
    license_key: str = Field(max_length=1024)
    customer_name: str = Field(max_length=1024)
    customer_email: str = Field(max_length=1024)
    company_name: str = Field(max_length=1024)


class LicenseCache(SQLModel, table=True):
    __tablename__ = "license_cache"
    id: Optional[int] = Field(primary_key=True)
    license_key: str = Field(max_length=1024, index=True)
    feature_name: str = Field(max_length=256, index=True)
    is_enabled: bool = Field(default=False)
    cached_at: datetime = Field(default=datetime.utcnow, index=True)
    expires_at: datetime = Field(index=True)
    license_data: Optional[str] = Field(max_length=5000)  # Store full license JSON as string for reference


class SchedulerJob(SQLModel, table=True):
    id: str = Field(default=None, primary_key=True, nullable=False, max_length=255)
    next_run_time: float = Field(sa_column=Column(Float(), index=True))
    job_state: bytes = Field(sa_column=Column(LargeBinary(), nullable=False))

    def __repr__(self):
        return f"<SchedulerJob(id={self.id}, next_run_time={self.next_run_time})>"


class AgentVulnerabilities(SQLModel, table=True):
    __tablename__ = "agent_vulnerabilities"

    id: Optional[int] = Field(primary_key=True)
    cve_id: str = Field(default="UNKNOWN_CVE", max_length=50, index=True)
    severity: str = Field(default="UNKNOWN", max_length=50, index=True)
    title: str = Field(max_length=255)
    references: str = Field(default=None, max_length=2048)
    status: str = Field(default="Active", max_length=50, index=True)
    discovered_at: datetime = Field(index=True)
    remediated_at: Optional[datetime] = Field(default=None)
    epss_score: Optional[str] = Field(default=None, max_length=50)
    epss_percentile: Optional[str] = Field(default=None, max_length=50)
    package_name: Optional[str] = Field(default=None, max_length=255)

    # Not a foreign key (#1414): agents.agent_id is unique per Wazuh manager only, and InnoDB applied the
    # key's actions to every customer's rows with the id. A row is the agent's by its customer_code when
    # another agent carries the same id.
    agent_id: str = Field(
        sa_column=Column(
            String(256),
            index=True,
            nullable=False,
        ),
    )
    customer_code: Optional[str] = Field(foreign_key="customers.customer_code", max_length=50, index=True)

    # Read-only: the agent with this id (the first one, when several share it).
    agent: Optional["Agents"] = Relationship(
        sa_relationship_kwargs={"primaryjoin": "foreign(AgentVulnerabilities.agent_id) == Agents.agent_id", "viewonly": True},
    )

    def update_from_model(self, vulnerability_data):
        """Update vulnerability from external data source"""
        if hasattr(vulnerability_data, "cve_id"):
            self.cve_id = vulnerability_data.cve_id
        if hasattr(vulnerability_data, "severity"):
            self.severity = vulnerability_data.severity
        if hasattr(vulnerability_data, "title"):
            self.title = vulnerability_data.title
        if hasattr(vulnerability_data, "references"):
            self.references = vulnerability_data.references
        if hasattr(vulnerability_data, "detected_at"):
            self.discovered_at = vulnerability_data.detected_at
        if hasattr(vulnerability_data, "status"):
            self.status = vulnerability_data.status
        if hasattr(vulnerability_data, "epss_score"):
            self.epss_score = vulnerability_data.epss_score
        if hasattr(vulnerability_data, "epss_percentile"):
            self.epss_percentile = vulnerability_data.epss_percentile
        if hasattr(vulnerability_data, "package_name"):
            self.package_name = vulnerability_data.package_name
        if hasattr(vulnerability_data, "remediated_at"):
            self.remediated_at = vulnerability_data.remediated_at

    @classmethod
    def create_from_model(cls, vulnerability_data, agent_id, customer_code=None):
        """Create a new vulnerability record from external data"""
        return cls(
            cve_id=getattr(vulnerability_data, "cve_id", "UNKNOWN_CVE"),
            severity=getattr(vulnerability_data, "severity", "UNKNOWN"),
            title=getattr(vulnerability_data, "title", ""),
            references=getattr(vulnerability_data, "references", None),
            status=getattr(vulnerability_data, "status", "Active"),
            epss_score=getattr(vulnerability_data, "epss_score", None),
            epss_percentile=getattr(vulnerability_data, "epss_percentile", None),
            package_name=getattr(vulnerability_data, "package_name", None),
            discovered_at=getattr(vulnerability_data, "detected_at", datetime.utcnow()),
            agent_id=agent_id,
            customer_code=customer_code,
        )


class CustomerPortalSettings(SQLModel, table=True):
    __tablename__ = "customer_portal_settings"

    id: Optional[int] = Field(primary_key=True)
    title: str = Field(max_length=255, default="CoPilot")
    logo_base64: Optional[str] = Field(default=None, sa_column=Column(LONGTEXT))  # Use TEXT column for large base64 data
    logo_mime_type: Optional[str] = Field(default=None, max_length=50)  # e.g., "image/png", "image/jpeg"
    brand_color: Optional[str] = Field(default=None, max_length=9)  # e.g., "#RRGGBB" - used to theme customer-branded reports
    # Whether the portal's interface is themed with the brand color too (#1278). Off by
    # default: a color chosen for reports may not suit an interface.
    theme_from_brand_color: bool = Field(default=False, nullable=False, sa_column_kwargs={"server_default": false()})
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated

    @staticmethod
    def get_default_values() -> dict:
        """Get default values for restoration."""
        return {
            "title": "CoPilot",
            "logo_base64": None,
            "logo_mime_type": None,
            "brand_color": None,
            "theme_from_brand_color": False,
        }

    @classmethod
    def create_default(cls) -> "CustomerPortalSettings":
        """Create default settings."""
        defaults = cls.get_default_values()
        return cls(
            title=defaults["title"],
            logo_base64=defaults["logo_base64"],
            logo_mime_type=defaults["logo_mime_type"],
            brand_color=defaults["brand_color"],
            theme_from_brand_color=defaults["theme_from_brand_color"],
        )


class CustomerPortalBranding(SQLModel, table=True):
    """Per-customer branding override for the Customer Portal.

    ``customer_portal_settings`` (above) stays the *global default* for every
    customer. A row here is an optional override for one customer: when
    ``enabled`` is true the populated fields win, and any field left empty still
    falls back to the global default (so an override can customise only the
    title, only the logo, …). Flipping ``enabled`` to false — or deleting the row
    entirely — reverts the customer to the global defaults.

    Resolution lives in ``app/customer_portal/services/branding.py``; nothing
    should read this table directly.
    """

    __tablename__ = "customer_portal_branding"

    id: Optional[int] = Field(primary_key=True)
    # One override per customer. Hard FK: an override for a deleted customer is meaningless.
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=50, index=True, unique=True, nullable=False)
    enabled: bool = Field(default=True, nullable=False)
    title: Optional[str] = Field(default=None, max_length=255)
    logo_base64: Optional[str] = Field(default=None, sa_column=Column(LONGTEXT))  # LONGTEXT: base64 payloads are large
    logo_mime_type: Optional[str] = Field(default=None, max_length=50)  # e.g. "image/png", "image/jpeg"
    brand_color: Optional[str] = Field(default=None, max_length=9)  # e.g. "#RRGGBB"
    # NULL inherits the global choice; true/false overrides it for this customer (#1278).
    theme_from_brand_color: Optional[bool] = Field(default=None, nullable=True)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalAiReportSettings(SQLModel, table=True):
    """Per-customer switch for the Customer Portal's AI Analyst surfaces.

    One flag gates both portal surfaces at once: the "AI Analyst Insights" card
    on the overview and the "AI Report" tab on alert detail. It is **opt-in** —
    a customer with no row here does not get either, so AI-written findings are
    never exposed to an end customer until an operator turns them on.

    Deliberately separate from ``incident_management_ai_analyst_trigger_enabled``:
    that decides whether investigations *run* for a customer, this decides
    whether the customer gets to *read* the result. Running investigations for
    the SOC while keeping them internal is a valid configuration.

    Resolution lives in ``app/customer_portal/services/ai_reports.py``; nothing
    should read this table directly.
    """

    __tablename__ = "customer_portal_ai_report_settings"

    id: Optional[int] = Field(primary_key=True)
    # One row per customer. Hard FK: a setting for a deleted customer is meaningless.
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=50, index=True, unique=True, nullable=False)
    enabled: bool = Field(default=False, nullable=False)
    # Portal users may ask Talon to (re)investigate an alert (#1215). Only effective with
    # ``enabled``: a customer never starts an analysis it could not read. Opt-in as well.
    allow_customer_requests: bool = Field(default=False, nullable=False)
    # Requests the customer's portal users may make in any 24 hours; NULL = unlimited.
    # The portal never shows it: a request over the limit is simply refused with a message.
    daily_request_limit: Optional[int] = Field(default=None, nullable=True)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalAiRequest(SQLModel, table=True):
    """One AI analysis a portal user asked for (#1215).

    Talon creates the ``ai_analyst_job`` row only once it picks the request up, so these
    rows are what the per-alert cooldown and the per-customer daily limit count, and what
    stops a double click from starting two investigations before the job exists. They are
    also the record of who asked: a job carries no requester.

    ``alert_id`` is deliberately not a foreign key: deleting an alert must not hand its
    customer back the requests already spent on it.
    """

    __tablename__ = "customer_portal_ai_request"

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=50, index=True, nullable=False)
    alert_id: int = Field(nullable=False, index=True)
    requested_by_user_id: Optional[int] = Field(default=None)
    requested_by: str = Field(max_length=256, nullable=False)
    requested_at: datetime = Field(default_factory=now_utc, index=True)


class CustomerPortalSlaSettings(SQLModel, table=True):
    """Per-customer switch for the Customer Portal's SLA page (#1187).

    **Opt-in** like the AI report switch: a customer with no row here does not see
    the page, so the SOC's response-time figures reach an end customer only when an
    operator decided they should. The figures themselves are computed by SOC
    Management from the same tracking tables the analyst dashboard reads, through
    ``app/customer_portal/services/sla.py`` — nothing should read this table directly.
    """

    __tablename__ = "customer_portal_sla_settings"

    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=50, index=True, unique=True, nullable=False)
    enabled: bool = Field(default=False, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalActivitySettings(SQLModel, table=True):
    """Per-customer switch for the Customer Portal's Activity page (#1284).

    **Opt-in** like the SLA and AI report switches: a customer with no row here does not
    see the page. The figures are computed by ``app/customer_portal/services/activity.py``
    from the alert and case tables and the SLA clocks — nothing should read this table
    directly.
    """

    __tablename__ = "customer_portal_activity_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    enabled: bool = Field(default=False, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalNotificationSettings(SQLModel, table=True):
    """Per-customer switch for portal users' email and in-app notifications (#1282).

    **Opt-in** like the AI report and SLA switches: a customer with no row here sends
    its portal users nothing. Read only through
    ``app/customer_portal/services/notifications.py``.
    """

    __tablename__ = "customer_portal_notification_settings"

    id: Optional[int] = Field(primary_key=True)
    # Cascades: deleting a customer takes its switch with it rather than being refused.
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False, unique=True, index=True),
    )
    enabled: bool = Field(default=False, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)


class CustomerPortalNotificationPref(SQLModel, table=True):
    """A portal user's choice for one notification event (#1282).

    One row per (user, event), written only when the user saves their choices: a
    missing row reads as the defaults (in-app on, email off, alerts from High up).
    ``email`` is ``off`` | ``immediate`` | ``digest``; ``min_severity`` applies to
    new alerts only.
    """

    __tablename__ = "customer_portal_notification_pref"
    __table_args__ = (UniqueConstraint("user_id", "event", name="uq_portal_notification_pref_user_event"),)

    id: Optional[int] = Field(primary_key=True)
    user_id: int = Field(sa_column=Column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True))
    event: str = Field(max_length=40, nullable=False)
    in_app: bool = Field(default=True, nullable=False)
    email: str = Field(default="off", max_length=10, nullable=False)
    min_severity: Optional[str] = Field(default=None, max_length=20, nullable=True)
    updated_at: datetime = Field(default_factory=now_utc)


class CustomerPortalNotification(SQLModel, table=True):
    """One notification for one portal user (#1282): the bell's feed and the email queue.

    Written once per (user, ``dedupe_key``), so a retried or concurrent emission never
    notifies twice. ``in_app`` false keeps the row out of the bell (the user wants it
    by email only). ``email_mode`` is ``none`` | ``immediate`` | ``digest`` and
    ``email_status`` follows it: ``pending`` → ``sending`` (claimed) → ``sent`` |
    ``failed`` | ``skipped``. Times are naive UTC.
    """

    __tablename__ = "customer_portal_notification"
    __table_args__ = (UniqueConstraint("user_id", "dedupe_key", name="uq_portal_notification_user_dedupe"),)

    id: Optional[int] = Field(primary_key=True)
    user_id: int = Field(sa_column=Column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True))
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False, index=True),
    )
    event: str = Field(max_length=40, nullable=False)
    entity_type: str = Field(max_length=20, nullable=False)
    entity_id: int = Field(nullable=False)
    dedupe_key: str = Field(max_length=191, nullable=False)
    title: str = Field(max_length=255, nullable=False)
    body: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    severity: Optional[str] = Field(default=None, max_length=20, nullable=True)
    in_app: bool = Field(default=True, nullable=False)
    created_at: datetime = Field(default_factory=now_utc, index=True)
    read_at: Optional[datetime] = Field(default=None, nullable=True)
    email_mode: str = Field(default="none", max_length=10, nullable=False)
    email_status: Optional[str] = Field(default=None, max_length=10, nullable=True, index=True)
    emailed_at: Optional[datetime] = Field(default=None, nullable=True)
    email_error: Optional[str] = Field(default=None, max_length=500, nullable=True)


class CustomerPortalExposureSettings(SQLModel, table=True):
    """Per-customer switch for the Customer Portal's Exposure page (#1289).

    **Opt-in** like the SLA and AI report switches: a customer with no row here does not
    see the page. Its figures are read live from Wazuh (the vulnerability states in the
    indexer, SCA from the manager) through ``app/customer_portal/services/exposure*.py``,
    for the agents of the customers whose switch is on; nothing should read this table
    directly.
    """

    __tablename__ = "customer_portal_exposure_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    enabled: bool = Field(default=False, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalLanguageSettings(SQLModel, table=True):
    """The languages a customer's portal users may pick (#1310).

    English is always among them, and is the default: ``languages`` is stored with ``en``
    first. A customer with no row has English only. Read and written through
    ``app/customer_portal/services/languages.py``; nothing should read this table directly.
    """

    __tablename__ = "customer_portal_language_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    languages: List[str] = Field(default_factory=lambda: ["en"], sa_column=Column(JSON, nullable=False))
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalAuditSettings(SQLModel, table=True):
    """Per-customer switch for the Customer Portal's Audit Log page (#1298).

    **Opt-in** like the Activity and Exposure switches: a customer with no row here does not
    get the page. Its customer admins (#1296) read their tenant's audit trail through
    ``app/customer_portal/services/audit.py``; nothing should read this table directly.
    """

    __tablename__ = "customer_portal_audit_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    enabled: bool = Field(default=False, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalSocRequestSettings(SQLModel, table=True):
    """Per-customer switch for "Ask the SOC" in the Customer Portal (#1305).

    **Opt-in** like the other portal switches: a customer with no row cannot ask. The
    daily limit counts the customer's questions over any 24 hours (NULL = unlimited);
    it is never shown to the customer. Read through ``customer_portal/services/soc_requests.py``.
    """

    __tablename__ = "customer_portal_soc_request_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    enabled: bool = Field(default=False, nullable=False)
    daily_request_limit: Optional[int] = Field(default=None)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalSocRequest(SQLModel, table=True):
    """One question a portal user asked the SOC about an alert or a case (#1305).

    Exactly one of ``case_id`` / ``alert_id`` is the question's target: a question on a
    case, or on an alert the customer chose to keep it on. A question asked from an alert
    but filed on a case (new or already open) has ``case_id`` set and the alert in
    ``origin_alert_id``, informational only. Both targets cascade: a deleted alert or case
    takes its questions with it. The question's text is also left as a comment on the
    target, signed by the user, so the SOC answers where it already works.

    ``status`` is ``open`` until the SOC answers: its first comment on the target after
    the question, or an analyst marking it answered (a reply by phone).
    """

    __tablename__ = "customer_portal_soc_request"

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False, index=True),
    )
    case_id: Optional[int] = Field(
        default=None,
        sa_column=Column(ForeignKey("incident_management_case.id", ondelete="CASCADE"), nullable=True, index=True),
    )
    alert_id: Optional[int] = Field(
        default=None,
        sa_column=Column(ForeignKey("incident_management_alert.id", ondelete="CASCADE"), nullable=True, index=True),
    )
    origin_alert_id: Optional[int] = Field(default=None, nullable=True)
    question: str = Field(sa_column=Column(Text, nullable=False))
    urgency: str = Field(max_length=16, nullable=False, default="normal")
    status: str = Field(max_length=16, nullable=False, default="open", index=True)
    comment_id: Optional[int] = Field(default=None, nullable=True)
    requested_by_user_id: Optional[int] = Field(default=None)
    requested_by: str = Field(max_length=256, nullable=False)
    requested_at: datetime = Field(default_factory=now_utc, index=True)
    answered_at: Optional[datetime] = Field(default=None, nullable=True)
    # Who answered, for the SOC; never sent to the portal.
    answered_by: Optional[str] = Field(default=None, max_length=256, nullable=True)
    answered_via: Optional[str] = Field(default=None, max_length=16, nullable=True)  # comment | manual
    # The Talon portal chat draft this question was filed from (talon-analyst D97, PC-3): it marks
    # the request "drafted with Talon" for the SOC and makes filing a draft idempotent. Set in the
    # row's first insert (``soc_requests._reserve``); unique, so a draft is filed at most once.
    talon_draft_id: Optional[str] = Field(
        default=None,
        sa_column=Column(String(36), nullable=True, unique=True, index=True),
    )


class CustomerPortalChatSettings(SQLModel, table=True):
    """Per-customer switches for Talon chat in the Customer Portal (talon-analyst D97, PC-3).

    **Opt-in** like the other portal switches: a customer with no row cannot chat. Written by an
    admin only and audited (``talon_portal_chat.update``); ``version`` is bumped by every write and
    recorded by talon-analyst per turn. talon-analyst reads this row itself, over its read-only
    MySQL user, before every model request, so a portal that forgot its own check can't get around
    it. The chat is on only with ``portal_chat_enabled``, a ``daily_message_limit`` and the
    customer's AI reports on (``customer_portal/services/talon_chat.py``).
    """

    __tablename__ = "customer_portal_chat_settings"

    id: Optional[int] = Field(default=None, primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    portal_chat_enabled: bool = Field(default=False, nullable=False)
    # Raw log search on the customer's own indices (D97 Q2), off by default.
    log_search_enabled: bool = Field(default=False, nullable=False)
    # Portal turns per customer per UTC day, 1 to 100,000; required while the chat is on.
    daily_message_limit: Optional[int] = Field(default=None, nullable=True)
    # Portal turns per portal user per UTC day, 1 to ``daily_message_limit``.
    user_daily_message_limit: Optional[int] = Field(default=None, nullable=True)
    version: int = Field(default=1, nullable=False)
    updated_by: Optional[int] = Field(default=None, nullable=True)  # the admin's user id
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)


class CustomerKnowledgeItem(SQLModel, table=True):
    """A fact the SOC recorded about a customer (talon-analyst SPEC D98, plan K1): a network zone, a
    public range, what a host is for, activity to expect.

    One table for every kind: ``value`` is JSON, validated per kind on write by the models in
    ``customer_knowledge/schema/customer_knowledge.py``, so a new kind needs no migration.
    talon-analyst reads ``approved`` rows over its read-only MySQL user and matches them to each
    alert; it never writes here. ``status`` and ``source`` have no default: the service sets them, and
    a row written any other way must not come out approved. They stay ``approved`` and ``soc`` until
    customer editing brings its approval queue. ``natural_key`` is the service's: what makes two facts
    of a customer the same one. ``version`` rises on each change, so two edits can't undo each other.
    Rows are hard-deleted; the audit log keeps what they held. ``expires_at`` is naive UTC.
    """

    __tablename__ = "customer_knowledge_item"
    __table_args__ = (
        Index("ix_customer_knowledge_item_customer_kind", "customer_code", "kind"),
        UniqueConstraint("customer_code", "natural_key", name="uq_customer_knowledge_item_natural_key"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    # CASCADE: deleting a customer deletes its facts, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    branch: str = Field(max_length=32, nullable=False)
    kind: str = Field(max_length=32, nullable=False)
    value: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    note: Optional[str] = Field(default=None, max_length=200, nullable=True)
    status: str = Field(max_length=16, nullable=False)
    source: str = Field(max_length=16, nullable=False)
    natural_key: Optional[str] = Field(default=None, max_length=320, nullable=True)
    version: int = Field(default=1, nullable=False)
    expires_at: Optional[datetime] = Field(default=None, nullable=True)
    created_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_by_user_id: Optional[int] = Field(default=None, nullable=True)
    updated_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)


class CustomerPortalIocEnrichmentSettings(SQLModel, table=True):
    """Per-customer switch for Threat Intel enrichment of IOCs in the Customer Portal (#1318).

    **Opt-in** like the other portal switches: a customer with no row gets no enrichment. The
    daily limit counts the customer's lookups that reached VirusTotal or OpenCTI over any 24
    hours (NULL = unlimited); a result served from the cache never counts. Read through
    ``customer_portal/services/ioc_enrichment.py``.
    """

    __tablename__ = "customer_portal_ioc_enrichment_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    enabled: bool = Field(default=False, nullable=False)
    daily_lookup_limit: Optional[int] = Field(default=None)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class CustomerPortalIocEnrichment(SQLModel, table=True):
    """What one Threat Intel source said about one IOC value, for one customer (#1318).

    The portal's cache: a lookup writes one row per source that answered (``found`` or
    ``not_found``; a failure is never stored), and the portal reads it back for every IOC with
    that value. Keyed per customer on purpose: a shared row would let one tenant read, from
    its date, that another tenant met the same IOC. ``value_sha256`` is the normalized value's
    digest (the value itself can be longer than an index allows); ``details`` is the bounded
    projection the portal shows, never a source's raw answer.
    """

    __tablename__ = "customer_portal_ioc_enrichment"
    __table_args__ = (
        UniqueConstraint("customer_code", "value_sha256", "source", name="uq_customer_portal_ioc_enrichment_customer_value_source"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False),
    )
    value_sha256: str = Field(max_length=64, nullable=False)
    value: str = Field(sa_column=Column(Text, nullable=False))
    source: str = Field(max_length=16, nullable=False)  # virustotal | opencti
    status: str = Field(max_length=16, nullable=False)  # found | not_found
    verdict: Optional[str] = Field(default=None, max_length=16, nullable=True)
    details: Optional[dict] = Field(default=None, sa_column=Column(JSON, nullable=True))
    checked_at: datetime = Field(default_factory=now_utc)


class CustomerPortalIocLookup(SQLModel, table=True):
    """One lookup a portal user sent to the Threat Intel sources (#1318).

    Written under the customer's settings lock before the sources are asked, so the daily
    limit and "already being checked" hold across two clicks; removed again when no source
    answered, so a failure costs the customer nothing. ``completed_at`` is NULL while the
    lookup runs. Rows older than a week are pruned.
    """

    __tablename__ = "customer_portal_ioc_lookup"

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = Field(
        sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False, index=True),
    )
    value_sha256: str = Field(max_length=64, nullable=False, index=True)
    requested_by_user_id: Optional[int] = Field(default=None)
    requested_at: datetime = Field(default_factory=now_utc, index=True)
    completed_at: Optional[datetime] = Field(default=None, nullable=True)
    # Who reserved it: NULL for the portal's own check, ``talon`` for Talon portal chat's lookup
    # meter (talon-analyst D97), which may complete only its own rows.
    reserved_by: Optional[str] = Field(default=None, max_length=16, nullable=True)


class CustomerWafInstance(SQLModel, table=True):
    """A SOCFortress WAF deployment that CoPilot talks to on a customer's behalf (#1165).

    Deliberately not a 3rd-party integration: the WAF is SOCFortress's own product,
    CoPilot manages it directly (reads events, blocks IPs), and a customer may run
    several — one row per WAF, told apart by ``name``, instead of the
    ``instance_name`` plumbing the integrations tables need.

    ``service_token_encrypted`` holds a ``wafst_…`` service token Fernet-encrypted
    with the dedicated ``WAF_TOKEN_ENCRYPTION_KEY`` (not the TOTP key, so rotating one
    can never strand the other). The plaintext is write-only: it is never returned by
    any route or written to a log; ``token_prefix`` is what the UI shows.

    ``last_verified_role`` caches the WAF role the token's user held at the last
    connection check, so the UI can show "read-only" vs "can block" without a round
    trip to the WAF. It is a hint, not an authorisation — the WAF enforces the role.
    """

    __tablename__ = "customer_waf_instances"
    __table_args__ = (UniqueConstraint("customer_code", "name", name="uq_customer_waf_instances_customer_name"),)

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: customer deletion only deletes the customer row, and a WAF config for a
    # deleted customer is meaningless — a plain FK would block the delete instead.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    name: str = Field(max_length=100, nullable=False)  # e.g. "prod-eu"; unique per customer
    api_url: str = Field(max_length=1024, nullable=False)
    service_token_encrypted: str = Field(sa_column=Column(Text, nullable=False))
    token_prefix: str = Field(max_length=20, nullable=False)
    # Off unless the operator opts in (#1167): WAFs ship a self-signed admin certificate that doesn't
    # cover their public address. The column's server_default (1) only affects raw SQL inserts —
    # every row CoPilot writes sets this explicitly from the API schema.
    verify_tls: bool = Field(default=False, nullable=False)
    ca_cert_pem: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    enabled: bool = Field(default=True, nullable=False)
    last_verified_at: Optional[datetime] = Field(default=None)
    last_verified_role: Optional[str] = Field(default=None, max_length=50)
    created_by: Optional[int] = Field(default=None)  # User ID
    created_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    updated_by: Optional[int] = Field(default=None)  # User ID
    updated_at: Optional[datetime] = Field(default=None)

    # Event forwarding into the SIEM (#1169). All NULL until "Set up event forwarding"
    # runs; every object provisioned is recorded here so it can be torn down again.
    # Stream and index set are per *customer* (siblings carry the same ids); the input
    # and the WAF-side forwarder are per WAF.
    syslog_host: Optional[str] = Field(default=None, max_length=255)  # what the WAF can reach
    syslog_port: Optional[int] = Field(default=None)
    graylog_input_id: Optional[str] = Field(default=None, max_length=64)
    graylog_stream_id: Optional[str] = Field(default=None, max_length=64)
    graylog_index_set_id: Optional[str] = Field(default=None, max_length=64)
    waf_forwarder_id: Optional[str] = Field(default=None, max_length=64)
    forwarding_provisioned_at: Optional[datetime] = Field(default=None)


class UbaProvisionedResource(SQLModel, table=True):
    """A Graylog object (or Wazuh rules file) UBA setup made or took on for a customer (#1241).

    UBA rollback removes what this table says the customer owns, after checking each
    object still looks like what setup made, instead of deleting whatever carries a
    "UBA ..." title. Setup records every object it creates *or* finds by title
    (``origin`` ``created`` / ``found``); a rollback of a customer set up before this
    table existed takes its objects on by title and structure (``adopted``). A
    removed object keeps its row with ``removed_at`` set, so the history stays readable.

    ``shared``: used by every customer (the "UBA ALERTS" input, the Wazuh rules file).
    Rollback removes the input only once no other customer has a UBA alerts stream,
    and never removes the Wazuh rules.
    """

    __tablename__ = "uba_provisioned_resource"
    __table_args__ = (UniqueConstraint("customer_code", "kind", "graylog_id", name="uq_uba_provisioned_resource"),)

    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    # feed_stream | routing_rule | routing_pipeline | output | alerts_stream | alerts_input | wazuh_rules
    kind: str = Field(max_length=32, nullable=False)
    graylog_id: str = Field(max_length=255, nullable=False)  # the Graylog id; the file name for wazuh_rules
    title: str = Field(max_length=255, nullable=False)
    source: Optional[str] = Field(default=None, max_length=16)  # WAZUH | O365 (per-source objects)
    shared: bool = Field(default=False, nullable=False)
    origin: str = Field(max_length=16, nullable=False)  # created | found | adopted
    created_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)  # last seen by setup
    removed_at: Optional[datetime] = Field(default=None)
    removed_by_rollback_id: Optional[int] = Field(default=None)


class UbaRollback(SQLModel, table=True):
    """One UBA rollback of a customer (#1241): what Graylog held before, every step and
    the checks that the customer's standard pipeline still runs. ``snapshot`` is the
    record a rollback can be undone from (set-up again recreates the objects)."""

    __tablename__ = "uba_rollback"

    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    status: str = Field(max_length=16, nullable=False)  # running | completed | partial | failed
    started_at: datetime = Field(default_factory=now_utc, nullable=False)
    finished_at: Optional[datetime] = Field(default=None)
    actor_user_id: Optional[int] = Field(default=None)
    actor_username: Optional[str] = Field(default=None, max_length=256)
    message: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    snapshot: Optional[dict] = Field(default=None, sa_column=Column(JSON, nullable=True))
    steps: Optional[list] = Field(default=None, sa_column=Column(JSON, nullable=True))
    verification: Optional[list] = Field(default=None, sa_column=Column(JSON, nullable=True))


class VulnerabilityReport(SQLModel, table=True):
    __tablename__ = "vulnerability_reports"

    id: Optional[int] = Field(primary_key=True)

    # Report metadata
    report_name: str = Field(max_length=255, nullable=False)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=50, index=True, nullable=False)

    # MinIO storage details
    bucket_name: str = Field(max_length=255, nullable=False, default="vulnerability-reports")
    object_key: str = Field(max_length=1024, nullable=False)  # Path: customer_code/report_name_timestamp.csv
    file_name: str = Field(max_length=255, nullable=False)  # CSV filename
    file_size: int = Field(nullable=False)  # File size in bytes
    file_hash: str = Field(max_length=128, nullable=False)  # SHA-256 hash

    # Report generation details
    generated_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    generated_by: int = Field(nullable=False)  # User ID who generated the report

    # Report filters applied
    filters_json: Optional[str] = Field(sa_column=Column(Text, nullable=True))  # JSON string of filters used

    # Statistics
    total_vulnerabilities: int = Field(default=0)
    critical_count: int = Field(default=0)
    high_count: int = Field(default=0)
    medium_count: int = Field(default=0)
    low_count: int = Field(default=0)

    # Status
    status: str = Field(max_length=50, default="completed", index=True)  # completed, failed, processing
    error_message: Optional[str] = Field(sa_column=Column(Text, nullable=True))

    # Relationship to Customers table
    customer: Optional["Customers"] = Relationship()


class SCAReport(SQLModel, table=True):
    __tablename__ = "sca_reports"

    id: Optional[int] = Field(primary_key=True)

    # Report metadata
    report_name: str = Field(max_length=255, nullable=False)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=50, index=True, nullable=False)

    # MinIO storage details
    bucket_name: str = Field(max_length=255, nullable=False, default="sca-reports")
    object_key: str = Field(max_length=1024, nullable=False)  # Path: customer_code/report_name_timestamp.csv
    file_name: str = Field(max_length=255, nullable=False)  # CSV filename
    file_size: int = Field(nullable=False, default=0)  # File size in bytes
    file_hash: str = Field(max_length=128, nullable=False, default="pending")  # SHA-256 hash

    # Report generation details
    generated_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    generated_by: int = Field(nullable=False)  # User ID who generated the report

    # Report filters applied
    filters_json: Optional[str] = Field(sa_column=Column(Text, nullable=True))  # JSON string of filters used

    # SCA Statistics
    total_policies: int = Field(default=0)  # Number of policy results in report
    total_checks: int = Field(default=0)  # Sum of all checks across policies
    passed_count: int = Field(default=0)  # Sum of passed checks
    failed_count: int = Field(default=0)  # Sum of failed checks
    invalid_count: int = Field(default=0)  # Sum of invalid/not applicable checks

    # Status tracking (for background generation)
    status: str = Field(max_length=50, default="processing", index=True)  # processing, completed, failed
    error_message: Optional[str] = Field(sa_column=Column(Text, nullable=True))

    # Relationship to Customers table
    customer: Optional["Customers"] = Relationship()


class IncidentManagementCustomerReport(SQLModel, table=True):
    __tablename__ = "incident_management_customer_reports"

    id: Optional[int] = Field(primary_key=True)

    # Report metadata
    report_name: str = Field(max_length=255, nullable=False)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=50, index=True, nullable=False)

    # MinIO storage details (standard blob-pointer set)
    bucket_name: str = Field(max_length=255, nullable=False, default="incident-management-reports")
    object_key: str = Field(max_length=1024, nullable=False)  # Path: customer_code/report_name_timestamp.pdf
    file_name: str = Field(max_length=255, nullable=False)  # PDF filename
    file_size: int = Field(nullable=False, default=0)  # File size in bytes
    file_hash: str = Field(max_length=128, nullable=False, default="pending")  # SHA-256 hash

    # Report generation details
    generated_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    generated_by: int = Field(nullable=False)  # User ID who generated the report
    generated_by_role: Optional[str] = Field(max_length=50, default=None)  # admin | analyst | customer_user

    # Reporting period (naive UTC, matches incident_management_* timestamps)
    date_from: datetime = Field(nullable=False)
    date_to: datetime = Field(nullable=False)

    # Report filters applied
    filters_json: Optional[str] = Field(sa_column=Column(Text, nullable=True))  # JSON string of filters used

    # Snapshot statistics (so the UI can preview without opening the PDF)
    total_alerts: int = Field(default=0)
    total_cases: int = Field(default=0)
    open_cases: int = Field(default=0)
    closed_cases: int = Field(default=0)

    # Whether an analyst/admin-generated report is shared with the customer portal.
    # Customer-generated reports are always visible to the customer regardless of this flag.
    visible_to_customer: bool = Field(default=False)

    # Status tracking (for background generation)
    status: str = Field(max_length=50, default="processing", index=True)  # processing, completed, failed
    error_message: Optional[str] = Field(sa_column=Column(Text, nullable=True))

    # Relationship to Customers table
    customer: Optional["Customers"] = Relationship()


class EventSources(SQLModel, table=True):
    __tablename__ = "event_sources"

    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(
        foreign_key="customers.customer_code",
        max_length=50,
        index=True,
        nullable=False,
    )
    name: str = Field(max_length=255, nullable=False)
    index_pattern: str = Field(max_length=1024, nullable=False)
    event_type: str = Field(max_length=50, nullable=False)  # EDR, EPP, Cloud Integration, Network Security
    time_field: str = Field(max_length=255, nullable=False, default="timestamp")
    enabled: bool = Field(default=True)
    # List of {key, label, width?} dicts. NULL/empty means "use the frontend's
    # hardcoded defaults" so behaviour for un-customised sources is unchanged.
    displayed_columns: Optional[List[dict]] = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
    )
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    customer: Optional["Customers"] = Relationship()

    def update_from_model(self, source_data):
        """Apply only the fields the caller explicitly set on source_data.

        Pydantic 2's `model_dump(exclude_unset=True)` filters to fields the
        client actually sent, so partial updates (e.g. PUT with just
        `displayed_columns`) don't clobber unrelated columns to NULL. The
        same dump recursively flattens nested Pydantic models (DisplayColumn)
        into plain dicts, which is what the JSON column requires —
        SQLAlchemy's json_serializer otherwise raises "Object of type
        DisplayColumn is not JSON serializable" on commit.
        """
        data = source_data.model_dump(exclude_unset=True) if hasattr(source_data, "model_dump") else {}
        for field in ("name", "index_pattern", "event_type", "time_field", "enabled", "displayed_columns"):
            if field in data:
                setattr(self, field, data[field])
        self.updated_at = datetime.utcnow()


class EnabledDashboards(SQLModel, table=True):
    __tablename__ = "enabled_dashboards"
    __table_args__ = (
        UniqueConstraint(
            "customer_code",
            "event_source_id",
            "library_card",
            "template_id",
            name="uq_enabled_dashboard",
        ),
    )

    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(
        foreign_key="customers.customer_code",
        max_length=50,
        index=True,
        nullable=False,
    )
    event_source_id: int = Field(foreign_key="event_sources.id", nullable=False, index=True)
    library_card: str = Field(max_length=255, nullable=False)
    template_id: str = Field(max_length=255, nullable=False)
    display_name: str = Field(max_length=255, nullable=False)
    created_at: datetime = Field(default_factory=datetime.utcnow)

    # Relationships
    customer: Optional["Customers"] = Relationship()
    event_source: Optional["EventSources"] = Relationship()


class CustomDashboardTemplates(SQLModel, table=True):
    """User-authored dashboard templates, the DB-backed twin of the JSON files
    under ``app/siem/dashboard_templates/``.

    Built-in templates ship on disk and are addressed by
    ``(library_card=<category dir>, template_id=<file stem>)``. Custom ones live
    here and are addressed by ``(library_card="custom", template_id=<template_key>)``
    so ``enabled_dashboards`` — and therefore the dashboard viewer, the panel-data
    endpoint and the Customer Portal — keep working unchanged for both kinds.

    ``customer_code`` is nullable on purpose: NULL means "shared with every
    customer" (the usual case for a reusable integration template), while a value
    scopes the template to that tenant only.
    """

    __tablename__ = "custom_dashboard_templates"

    id: Optional[int] = Field(primary_key=True)
    # Stable slug used as `enabled_dashboards.template_id`. Renaming the title
    # never changes it, so enabled dashboards survive edits.
    template_key: str = Field(max_length=255, nullable=False, index=True, unique=True)
    customer_code: Optional[str] = Field(
        default=None,
        foreign_key="customers.customer_code",
        max_length=50,
        index=True,
        nullable=True,
    )
    title: str = Field(max_length=255, nullable=False)
    description: str = Field(default="", max_length=2048)
    # Card metadata — mirrors the on-disk `_card.json` so custom templates can be
    # rendered by the same category/template cards as the built-ins.
    vendor: str = Field(default="Custom", max_length=255)
    product: str = Field(default="", max_length=255)
    event_type: str = Field(default="Custom", max_length=50)
    tags: Optional[List[str]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    color: str = Field(default="#38bdf8", max_length=9)
    icon: str = Field(default="dashboard", max_length=50)
    # Lucene applied on top of every panel query (the dashboard-wide filter).
    default_query: str = Field(default="*", max_length=4096)
    # List of panel dicts, same shape as the on-disk template `panels` array.
    panels: List[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_by: Optional[str] = Field(default=None, max_length=255)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    customer: Optional["Customers"] = Relationship()


class AiAnalystJob(SQLModel, table=True):
    __tablename__ = "ai_analyst_job"

    id: str = Field(primary_key=True, max_length=64)
    alert_id: int = Field(nullable=False, index=True)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=64, index=True, nullable=False)
    status: str = Field(default="pending", max_length=50, index=True)  # pending, running, completed, failed
    alert_type: Optional[str] = Field(default=None, max_length=64)
    triggered_by: str = Field(max_length=50, nullable=False)  # scheduled, manual, webhook
    template_used: Optional[str] = Field(default=None, max_length=128)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    started_at: Optional[datetime] = Field(default=None)
    completed_at: Optional[datetime] = Field(default=None)
    error_message: Optional[str] = Field(sa_column=Column(Text), default=None)

    customer: Optional["Customers"] = Relationship()
    reports: list["AiAnalystReport"] = Relationship(back_populates="job")


#: One report per job. Talon writes a job's report once (it checks before every attempt), so
#: a second one is a retried POST whose answer was lost; the index makes CoPilot refuse it
#: (409) rather than file a duplicate. Migration ``a5b1c0d2e3f4``.
REPORT_JOB_UNIQUE = "uq_ai_analyst_report_job_id"


class AiAnalystReport(SQLModel, table=True):
    __tablename__ = "ai_analyst_report"
    __table_args__ = (UniqueConstraint("job_id", name=REPORT_JOB_UNIQUE),)

    id: Optional[int] = Field(primary_key=True)
    job_id: str = Field(foreign_key="ai_analyst_job.id", max_length=64, nullable=False, index=True)
    alert_id: int = Field(nullable=False, index=True)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=64, index=True, nullable=False)
    severity_assessment: Optional[str] = Field(default=None, max_length=50)  # Critical, High, Medium, Low, Informational
    report_markdown: Optional[str] = Field(sa_column=Column(LONGTEXT), default=None)
    summary: Optional[str] = Field(sa_column=Column(Text), default=None)
    recommended_actions: Optional[str] = Field(sa_column=Column(Text), default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)

    job: Optional["AiAnalystJob"] = Relationship(back_populates="reports")
    iocs: list["AiAnalystIoc"] = Relationship(back_populates="report")
    customer: Optional["Customers"] = Relationship()


class AiAnalystIoc(SQLModel, table=True):
    __tablename__ = "ai_analyst_ioc"

    id: Optional[int] = Field(primary_key=True)
    report_id: int = Field(foreign_key="ai_analyst_report.id", nullable=False, index=True)
    alert_id: int = Field(nullable=False, index=True)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=64, index=True, nullable=False)
    ioc_value: str = Field(max_length=512, nullable=False)
    ioc_type: str = Field(max_length=50, nullable=False)  # ip, domain, hash, process, url, user, command
    vt_verdict: str = Field(default="unknown", max_length=50)  # malicious, suspicious, clean, unknown
    vt_score: Optional[str] = Field(default=None, max_length=32)
    details: Optional[str] = Field(sa_column=Column(Text), default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)

    report: Optional["AiAnalystReport"] = Relationship(back_populates="iocs")
    customer: Optional["Customers"] = Relationship()
    ioc_reviews: list["AiAnalystIocReview"] = Relationship(back_populates="ioc")


class AiAnalystReview(SQLModel, table=True):
    __tablename__ = "ai_analyst_review"
    __table_args__ = (
        UniqueConstraint(
            "report_id",
            "reviewer_user_id",
            name="uq_ai_analyst_review_report_reviewer",
        ),
    )

    id: Optional[int] = Field(primary_key=True)
    report_id: int = Field(foreign_key="ai_analyst_report.id", nullable=False, index=True)
    alert_id: int = Field(nullable=False, index=True)
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=64, index=True, nullable=False)
    reviewer_user_id: int = Field(nullable=False, index=True)
    overall_verdict: Optional[str] = Field(default=None, max_length=4)  # up, down
    template_choice: Optional[str] = Field(default=None, max_length=7)  # correct, wrong, partial
    template_used: Optional[str] = Field(default=None, max_length=128)
    rating_instructions: Optional[int] = Field(default=None)  # 1–5
    rating_artifacts: Optional[int] = Field(default=None)  # 1–5
    rating_severity: Optional[int] = Field(default=None)  # 1–5
    missing_steps: Optional[str] = Field(sa_column=Column(Text), default=None)
    suggested_edits: Optional[str] = Field(sa_column=Column(Text), default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    updated_at: Optional[datetime] = Field(default=None)

    report: Optional["AiAnalystReport"] = Relationship()
    customer: Optional["Customers"] = Relationship()
    ioc_reviews: list["AiAnalystIocReview"] = Relationship(back_populates="review")
    palace_lessons: list["AiAnalystPalaceLesson"] = Relationship(back_populates="review")


class AiAnalystIocReview(SQLModel, table=True):
    __tablename__ = "ai_analyst_ioc_review"

    id: Optional[int] = Field(primary_key=True)
    review_id: int = Field(foreign_key="ai_analyst_review.id", nullable=False, index=True)
    ioc_id: int = Field(foreign_key="ai_analyst_ioc.id", nullable=False, index=True)
    verdict_correct: bool = Field(nullable=False)
    note: Optional[str] = Field(sa_column=Column(Text), default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)

    review: Optional["AiAnalystReview"] = Relationship(back_populates="ioc_reviews")
    ioc: Optional["AiAnalystIoc"] = Relationship(back_populates="ioc_reviews")


class AiAnalystPalaceLesson(SQLModel, table=True):
    __tablename__ = "ai_analyst_palace_lesson"

    id: Optional[int] = Field(primary_key=True)
    review_id: Optional[int] = Field(foreign_key="ai_analyst_review.id", default=None, index=True)  # nullable — can be standalone
    customer_code: str = Field(foreign_key="customers.customer_code", max_length=64, index=True, nullable=False)
    lesson_type: str = Field(max_length=20, nullable=False)  # environment, false_positives, assets, threat_intel
    lesson_text: str = Field(sa_column=Column(Text, nullable=False))
    durability: str = Field(default="durable", max_length=8)  # one_off, durable
    status: str = Field(default="pending", max_length=8, index=True)  # pending, ingested, failed, expired
    # drawer_id returned by mempalace add_drawer — required to call
    # delete_drawer later when the durability sweeper expires one-offs.
    # Nullable because legacy rows predate this column and because the
    # drainer may fail to capture it if NanoClaw returns a malformed body.
    # 255, not 64: MemPalace ids are `drawer_<wing>_<room>_<24 hex>` and the
    # wing is the customer code, so a long code overflowed 64 (migration
    # `a5b1c0d2e3f5`).
    drawer_id: Optional[str] = Field(default=None, max_length=255, index=True)
    ingested_at: Optional[datetime] = Field(default=None)
    # Timestamp of the sweeper's delete_drawer call. Set when status flips
    # from 'ingested' → 'expired' so audit queries can tell "never swept"
    # apart from "swept but failed".
    expired_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)

    review: Optional["AiAnalystReview"] = Relationship(back_populates="palace_lessons")
    customer: Optional["Customers"] = Relationship()


# ---------------------------------------------------------------------------
# Notification routing
#
# Per-customer "where do we tell someone about an investigation result"
# config. Phase 1 ships with two delivery channels — Slack incoming
# webhooks and SMTP email — and is intentionally provider-direct (no
# Shuffle dependency yet). Phase 2 adds a `customer_shuffle_integrations`
# table and an `integration_id` FK on the routes table to layer Shuffle's
# 3,000+ app catalog on top, without breaking the Phase 1 routes.
#
# Triggers and severities are stored as plain strings (not enums) on
# purpose — adding a new trigger or severity tier later is a data-only
# change, no migration. The CRUD layer enforces the v1 set.
# ---------------------------------------------------------------------------


class CustomerNotificationRoute(SQLModel, table=True):
    __tablename__ = "customer_notification_route"

    id: Optional[int] = Field(primary_key=True)

    # Nullable because an internal-scope route belongs to no tenant: assignment
    # notifications go to the SOC, not to the customer whose alert was assigned.
    # The CRUD layer enforces the invariant both ways —
    # scope='customer' => customer_code IS NOT NULL; scope='internal' => NULL.
    customer_code: Optional[str] = Field(
        default=None,
        foreign_key="customers.customer_code",
        max_length=64,
        index=True,
        nullable=True,
    )

    # 'customer' — delivers to the end customer's channel.
    # 'internal'  — delivers to the SOC's own channel, tenant-agnostic. This is
    #               where assignment notifications land, so analyst chatter
    #               never reaches a customer's Slack.
    scope: str = Field(default="customer", max_length=16, nullable=False, index=True)

    # 'static'   — destination comes from `config`.
    # 'assignee' — resolve the event's assignee to their email at dispatch time.
    #              Only valid on channels whose supports_recipient_modes allows
    #              it (a webhook targets a fixed URL, so it cannot).
    recipient_mode: str = Field(default="static", max_length=16, nullable=False)

    # An analyst picking up their own alert doesn't need an email about it.
    notify_on_self_assign: bool = Field(default=False, nullable=False)

    # Human label shown in the UI list. Without this, users would have to
    # mentally parse channel+destination columns to identify a rule.
    name: str = Field(max_length=128, nullable=False)

    # 'investigation_complete' (any successful investigation, regardless
    # of verdict) or 'severity_critical_or_high' (Critical/High only).
    # Stored as string so adding new triggers later is a data-only change.
    trigger: str = Field(max_length=64, nullable=False, index=True)

    # Always 'shuffle' on the current code path — the column kept its
    # varchar shape so we can re-introduce direct channels (raw webhook,
    # PagerDuty REST, etc.) later without a migration. Pairs with the
    # shuffle_integration_id FK to scope the dispatch to a specific org.
    channel: str = Field(max_length=32, nullable=False)

    # Free-form destination hint (Slack channel, email recipient,
    # handle, etc.) — Shuffle's app agent figures out how to route it
    # within the authenticated app at dispatch time.
    destination: str = Field(sa_column=Column(Text, nullable=False))

    # 'Critical' | 'High' | 'Medium' | 'Low' | 'Informational'. Inclusive
    # — a 'High' route fires on Critical and High.
    min_severity: str = Field(max_length=20, nullable=False, default="Medium")

    # Optional Jinja-style override for the dispatched message body.
    # Default templates live in the service layer; this lets a customer
    # tune wording without a code change. Phase 4 ships the polished
    # default set; Phase 1 ships a no-frills fallback.
    format_template: Optional[str] = Field(sa_column=Column(Text), default=None)

    enabled: bool = Field(default=True, nullable=False)

    # Denormalized for the UI list so we can show "fired 2h ago" without
    # joining the dispatch log on every render. Maintained by the
    # dispatch service.
    last_dispatched_at: Optional[datetime] = Field(default=None)
    dispatch_count: int = Field(default=0, nullable=False)

    # CoPilot user who created the route — audit trail for change
    # management. Populated from the auth context in the route handler.
    created_by: Optional[str] = Field(default=None, max_length=128)

    # A named template from `notification_template`, or NULL to use the inline
    # `format_template` / channel default. Plain nullable FK: deleting a template
    # must not cascade away the routes using it, so the CRUD layer clears this
    # instead — see `delete_template`.
    template_id: Optional[int] = Field(default=None, foreign_key="notification_template.id", index=True)

    # Per-channel settings, as a JSON string validated against the provider's
    # declared `config_schema`. This replaced a column-per-channel-per-setting
    # scheme that required a migration for every new channel; adding one is now
    # a data-only change.
    #
    # Shapes (see each provider's ConfigSchema for the authority):
    #   shuffle -> {"app_id": …, "app_name": …}
    #   webhook -> {"url": …, "method": …, "headers": {…}, "include_full_report": bool}
    #
    # Stored as Text rather than a native JSON column for portability across
    # the MySQL/SQLite backends, matching how webhook_headers was stored.
    config: Optional[str] = Field(sa_column=Column(Text), default=None)

    # `shuffle_integration_id` stays a real column while the rest of the Shuffle
    # settings moved into `config`: it is a foreign key, and burying an FK
    # inside JSON gives up referential integrity and the cross-tenant check the
    # dispatcher relies on.
    shuffle_integration_id: Optional[int] = Field(
        default=None,
        foreign_key="customer_shuffle_integration.id",
        index=True,
    )

    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    updated_at: Optional[datetime] = Field(default=None)

    customer: Optional["Customers"] = Relationship()
    # NB: no `back_populates` on the reverse relationship below. The dispatch
    # service never traverses it — but with back_populates configured,
    # SQLAlchemy fires implicit synchronous loads on the parent collections
    # during flush() to keep the in-session graph in sync, which throws
    # MissingGreenlet under AsyncSession. One-way foreign keys are fine here; we
    # walk them via explicit queries (`session.get(...)`) when we need them.
    #
    # There is deliberately no `dispatches` collection. It was never traversed,
    # and its mere existence broke route deletion: on `session.delete(route)`
    # SQLAlchemy loaded the collection and tried to de-associate each row by
    # setting `notification_dispatch_log.route_id = NULL`, which that column
    # forbids. The log intentionally outlives the route that wrote it (#1057),
    # so there is no parent/child lifecycle to model.
    shuffle_integration: Optional["CustomerShuffleIntegration"] = Relationship(sa_relationship_kwargs={"overlaps": "routes"})


class NotificationTemplate(SQLModel, table=True):
    """A named, reusable message template.

    #1037 made `customer_notification_route.format_template` real Jinja, but it
    stays per-route: every route re-pastes its own copy, with no reuse and no way
    to offer per-language variants. This is the shared version.

    Precedence at render time is inline -> named -> channel default. The inline
    field survives as a per-route one-off override, so a template attached here
    can still be overridden for a single route without editing the shared copy.
    """

    __tablename__ = "notification_template"

    id: Optional[int] = Field(primary_key=True)
    name: str = Field(max_length=128, nullable=False)
    description: Optional[str] = Field(default=None, max_length=512)

    # NULL = usable with any trigger. Set = only offered for that one, so a
    # template written around {{assignee}} isn't attachable to alert_created
    # where that variable is empty.
    #
    # Also what lets #999 (temporary-password emails) reuse this table later as
    # a second event source rather than building a parallel one.
    trigger: Optional[str] = Field(default=None, max_length=64, index=True)

    # html | text | markdown | json. Drives autoescaping and which channels can
    # accept the template — a Teams card can't render an HTML body.
    format: str = Field(default="text", max_length=16, nullable=False)

    # First-class rather than smuggled into the body: email needs a subject and
    # Teams needs a card title, and neither is derivable from message text.
    subject_template: Optional[str] = Field(sa_column=Column(Text), default=None)
    body_template: str = Field(sa_column=Column(Text, nullable=False))

    # NULL = shared with every customer, set = that tenant only. Same convention
    # as custom_dashboard_templates.
    customer_code: Optional[str] = Field(
        default=None,
        foreign_key="customers.customer_code",
        max_length=64,
        index=True,
    )

    # Seeded built-ins. Kept as data rather than code so an operator can copy one
    # as a starting point instead of writing a template from a blank box.
    is_default: bool = Field(default=False, nullable=False)

    created_by: Optional[str] = Field(default=None, max_length=128)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    updated_at: Optional[datetime] = Field(default=None)


class NotificationDispatchLog(SQLModel, table=True):
    __tablename__ = "notification_dispatch_log"
    __table_args__ = (
        # Idempotency key: re-dispatching the same event must not re-fire the
        # same notification. The dispatch service checks this before calling a
        # provider and short-circuits if a `sent` row already exists.
        #
        # Was (customer_code, alert_id, route_id, trigger). `route_id` already
        # determines the customer, and each trigger now owns its own dedupe
        # semantics via `dedupe_key` — notably manual sends (#1010) need a
        # per-invocation unique key so repeat sends stay repeatable, which a
        # fixed tuple cannot express.
        UniqueConstraint(
            "route_id",
            "dedupe_key",
            name="uq_notif_dispatch_idem",
        ),
    )

    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(max_length=64, index=True, nullable=False)

    # Nullable since the log stopped being alert-only: a case-task assignment
    # has no alert. Retained alongside entity_id (rather than replaced by it)
    # because existing queries and the UI filter on it, and because "which
    # alert" stays the common question even for non-alert entities later.
    alert_id: Optional[int] = Field(default=None, nullable=True, index=True)

    # What this dispatch was about. 'alert' | 'case' | 'case_task' — plain
    # strings so a new entity type is a data-only change.
    entity_type: str = Field(default="alert", max_length=32, nullable=False, index=True)
    entity_id: int = Field(nullable=False, index=True)

    # Per-trigger idempotency token, carried on NotificationEvent so each
    # trigger owns its own semantics. Backfilled as 'alert:{alert_id}:{trigger}'
    # for pre-existing rows, which reproduces the old tuple's meaning exactly.
    dedupe_key: str = Field(max_length=255, nullable=False, index=True)

    # Deliberately NOT a foreign key, following the same convention as
    # `incident_management_*.customer_code`, `monitoring_alerts` and
    # `customer_integrations`: a plain indexed column whose orphans are
    # tolerated by design.
    #
    # The log is an append-only record of what was sent to whom, not a live
    # relational entity — deleting a route must not erase the history of what
    # that route already delivered, and "Dispatch log entries will be retained"
    # is what the delete dialog promises. With a real FK that promise was
    # impossible: the constraint was ON DELETE NO ACTION, so MySQL refused the
    # delete outright, and the ORM's default nullify-on-delete hit this column's
    # NOT NULL first. See #1057.
    #
    # NOT NULL is kept so attribution survives: an orphaned row still records
    # which route sent it, which is exactly what an egress audit trail needs.
    route_id: int = Field(nullable=False, index=True)
    trigger: str = Field(max_length=64, nullable=False)

    dispatched_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    # 'sent' | 'failed' | 'skipped' (skipped = filter mismatch reached
    # the log path, e.g. a route whose enabled=false flipped during a
    # batch). Phase 4 retry semantics will add 'retrying'.
    status: str = Field(max_length=16, nullable=False, index=True)
    error_message: Optional[str] = Field(sa_column=Column(Text), default=None)
    # Wall-clock latency of the underlying provider call (Slack POST or
    # SMTP send), excluding our own DB work. Useful for spotting flaky
    # webhooks before they become a customer complaint.
    latency_ms: Optional[int] = Field(default=None)
    # First 500 chars of the formatted body. Stored for debugging — when
    # a customer says "the message looked wrong" we want to see what we
    # actually sent without storing the entire body history.
    payload_preview: Optional[str] = Field(sa_column=Column(Text), default=None)
    # Who caused this dispatch, when a person did. NULL for automatic ones —
    # nobody triggered them. "Who sent which customer's data where" is a
    # compliance question, and manual send (#1010) made it answerable.
    triggered_by: Optional[str] = Field(default=None, max_length=128)

    # 'automatic' | 'manual' | 'test'. Lets the dispatch-log viewer answer
    # "show me every time someone hand-sent data to a customer" without
    # inferring it from the trigger.
    trigger_source: str = Field(default="automatic", max_length=16, nullable=False, index=True)

    # Vendor-side identifier for this delivery, whatever the channel calls it —
    # Shuffle's execution id, and later Resend's message id. Lets an admin pivot
    # from "the notification didn't arrive" to the run in the provider's own UI
    # and see whether the provider accepted it but the downstream app rejected
    # it. Null for channels that return no reference.
    #
    # Was `shuffle_execution_id`; renamed once a second channel needed the slot.
    provider_reference: Optional[str] = Field(default=None, max_length=128)

    # No `route` relationship either. `route_id` is no longer a foreign key, so
    # SQLAlchemy has no join condition to infer — and a log row deliberately
    # survives its route, which makes "the route this belongs to" a question
    # that can have no answer. Callers that need the route look it up by id.


#: The unique index that keeps one dedupe key from being queued twice.
NOTIFICATION_OUTBOX_QUEUED_UNIQUE = "uq_notification_outbox_queued_key"


class NotificationOutbox(SQLModel, table=True):
    """A notification still to be dispatched, or already handled (`notifications/services/outbox.py`).

    `emit()` used to hand the event straight to an in-memory asyncio task, so a restart or a
    crash between the caller's commit and the dispatch lost it. Each event is now a row here
    first; the drain (an immediate kick, plus the `drain_notification_outbox` job every minute)
    claims it, dispatches it through `dispatch_event` and marks it `done`, or retries it with
    backoff and in the end marks it `dead`.

    `queued_key` is the dedupe key while the row waits for its first attempt, and NULL from its
    first claim on. Its unique index (MySQL allows any number of NULLs) stops one key being
    queued twice: an event for a key already queued replaces the queued event instead of adding
    a row. Once a delivery has started, the same key can be queued again, which keeps the
    dispatch log's meaning (a re-emission is delivered again, as A → B → A reassignment expects).

    `route_outcomes` is a JSON object of the routes this row has settled (`{"12": "sent"}`). A
    retry passes them to `dispatch_event` as `skip_route_ids`, so a partial fan-out retries only
    the routes that failed transiently. The dispatch log can't do that by itself: it is written
    after the provider call, so a `sent` row there never stops a second delivery.

    No foreign keys: like the dispatch log, a queued notification may outlive the route or the
    customer it was about, and the drain then simply finds nothing to deliver to.
    """

    __tablename__ = "notification_outbox"
    __table_args__ = (
        UniqueConstraint("queued_key", name=NOTIFICATION_OUTBOX_QUEUED_UNIQUE),
        # The drain's query: due rows of one status, oldest first.
        Index("ix_notification_outbox_status_next_attempt", "status", "next_attempt_at"),
        # Retention (`done` / `dead` rows past their window) and the lease sweep.
        Index("ix_notification_outbox_status_updated", "status", "updated_at"),
        # The counts beside a customer's dispatch log.
        Index("ix_notification_outbox_customer_status", "customer_code", "status"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    # `NotificationEvent.model_dump_json()`, read back with `model_validate_json`. MEDIUMTEXT on
    # MySQL: an investigation's summary is the AI report's, which TEXT's 64 KB may not hold.
    event_json: str = Field(sa_column=Column(Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False))
    dedupe_key: str = Field(max_length=255, nullable=False, index=True)
    queued_key: Optional[str] = Field(default=None, max_length=255, nullable=True)
    # Random per row (uuid4 hex), so unique across installs: Resend's Idempotency-Key is built
    # from it, and two CoPilots sending through one Resend team must never share a key.
    delivery_uuid: str = Field(default_factory=lambda: uuid4().hex, max_length=32, nullable=False)
    # Copied off the event for inspection and the per-customer counts. NULL or "" for an
    # internal event, which belongs to no customer.
    customer_code: Optional[str] = Field(default=None, max_length=64, nullable=True)
    trigger: str = Field(max_length=64, nullable=False)
    # 'pending' | 'processing' | 'done' | 'dead'
    status: str = Field(default="pending", max_length=16, nullable=False)
    # Claims so far; incremented by the claim itself, so a crash mid-dispatch counts.
    attempts: int = Field(default=0, nullable=False)
    next_attempt_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    # A short, scrubbed summary of the last failure (URLs and credentials masked).
    last_error: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    route_outcomes: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    created_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    # The current (or last) claim: when, and by which process (`host:pid`).
    claimed_at: Optional[datetime] = Field(default=None, nullable=True)
    claimed_by: Optional[str] = Field(default=None, max_length=128, nullable=True)


class CustomerShuffleIntegration(SQLModel, table=True):
    __tablename__ = "customer_shuffle_integration"

    id: Optional[int] = Field(primary_key=True)
    customer_code: str = Field(
        foreign_key="customers.customer_code",
        max_length=64,
        index=True,
        nullable=False,
    )

    # The customer's Shuffle Org-Id. SOCfortress's deployment-wide
    # `SHUFFLE_API_KEY` (admin-scoped, lives in the connectors table)
    # has access to every org; the per-customer differentiator is this
    # Org-Id, sent as the `Org-Id` header on each dispatch so Shuffle
    # routes the call to the correct org's authenticated apps. Stored
    # opaquely as a string — Shuffle uses a UUID format today but we
    # don't depend on that.
    shuffle_org_id: str = Field(max_length=64, nullable=False)

    # Human label, e.g. "Acme Production Shuffle". Surfaced in the
    # CoPilot UI's integration picker; not sent to Shuffle.
    display_name: str = Field(max_length=128, nullable=False)

    enabled: bool = Field(default=True, nullable=False)
    # Updated by the dispatch service whenever a route referencing this
    # integration successfully fires — useful for spotting integrations
    # that are configured but never used.
    last_used_at: Optional[datetime] = Field(default=None)

    created_by: Optional[str] = Field(default=None, max_length=128)
    created_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    updated_at: Optional[datetime] = Field(default=None)

    customer: Optional["Customers"] = Relationship()
    # See note on CustomerNotificationRoute.dispatches — back_populates
    # removed for AsyncSession compatibility.
    routes: list["CustomerNotificationRoute"] = Relationship(sa_relationship_kwargs={"overlaps": "shuffle_integration"})


class SysmonConfigCustomerSettings(SQLModel, table=True):
    """Per-customer settings of the Sysmon Config page (app/active_response/services/sysmon_install_dir.py).

    ``install_dir_name`` is the customer's own install folder: the folder its Windows installer puts its
    tools in (C:\\Program Files\\<InstallDirName>\\), when that is not this CoPilot's folder
    (SYSMON_INSTALL_DIR_NAME) or the customer code. "Add new Configuration" fills the default config's
    __INSTALLDIRNAME__ placeholders with the customer's folder, and the noise statistics send its paths as
    __INSTALLDIRNAME__. NULL: no folder of its own. Nothing should write this table but
    ``sysmon_install_dir.py``.
    """

    __tablename__ = "sysmon_config_customer_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    # [A-Za-z0-9._-]{1,64}, not only dots: the installer's own rule for InstallDirName
    install_dir_name: Optional[str] = Field(default=None, max_length=64)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class SysmonStatsCustomerSettings(SQLModel, table=True):
    """Per-customer setting of the weekly Sysmon noise statistics sent to SOCFortress
    (app/active_response/services/sysmon_stats/).

    Sharing is **on by default**: a customer with no row here shares. An admin's opt-out writes
    ``sharing_enabled = False`` (and CoPilot asks SOCFortress to delete what it already sent); the row
    also holds an optional redaction hint, the customer's own domains. (The customer's install folder, a
    hint here before #1444, is in sysmon_config_customer_settings.) Nothing should write this table but
    ``sysmon_stats/sharing.py``.
    """

    __tablename__ = "sysmon_stats_customer_settings"

    id: Optional[int] = Field(primary_key=True)
    # CASCADE: deleting a customer deletes only its row, and a plain FK would block it.
    customer_code: str = Field(
        sa_column=Column(
            String(50),
            ForeignKey("customers.customer_code", ondelete="CASCADE"),
            nullable=False,
            index=True,
            unique=True,
        ),
    )
    sharing_enabled: bool = Field(default=True, nullable=False)
    # The customer's own DNS domains (lowercase, at most 20): names under them are never sent.
    own_domains: Optional[List[str]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    # The last withdraw SOCFortress confirmed: reports are sent again no sooner than 180 s after it.
    withdrawn_at: Optional[datetime] = Field(default=None)
    updated_at: datetime = Field(default_factory=now_utc)
    updated_by: Optional[int] = Field(default=None)  # User ID who last updated


class SysmonStatsIdentity(SQLModel, table=True):
    """The one row (id 1) holding this CoPilot's report secret: 32 random bytes as hex, generated once. The
    customer pseudonyms in the Sysmon noise reports are HMACs under it, so SOCFortress, which sees the license
    key, cannot recompute them from customer codes. Never logged, returned or audited."""

    __tablename__ = "sysmon_stats_identity"

    id: int = Field(primary_key=True)
    report_secret: str = Field(sa_column=Column(String(64), nullable=False))
    created_at: datetime = Field(default_factory=now_utc)
