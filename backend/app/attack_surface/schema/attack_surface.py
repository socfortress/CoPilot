"""External attack surface setup: request bodies and responses (#1468).

A request is checked here completely, so the services store its values as they come. A refused field is
a 422 that names it, with a fixed text that never repeats the value. Responses are models of their own:
they show what a stored row holds, and never refuse it.
"""

from datetime import datetime
from datetime import timezone
from typing import Annotated
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Literal
from typing import Optional

from pydantic import AwareDatetime
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StrictBool
from pydantic import StrictInt
from pydantic import ValidationInfo
from pydantic import field_validator

from app.agents.asset_context.utils.text import one_line
from app.attack_surface.utils.addresses import checked_exclusion
from app.attack_surface.utils.addresses import checked_seed_range
from app.attack_surface.utils.jobs import MAX_EXTRA_PORTS
from app.attack_surface.utils.jobs import MAX_RATE
from app.attack_surface.utils.names import checked_exclusion_name
from app.attack_surface.utils.names import checked_seed_domain
from app.customer_knowledge.services.business import checked_time_zone
from app.time_utils import now_utc

#: Each kind's value as it is stored. Raises a ``ValueError`` with a fixed text.
SEED_CHECKS: Dict[str, Callable[[object], str]] = {
    "domain": checked_seed_domain,
    "host": checked_seed_domain,
    "range": checked_seed_range,
}
EXCLUSION_CHECKS: Dict[str, Callable[[object], str]] = {"range": checked_exclusion, "name": checked_exclusion_name}

#: A seed's note and an exclusion's reason.
TEXT_MAX = 500
#: No value that could be stored is longer.
VALUE_MAX = 300
#: The longest weekly window: a weekend.
WEEKLY_HOURS_MAX = 72
MAX_IMPORT = 500

NOT_ON_THE_HOUR = "a window starts on the hour, such as 22:00"
NO_REASON = "say why this is never scanned"
BAD_TIME = "enter a real date and time"
EXPIRY_PAST = "the expiry is in the past"

SeedKind = Literal["domain", "host", "range"]
ExclusionKind = Literal["range", "name"]
ImportSource = Literal["knowledge", "waf"]
Block = Literal["customer_off", "not_acknowledged", "deployment_off"]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Answer(BaseModel):
    success: bool = True
    message: str


# --- settings ---------------------------------------------------------------------------------------


class Window(Body):
    start: str

    @field_validator("start")
    @classmethod
    def _on_the_hour(cls, value: str) -> str:
        if value not in {f"{hour:02}:00" for hour in range(24)}:
            raise ValueError(NOT_ON_THE_HOUR)
        return value


class DailyWindow(Window):
    hours: StrictInt = Field(ge=1, le=24)


class WeeklyWindow(Window):
    #: 0 is Monday.
    weekday: StrictInt = Field(ge=0, le=6)
    hours: StrictInt = Field(ge=1, le=WEEKLY_HOURS_MAX)


class Windows(Body):
    """When scans may start, in the customer's own time zone."""

    timezone: str
    daily: DailyWindow
    weekly: WeeklyWindow

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        return checked_time_zone(value)


class SettingsUpdate(Body):
    """All of a customer's settings. A field left out is refused, never reset."""

    #: The version the caller read: 0 when the customer has no settings yet.
    expected_version: StrictInt = Field(ge=0)
    enabled: StrictBool
    #: The version of the approval text the admin was shown and confirmed. Needed to switch scanning on.
    acknowledge_text_version: Optional[StrictInt] = None
    daily_enabled: StrictBool
    weekly_enabled: StrictBool
    udp_enabled: StrictBool
    ssl_enum_ciphers: StrictBool
    extra_ports: List[Annotated[StrictInt, Field(ge=1, le=65535)]] = Field(max_length=MAX_EXTRA_PORTS)
    #: Packets a second. Null is the runner's share of its budget.
    max_rate: Optional[Annotated[StrictInt, Field(ge=MAX_RATE[0], le=MAX_RATE[1])]]
    windows: Windows

    @field_validator("extra_ports")
    @classmethod
    def _each_once(cls, value: List[int]) -> List[int]:
        return sorted(set(value))


class Acknowledgement(BaseModel):
    text_version: int
    username: Optional[str]
    at: Optional[datetime]


class SettingsOut(BaseModel):
    customer_code: str
    enabled: bool
    acknowledgement: Optional[Acknowledgement]
    daily_enabled: bool
    weekly_enabled: bool
    udp_enabled: bool
    ssl_enum_ciphers: bool
    extra_ports: List[int]
    max_rate: Optional[int]
    windows: Dict[str, Any]
    version: int
    updated_at: Optional[datetime]
    updated_by_username: Optional[str]


class ApprovalText(BaseModel):
    version: int
    text: str


class SettingsResponse(Answer):
    settings: SettingsOut
    approval: ApprovalText
    #: Nobody has confirmed this version of the approval text for this customer.
    needs_acknowledgement: bool
    #: Why this customer isn't scanned now. Empty when it may be.
    blocked_by: List[Block]
    #: Whether this CoPilot has a runner to scan with.
    runner_configured: bool


class GlobalUpdate(Body):
    scanning_enabled: StrictBool


class GlobalResponse(Answer):
    scanning_enabled: bool
    updated_at: Optional[datetime]
    updated_by_username: Optional[str]


# --- seeds ------------------------------------------------------------------------------------------


class SeedCreate(Body):
    kind: SeedKind
    value: str = Field(max_length=VALUE_MAX)
    note: Optional[str] = None

    @field_validator("value")
    @classmethod
    def _canonical(cls, value: str, info: ValidationInfo) -> str:
        check = SEED_CHECKS.get(info.data.get("kind"))  # an unknown kind has its own refusal
        return check(value) if check else value

    @field_validator("note")
    @classmethod
    def _one_line(cls, value: Optional[str]) -> Optional[str]:
        return one_line(value, TEXT_MAX)


class Registration(BaseModel):
    """Who a range is registered to, as its internet registry says."""

    registry: str
    handle: Optional[str] = None
    name: Optional[str] = None
    organisation: Optional[str] = None
    country: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None


class SeedHints(BaseModel):
    """Signs that a seed isn't the customer's, or is. They inform the admin and block nothing."""

    #: When the outside services last answered. Null: not asked yet, or they never answered.
    checked_at: Optional[datetime] = None
    #: A range's. Null as well when no registry knows it.
    registration: Optional[Registration] = None
    #: A domain's: its Entra tenant, and how that compares with the tenants Customer Knowledge records.
    entra_tenant_id: Optional[str] = None
    entra: Optional[Literal["match", "differs", "not_recorded", "no_tenant"]] = None
    #: Another customer declares some of the same addresses or names. Null for a caller who can't see
    #: every customer.
    claimed_elsewhere: Optional[bool] = None


class SeedOut(BaseModel):
    id: int
    kind: str
    value: str
    family: Optional[int]
    source: str
    source_ref: Optional[str]
    #: The fact it came from is gone or names something else now, or its WAF is gone.
    source_gone: bool
    note: Optional[str]
    hints: SeedHints
    created_at: datetime
    created_by_username: Optional[str]


class SeedResponse(Answer):
    seed: SeedOut


class SeedListResponse(Answer):
    seeds: List[SeedOut]
    limit: int
    #: False when this CoPilot asks no outside service about seeds.
    lookups_enabled: bool


class Suggestion(BaseModel):
    """Something Customer Knowledge or a WAF already says is the customer's."""

    source: ImportSource
    source_ref: str
    #: The WAF's name. Null for Customer Knowledge.
    source_name: Optional[str]
    #: What the source calls it: a fact's note, a site's name.
    label: Optional[str]
    kind: SeedKind
    value: str
    added: bool
    #: Why it can't be a seed.
    problem: Optional[str]


class UnreadWaf(BaseModel):
    waf_id: int
    name: str
    reason: str


class SuggestionListResponse(Answer):
    suggestions: List[Suggestion]
    #: WAFs whose sites couldn't be read, and so aren't listed.
    unread_wafs: List[UnreadWaf]


class ImportItem(Body):
    source: ImportSource
    source_ref: str = Field(min_length=1, max_length=64)
    #: The value the caller was shown. A source that names another one by now adds nothing.
    value: str = Field(min_length=1, max_length=VALUE_MAX)


class SeedImport(Body):
    items: List[ImportItem] = Field(min_length=1, max_length=MAX_IMPORT)


class ImportResult(BaseModel):
    source: ImportSource
    source_ref: str
    value: str
    outcome: Literal["added", "already", "refused"]
    problem: Optional[str] = None


class SeedImportResponse(Answer):
    results: List[ImportResult]


# --- exclusions -------------------------------------------------------------------------------------


class ExclusionCreate(Body):
    kind: ExclusionKind
    target: str = Field(max_length=VALUE_MAX)
    reason: str
    expires_at: Optional[AwareDatetime] = None

    @field_validator("target")
    @classmethod
    def _canonical(cls, value: str, info: ValidationInfo) -> str:
        check = EXCLUSION_CHECKS.get(info.data.get("kind"))
        return check(value) if check else value

    @field_validator("reason")
    @classmethod
    def _said(cls, value: str) -> str:
        reason = one_line(value, TEXT_MAX)
        if reason is None:
            raise ValueError(NO_REASON)
        return reason

    @field_validator("expires_at")
    @classmethod
    def _ahead(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is None:
            return None
        try:
            moment = value.astimezone(timezone.utc).replace(microsecond=0)
        except OverflowError:  # a date at the edge of the calendar
            raise ValueError(BAD_TIME) from None
        if moment <= now_utc():
            raise ValueError(EXPIRY_PAST)
        return moment


class ExclusionOut(BaseModel):
    id: int
    kind: str
    target: str
    reason: str
    expires_at: Optional[datetime]
    #: Past its expiry: it no longer applies.
    expired: bool
    created_at: datetime
    created_by_username: Optional[str]


class ExclusionResponse(Answer):
    exclusion: ExclusionOut


class ExclusionListResponse(Answer):
    exclusions: List[ExclusionOut]
    limit: int
