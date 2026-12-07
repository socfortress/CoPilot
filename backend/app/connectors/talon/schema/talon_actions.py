"""Shapes of the Talon v2 action routes (plan M5-11a; talon-analyst SPEC §8 "v2 API" Actions).

``TalonActionBody`` is what talon-analyst's ``GET /v2/actions/{id}`` (and its outcome answer)
returns; it is the only source of the mirror. ``reason``, ``args`` (a comment included) and
``target`` are kept as talon-analyst sent them: plain data, never markup.

``ActionOut`` is what CoPilot's own routes answer: the mirror row, plus ``can_decide`` and
``is_requester`` for the caller.

A record is bound to exactly one of a chat thread (``thread_id``) or an automatic investigation's job
(``job_id``: a card, talon-analyst plan AP-5); a card also carries its alert, its automation level and
its investigation model at the top (all null for a chat proposal).
"""
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Literal
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StrictBool
from pydantic import StrictInt
from pydantic import StrictStr
from pydantic import model_validator

from app.connectors.talon.schema.talon_automation import JudgmentReason

TalonStatus = Literal["pending", "approved", "denied", "expired", "executed", "failed", "withdrawn"]


class TalonActionBody(BaseModel):
    """talon-analyst's ``talon.actions.action_body``. Unknown fields are ignored; a missing or
    mistyped one makes the whole answer unusable (the caller treats it as no answer)."""

    model_config = ConfigDict(extra="ignore")

    id: StrictStr
    #: Exactly one of these two: a chat proposal's thread, or a card's job (talon-analyst AP-5).
    thread_id: Optional[StrictStr] = Field(default=None, min_length=1, max_length=36)
    job_id: Optional[StrictStr] = Field(default=None, min_length=1, max_length=64)
    #: A card's alert, automation level and investigation model (talon-analyst's ``provenance``);
    #: null for a chat proposal. CoPilot checks each against its own records before believing it.
    alert_id: Optional[StrictInt] = None
    level: Optional[StrictInt] = None
    model: Optional[StrictStr] = Field(default=None, max_length=80)
    tool_call_id: StrictStr = Field(..., min_length=1, max_length=255)
    customer_code: StrictStr = Field(..., min_length=1, max_length=64)
    user_id: StrictStr = Field(..., min_length=1, max_length=64)
    action: StrictStr = Field(..., max_length=64)
    side_effect: Optional[StrictStr] = None
    executes_through: Optional[StrictStr] = Field(default=None, max_length=128)
    target: Dict[str, Any]
    args: Dict[str, Any]
    reason: StrictStr = ""
    links: StrictBool = False
    provenance: Dict[str, Any] = Field(default_factory=dict)
    status: TalonStatus
    decided_by: Optional[StrictStr] = Field(default=None, max_length=64)
    decided_at: Optional[datetime] = None
    result: Optional[Dict[str, Any]] = None
    reported_at: Optional[datetime] = None
    copilot_ref: Optional[StrictStr] = Field(default=None, max_length=255)
    created_at: Optional[datetime] = None
    expires_at: datetime
    result_due_by: Optional[datetime] = None

    @model_validator(mode="after")
    def _one_binding(self) -> "TalonActionBody":
        if (self.thread_id is None) == (self.job_id is None):
            raise ValueError("a record is bound to exactly one of a thread and a job")
        return self

    @property
    def is_card(self) -> bool:
        """An investigation's card (bound to a job), not a chat proposal."""
        return self.job_id is not None


class TalonOutcomeAnswer(TalonActionBody):
    """talon-analyst's answer to ``POST /v2/actions/{id}/outcome``: the record, plus ``claimed`` for
    a claim (true only for the request that moved it off ``pending``) or ``recorded`` for a result."""

    claimed: Optional[StrictBool] = None
    recorded: Optional[StrictBool] = None


class ActionFile(BaseModel):
    """Where the file an approved card collects is (talon-analyst plan AP-6b): the card's start row
    (``talon_automation_start``), as CoPilot's finisher and retention move it on. Named as the automated
    starts' list names them. Never the file's contents."""

    start_id: int
    #: One of ``FILE_STATES``; ``pending`` and ``finishing`` are still under way.
    file_state: Optional[str] = None
    #: The collected file's size (never the zip's) and SHA-256.
    file_bytes: Optional[int] = None
    file_sha256: Optional[str] = None
    #: Why it wasn't collected.
    code: Optional[str] = None


class ActionOut(BaseModel):
    """One mirrored proposal, as CoPilot's action routes show it."""

    id: str
    #: A chat proposal's thread; null for a card.
    thread_id: Optional[str] = None
    #: A card's job, alert, automation level and investigation model; null for a chat proposal.
    job_id: Optional[str] = None
    alert_id: Optional[int] = None
    level: Optional[int] = None
    model: Optional[str] = None
    customer_code: str
    requester_user_id: str
    #: The requester's CoPilot user name, read now; None if the user no longer exists.
    requester_username: Optional[str] = None
    action: str
    side_effect: str
    executes_through: Optional[str] = None
    target: Dict[str, Any]
    args: Dict[str, Any]
    #: The model's reason, untrusted plain text: show it as text, never render it.
    reason: str
    #: A comment that holds a link: show the text raw, with the links highlighted, not clickable.
    links: bool
    provenance: Dict[str, Any]
    talon_status: str
    state: str
    state_reason: Optional[str] = None
    #: Whether ``expires_at`` has passed while nobody decided it (shown locally, M5-11 "Expiry").
    expired: bool
    expires_at: datetime
    #: Seconds until ``expires_at`` by CoPilot's clock (0 once passed): the card counts down from
    #: this, not from the browser's clock.
    expires_in_seconds: int
    #: For an approved record: when talon-analyst stops waiting for its result (24 h after the
    #: approval); after it the thread no longer waits on it. None before an approval.
    result_due_by: Optional[datetime] = None
    created_at: Optional[datetime] = None
    decision: Optional[str] = None
    approver_user_id: Optional[int] = None
    approver_username: Optional[str] = None
    decided_at: Optional[datetime] = None
    #: Why it was denied (a reason from the agreement gate's list), when the decider gave one.
    deny_reason: Optional[str] = None
    execution_result: Optional[Dict[str, Any]] = None
    executed_at: Optional[datetime] = None
    #: An executed ``collect_endpoint_file`` card's file; null for anything else.
    file: Optional[ActionFile] = None
    #: Whether talon-analyst has the result (``executed`` or ``failed``).
    outcome_reported: bool
    can_decide: bool
    is_requester: bool


class ActionDenyBody(BaseModel):
    """``POST /api/talon/actions/{id}/deny``'s optional body: why. Required to deny a card (its denial
    is the agreement gate's evidence, talon-analyst SPEC D104: a reason in ``QUALITY_REASONS`` counts
    against Talon, one in ``NEUTRAL_REASONS`` neither way); optional for a chat proposal."""

    model_config = ConfigDict(extra="forbid")

    reason: Optional[JudgmentReason] = None


class ActionResponse(BaseModel):
    success: bool
    message: str
    action: ActionOut


class ActionListResponse(BaseModel):
    success: bool
    message: str
    actions: List[ActionOut]
