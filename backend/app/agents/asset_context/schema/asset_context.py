"""Request and response shapes for an agent's asset context (#1410): its criticality, role, hosted
services, owner, business unit, tags and notes, under ``/api/agents``.

Requests are ``extra="forbid"``, so a misspelt field is a 422 rather than silently ignored, and every
text is checked by ``utils/text.py`` (fixed refusal texts that never repeat the value). Responses carry
times as ISO 8601 UTC strings.
"""

from typing import Any
from typing import List
from typing import Literal
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator

from app.agents.asset_context.utils import text
from app.agents.asset_context.utils.criticality import CRITICALITY_LEVELS
from app.agents.asset_context.utils.criticality import normalize_criticality

CriticalityLevel = Literal["Low", "Medium", "High", "Critical"]

BAD_LEVEL = "must be " + ", ".join(CRITICALITY_LEVELS) + ", or null for Not set"


class CriticalityBody(BaseModel):
    """``{"criticality": "High"}``, or ``null`` for Not set. The key is required, so an empty body
    never clears a level by accident."""

    model_config = ConfigDict(extra="forbid")

    criticality: Optional[CriticalityLevel] = Field(..., description="Low, Medium, High or Critical; null for Not set")

    @field_validator("criticality", mode="before")
    @classmethod
    def _level(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        level = normalize_criticality(value)
        if level is None:
            raise ValueError(BAD_LEVEL)
        return level


class AssetContextBody(BaseModel):
    """Replaces the agent's role, services, owner, business unit and notes (a field left out is
    cleared). ``expected_version`` is the version the caller read: 0 when there was none yet."""

    model_config = ConfigDict(extra="forbid")

    role: Optional[str] = Field(None, description=f"What the asset is, e.g. Domain controller (at most {text.ROLE_MAX} characters)")
    services: List[str] = Field(default_factory=list, description=f"Hosted services and applications (at most {text.SERVICES_MAX})")
    owner: Optional[str] = Field(None, description=f"Who owns the asset (at most {text.NAME_MAX} characters)")
    business_unit: Optional[str] = Field(None, description=f"The business unit it serves (at most {text.NAME_MAX} characters)")
    notes: Optional[str] = Field(None, description=f"Analyst notes (at most {text.NOTES_MAX} characters)")
    expected_version: int = Field(..., ge=0, description="The version you read; 0 when the agent had no context yet")

    @field_validator("role", mode="before")
    @classmethod
    def _role(cls, value: Any) -> Optional[str]:
        return text.one_line(value, text.ROLE_MAX)

    @field_validator("owner", "business_unit", mode="before")
    @classmethod
    def _name(cls, value: Any) -> Optional[str]:
        return text.one_line(value, text.NAME_MAX)

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, value: Any) -> Optional[str]:
        return text.notes_text(value)

    @field_validator("services", mode="before")
    @classmethod
    def _services(cls, value: Any) -> List[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("must be a list of names")
        return text.service_list(value)


class AssetTagBody(BaseModel):
    """A tag: a plain label (``{"key": "PCI"}``) or a key and a value (``{"key": "env", "value": "prod"}``)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., description=f"The label, or the key of a key=value tag (at most {text.TAG_KEY_MAX} characters, no '=')")
    value: Optional[str] = Field(None, description=f"The value of a key=value tag (at most {text.TAG_VALUE_MAX} characters)")

    @field_validator("key", mode="before")
    @classmethod
    def _key(cls, value: Any) -> str:
        return text.tag_key(value)

    @field_validator("value", mode="before")
    @classmethod
    def _value(cls, value: Any) -> str:
        return text.tag_value(value)


class AssetTag(BaseModel):
    """A tag as the list and the alert show it."""

    key: str
    value: str = Field("", description="'' for a plain label")


class AssetTagOut(AssetTag):
    id: int
    created_at: Optional[str] = None
    created_by: Optional[str] = None


class AutomaticTag(AssetTag):
    """A tag CoPilot added for software it found on the agent (#1434), or for open ports external scans reach
    it at (#1468). Nobody edits these."""

    evidence: str = Field(..., description="What it's based on, as a sentence. Names in it come from the endpoint: text, never markup")
    found_at: Optional[str] = None
    missing_days: int = Field(0, description="Days the agent has reported without the software; the tag goes after 7")


#: How far Wazuh's inventory let CoPilot check an agent for automatic tags. ``no_services``: judged by its
#: ports only (a Wazuh agent or manager older than 4.14). ``none``: no inventory. ``ambiguous``: two agents
#: share its id and host name. ``unchecked``: not checked yet, or not for some hours.
InventoryState = Literal["full", "no_services", "none", "ambiguous", "unchecked"]


class KnowledgeRole(BaseModel):
    """A Customer Knowledge ``asset_role`` fact recorded for the host (read-only here)."""

    id: int
    role: str = Field(..., description="Customer Knowledge's role value, e.g. domain_controller")
    crown_jewel: bool = False
    owner: Optional[str] = None
    note: Optional[str] = None


class AssetContextOut(BaseModel):
    agent_id: str
    hostname: str
    customer_code: Optional[str] = None
    criticality: Optional[CriticalityLevel] = None
    critical_asset: bool = False
    criticality_rule: Optional[str] = Field(None, description="The rule that gave it its criticality; null when it was set by hand")
    role: Optional[str] = None
    services: List[str] = Field(default_factory=list)
    owner: Optional[str] = None
    business_unit: Optional[str] = None
    notes: Optional[str] = None
    tags: List[AssetTagOut] = Field(default_factory=list)
    version: int = Field(0, description="0 when nothing has been recorded yet")
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None
    knowledge_roles: List[KnowledgeRole] = Field(default_factory=list, description="Customer Knowledge's roles for this host")
    automatic_tags: List[AutomaticTag] = Field(default_factory=list)
    inventory: Optional[InventoryState] = Field(None, description="Null for an agent without a customer, which gets no automatic tags")
    inventory_checked_at: Optional[str] = None


class AssetContextResponse(BaseModel):
    success: bool
    message: str
    asset_context: AssetContextOut


class CriticalityResponse(BaseModel):
    """The level the agent has now. Put back to Not set, it can be a rule's."""

    success: bool
    message: str
    agent_id: str
    criticality: Optional[CriticalityLevel] = None
    critical_asset: bool = False
    criticality_rule: Optional[str] = Field(None, description="The rule that gave it; always null for a portal user")


class AssetContextSummary(BaseModel):
    """An agent's context as the agent list shows it: no notes. ``inventory`` says why an agent couldn't be
    fully checked for automatic tags; null when it was."""

    agent_id: str
    hostname: str
    customer_code: Optional[str] = None
    criticality: Optional[CriticalityLevel] = None
    role: Optional[str] = None
    services: List[str] = Field(default_factory=list)
    owner: Optional[str] = None
    business_unit: Optional[str] = None
    tags: List[AssetTag] = Field(default_factory=list)
    automatic_tags: List[AutomaticTag] = Field(default_factory=list)
    inventory: Optional[InventoryState] = None


class AssetContextSummariesResponse(BaseModel):
    success: bool
    message: str
    summaries: List[AssetContextSummary] = Field(default_factory=list)


class TagOption(BaseModel):
    key: str
    values: List[str] = Field(default_factory=list, description="The values in use with this key; a plain label has none")


class AssetContextOptionsResponse(BaseModel):
    """What is in use across the agents the caller can see, for pickers and filters."""

    success: bool
    message: str
    roles: List[str] = Field(default_factory=list)
    services: List[str] = Field(default_factory=list)
    owners: List[str] = Field(default_factory=list)
    business_units: List[str] = Field(default_factory=list)
    tags: List[TagOption] = Field(default_factory=list, description="The tags people added")
    automatic_tags: List[TagOption] = Field(default_factory=list)


AssetMatch = Literal["agent_id", "hostname", "velociraptor_id", "none", "ambiguous"]


class AlertAssetContext(BaseModel):
    """One of an alert's assets with its agent's context. ``match`` says how the agent was found, among
    the alert's own customer's agents only; ``none`` and ``ambiguous`` carry no agent. ``agent_id``,
    ``customer_code`` and ``hostname`` together name the agent for the routes that act on it (an agent
    id is unique per Wazuh manager only).

    ``match_pending``: not matched yet (stored), so the agent shown comes from a lookup now and the
    alert's priority doesn't count it until the matching job stores it. ``decides_priority``: this
    asset's agent is at the criticality the alert's priority went by, the highest among its assets
    (#1412); when it lowered the priority, every asset is."""

    asset_id: int
    asset_name: str
    match: AssetMatch
    match_pending: bool = False
    decides_priority: bool = False
    agent_id: Optional[str] = None
    customer_code: Optional[str] = None
    hostname: Optional[str] = None
    criticality: Optional[CriticalityLevel] = None
    role: Optional[str] = None
    services: List[str] = Field(default_factory=list)
    owner: Optional[str] = None
    business_unit: Optional[str] = None
    notes: Optional[str] = None
    tags: List[AssetTag] = Field(default_factory=list)
    automatic_tags: List[AutomaticTag] = Field(default_factory=list)
    knowledge_roles: List[KnowledgeRole] = Field(default_factory=list)


class AlertAssetContextResponse(BaseModel):
    success: bool
    message: str
    assets: List[AlertAssetContext] = Field(default_factory=list)
