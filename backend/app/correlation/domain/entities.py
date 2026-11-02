"""What the engine knows about an alert: the facts it is handed, and the entities read out of them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any
from typing import Mapping
from typing import Optional
from typing import Union


class EntityType(str, Enum):
    HOST = "host"
    IP = "ip"
    MAC = "mac"
    USER = "user"
    #: A Windows process GUID: unique per process instance on one host (Sysmon).
    PROCESS = "process"
    #: A Windows logon session id: unique per session on one host until reboot.
    LOGON = "logon"
    HASH = "hash"
    DOMAIN = "domain"
    #: A security agent's own id for the machine, namespaced by product
    #: (``wazuh:017``, ``sophos:<endpoint id>``, ``trellix:<AgentGUID>``).
    EDR_ID = "edr_id"
    #: An executable path, normalized: the actor signature the noise model keys on.
    IMAGE = "image"


class Role(str, Enum):
    #: What the event is about: where it happened, who did it, the process that acted.
    SUBJECT = "subject"
    #: The parent of the subject process.
    PARENT = "parent"
    #: What was acted on: the account logged on, the process accessed, the file read.
    TARGET = "target"
    SOURCE = "source"
    DESTINATION = "destination"


@dataclass(frozen=True)
class Entity:
    type: EntityType
    value: str  # normalized (see ``normalize``)
    role: Role
    field: str  # where it was read, for the explanation


@dataclass(frozen=True)
class AlertFacts:
    """One CoPilot alert as the engine receives it.

    ``event`` is the alert's original document: the full one when the services could fetch
    it from the indexer, otherwise ``AlertContext.context``, which keeps only the fields the
    source's ingest dictionary lists. Both are flat dictionaries in Graylog's naming.
    ``seen_at`` is the event's own time (naive UTC), not ``alert_creation_time``, which
    ingest moves while an alert stays open.
    """

    alert_id: Union[int, str]
    customer_code: str
    title: str
    seen_at: datetime
    event: Mapping[str, Any]
    source: Optional[str] = None
    index_name: Optional[str] = None
    asset_name: Optional[str] = None
    severity: Optional[str] = None
    #: The CoPilot Search that fired (the ``RULE_ID`` its Graylog event definition stamps),
    #: when the alert came from one. It identifies the detection better than the title,
    #: which can be customized at provisioning.
    search_id: Optional[str] = None
    #: The CoPilot alert this occurrence became. Several occurrences share one when ingest
    #: merged them into an open alert with the same title.
    copilot_alert_id: Optional[int] = None
