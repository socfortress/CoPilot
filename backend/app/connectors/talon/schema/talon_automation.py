"""Shapes of the per-customer automation policy, the global automation switch and the dry-run route
(talon-analyst plan AP-2; SPEC D85, D86; ``services/talon_automation.py``), and of the agreement gate
for levels 2-4 (talon-analyst plan AP-2b; SPEC D104; ``services/talon_automation_gate.py``).

Every body is strict (``extra="forbid"``). The policy ``PUT`` is a full replacement: the four modes
every time; ``level_2_artifacts``, ``file_allow_globs`` and ``caps`` are null when unset;
``file_mode`` (talon-analyst plan AP-6f, D107) left out keeps the stored one. The policy's
``level_N_mode`` is the admin's choice in both directions (the ``PUT`` and the answers); at levels 2-4
the mode CoPilot enforces is each ``level_gates`` entry's ``effective_mode`` (D104: a choice of
``auto`` runs as ``propose`` until the level is earned and promoted, or overridden).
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

Mode = Literal["off", "shadow", "propose", "auto"]
FileOs = Literal["windows", "linux"]
GatedLevel = Literal[2, 3, 4]
#: A level's state under the gate (D104): ``not_auto`` (its target isn't auto), ``unearned`` (target
#: auto, running as propose, not enough agreement yet), ``earned`` (target auto, running as propose,
#: agreement enough: an admin may promote it), ``auto`` (promoted on evidence), ``override`` (an admin
#: turned auto on without evidence), ``demoted`` (CoPilot lowered it to propose; an admin promotes it
#: again).
GateState = Literal["not_auto", "unearned", "earned", "auto", "override", "demoted"]
Judgment = Literal["agree", "disagree"]
#: Why a person disagreed (a closed list, as ``FalsePositiveReason`` is). The last three count neither
#: way: they say nothing about Talon's judgement.
JudgmentReason = Literal[
    "NOT_NEEDED",
    "WRONG_TARGET",
    "TOO_INTRUSIVE",
    "UNSAFE",
    "OTHER",
    "DUPLICATE",
    "HOST_UNAVAILABLE",
    "ALREADY_COLLECTED",
]


class TalonAutomationPolicyUpdate(BaseModel):
    """``PUT /api/talon/v2/automation/{customer_code}``."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "level_1_mode": "auto",
                "level_2_mode": "off",
                "level_3_mode": "off",
                "level_4_mode": "off",
                "level_2_artifacts": None,
                "file_mode": "off",
                "file_allow_globs": None,
                "caps": None,
                "acknowledge_risk": False,
                "expected_version": 3,
            },
        },
    )

    level_1_mode: Mode = Field(..., description="Level 1: auto-run catalogue collections")
    level_2_mode: Mode = Field(..., description="Level 2: admin-chosen catalogue collections (AP-6a) and single files (AP-6f)")
    level_3_mode: Mode = Field(..., description="Level 3: read-only commands (not startable yet)")
    level_4_mode: Mode = Field(..., description="Level 4: free-form commands (not startable yet)")
    level_2_artifacts: Optional[List[str]] = Field(
        None,
        max_length=32,
        description=(
            "Level 2's artifacts for this customer (talon-analyst SPEC D105): an added name must be a catalogue artifact outside "
            "the auto-run subset that is approved for the deployment (Talon v2 settings, collections); names already stored stay"
        ),
    )
    file_mode: Optional[Mode] = Field(
        None,
        description=(
            "Level 2's single files (talon-analyst plan AP-6f, D107): a file runs in the stricter of this and level 2's effective "
            "mode. Left out (null), the stored mode stays, so a form that doesn't know files never changes it"
        ),
    )
    file_allow_globs: Optional[Dict[FileOs, List[str]]] = Field(
        None,
        description=(
            "Level 2's file allow globs per OS: absolute paths where * matches within a folder, ** any folders and ? one "
            "character; a file is collected only on a path one of its host's OS's globs matches"
        ),
    )
    caps: Optional[Dict[str, StrictInt]] = Field(None, description="Cap overrides by name, each between 0 and its default")
    acknowledge_risk: StrictBool = Field(False, description="Required (true) to raise level 3 or 4; recorded with the admin")
    expected_version: StrictInt = Field(
        ...,
        ge=0,
        description=(
            "Required: the version the admin read (GET's version; 0 when the customer has no row yet, so the first PUT sends 0). "
            "Another version is a 409, so a concurrent change is never overwritten unseen"
        ),
    )


class TalonAutomationLevelGate(BaseModel):
    """One gated level's state (D104): the admin's choice, what CoPilot enforces, and the evidence."""

    level: int
    target_mode: Mode = Field(..., description="The admin's choice (the PUT's level_N_mode)")
    effective_mode: Mode = Field(..., description="What CoPilot enforces and talon-analyst reads")
    state: GateState
    floor: float = Field(..., description="The lower bound the agreement must reach for the level to be earned")
    agreed: int = Field(..., description="Decisions that agreed with Talon, in the window, on the current model")
    decided: int = Field(..., description="Decisions that count, in the window, on the current model")
    lower_bound: float = Field(..., description="One-sided 95% Wilson lower bound of the agreement (0 with no decisions)")
    upper_bound: float = Field(..., description="One-sided 95% Wilson upper bound of the agreement (1 with no decisions)")
    earned: bool = Field(..., description="Whether the lower bound has reached the floor")
    agreements_needed: Optional[int] = Field(
        None,
        description="Further agreeing decisions, with none against, that would earn the level (0 when earned; null past 1000)",
    )
    should_not_have_run_marks: int = Field(
        ...,
        description="'Should not have run' marks on the level's automated starts in the last 30 days",
    )
    marks_to_demote: int = Field(..., description="How many such marks demote the level from auto")
    override_by_username: Optional[str] = None
    override_at: Optional[datetime] = None
    demoted_at: Optional[datetime] = None
    demoted_code: Optional[str] = Field(None, description="AGREEMENT_FELL, SHOULD_NOT_HAVE_RUN or MODEL_CHANGED")
    demoted_reason: Optional[str] = None


class TalonAutomationPolicyResponse(BaseModel):
    success: bool
    message: str
    customer_code: str
    exists: bool = Field(..., description="Whether the customer has a policy row; no row means every level off")
    automation_enabled: bool = Field(..., description="The global switch (GET/PUT /api/talon/v2/settings/automation)")
    level_1_mode: Mode
    level_2_mode: Mode = Field(..., description="The admin's choice; the enforced mode is level_gates' effective_mode")
    level_3_mode: Mode = Field(..., description="The admin's choice; the enforced mode is level_gates' effective_mode")
    level_4_mode: Mode = Field(..., description="The admin's choice; the enforced mode is level_gates' effective_mode")
    level_gates: List[TalonAutomationLevelGate] = Field(
        default_factory=list,
        description="Levels 2-4 under the agreement gate (talon-analyst plan AP-2b, D104)",
    )
    automation_model: Optional[str] = Field(None, description="The investigation model the evidence counts on (the last one seen)")
    automation_model_since: Optional[datetime] = None
    no_evidence_acknowledgement_text: str = Field(
        "",
        description="The text an admin acknowledges to turn auto on for a level 2-4 that isn't earned",
    )
    level_2_artifacts: Optional[List[str]] = None
    level_2_approved_artifacts: Optional[List[str]] = Field(
        None,
        description="The level-2 artifacts approved for the deployment (Talon v2 settings, collections); null: none",
    )
    file_mode: Mode = Field("off", description="The admin's mode for files (AP-6f, D107)")
    file_effective_mode: Mode = Field("off", description="What a file start or dry run runs in: the stricter of file_mode and level 2's")
    file_allow_globs: Optional[Dict[str, List[str]]] = None
    file_invalid_globs: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Stored globs, per OS, that the glob syntax refuses: never matched (a policy saved before the check)",
    )
    file_collection_approved: bool = Field(
        False,
        description="Whether Generic.Collectors.File is approved for the deployment (Talon v2 settings, collections)",
    )
    caps: Optional[Dict[str, int]] = Field(None, description="The overrides as stored")
    effective_caps: Dict[str, int] = Field(..., description="Every cap with the overrides applied")
    cap_defaults: Dict[str, int]
    enforced_caps: List[str] = Field(..., description="The caps CoPilot enforces on starts today")
    startable_levels: List[int] = Field(
        ...,
        description="The levels CoPilot can start in auto today; other levels' auto starts are refused",
    )
    service_user_assigned: bool = Field(
        ...,
        description="Whether the Talon service user is assigned this customer; if not, no level can be raised",
    )
    risk_acknowledgement_text: str = Field(..., description="The text an admin acknowledges to raise level 3 or 4")
    risk_acknowledged_by_user_id: Optional[int] = None
    risk_acknowledged_by_username: Optional[str] = None
    risk_acknowledged_at: Optional[datetime] = None
    shadow_reviewed: Optional[Dict[str, Dict[str, Any]]] = None
    version: int = Field(..., description="0 when there is no row")
    updated_by_user_id: Optional[int] = None
    updated_by_username: Optional[str] = None
    updated_at: Optional[datetime] = None


class TalonAutomationPromote(BaseModel):
    """``POST /api/talon/v2/automation/{customer_code}/promote``: turn ``auto`` on for a level 2-4 whose
    target is already ``auto`` (D104): on evidence (the level is earned), or with the admin's
    acknowledgement that there is none."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"level": 2, "acknowledge_no_evidence": False, "expected_version": 4}},
    )

    level: GatedLevel
    acknowledge_no_evidence: StrictBool = Field(
        False,
        description="True to turn auto on although the level isn't earned; recorded with the admin as an override",
    )
    expected_version: StrictInt = Field(..., ge=1, description="The version the admin read (another version is a 409)")


class TalonAutomationJudgmentUpdate(BaseModel):
    """``PUT /api/talon/v2/automation/starts/{start_id}/judgment``: a person's judgment of an automated
    start or a dry run (D104 a). ``null`` clears it. A ``disagree`` needs a reason; an ``agree`` takes
    none."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"judgment": "disagree", "reason": "NOT_NEEDED"}})

    judgment: Optional[Judgment] = Field(..., description="agree ('would run', 'appropriate'), disagree, or null to clear")
    reason: Optional[JudgmentReason] = Field(None, description="Required with disagree, from the closed list")


class TalonAutomationStartItem(BaseModel):
    """One automated start or dry run, as CoPilot recorded it (never collected rows or a command's text)."""

    id: int
    created_at: datetime
    alert_id: int
    hostname: str
    velociraptor_id: str
    level: Optional[int] = None
    mode: str
    artifact: Optional[str] = None
    parameters: Optional[List[List[str]]] = None
    file_path: Optional[str] = Field(
        None,
        description="A single file's canonical path (AP-6f); escaped for display if the rules refused it",
    )
    file_bytes: Optional[int] = Field(None, description="The collected file's size, never the zip's")
    file_sha256: Optional[str] = None
    file_state: Optional[str] = Field(None, description="Where a started file collection is (talon_v2.FILE_STATES)")
    verdict: str
    code: Optional[str] = None
    job_id: Optional[str] = None
    trigger_source: Optional[str] = None
    model: Optional[str] = None
    judgeable: bool = Field(..., description="Whether a person may judge it: a dry run, or a start that started or may have")
    judgment: Optional[str] = None
    judgment_reason: Optional[str] = None
    judged_by_username: Optional[str] = None
    judged_at: Optional[datetime] = None


class TalonAutomationStartsResponse(BaseModel):
    success: bool
    message: str
    customer_code: str
    starts: List[TalonAutomationStartItem]
    can_judge: bool = Field(..., description="Whether the caller may judge these (an admin, or a responder assigned to the customer)")
    next_before_id: Optional[int] = Field(None, description="Pass as before_id for the next page; null on the last")


class TalonAutomationJudgmentResponse(BaseModel):
    success: bool
    message: str
    start: TalonAutomationStartItem
    level_gate: Optional[TalonAutomationLevelGate] = Field(None, description="The level's gate after the judgment (levels 2-4)")


class TalonAutomationSwitchUpdate(BaseModel):
    """``PUT /api/talon/v2/settings/automation``."""

    model_config = ConfigDict(extra="forbid")

    automation_enabled: StrictBool


class TalonAutomationSwitchResponse(BaseModel):
    success: bool
    message: str
    connector_name: str
    automation_enabled: bool
    updated_by_user_id: Optional[int] = None
    updated_at: Optional[datetime] = None


class TalonAutomationDryRunResponse(BaseModel):
    """``POST /api/talon/v2/automation/dry-run``: what CoPilot would have done with the same body on
    ``/api/artifacts/collect/start``, recorded; nothing starts."""

    success: bool
    message: str = Field(..., description="'would start', or the refusal's fixed text as the start route gives it")
    verdict: Literal["would_start", "refused"]
    code: Optional[str] = Field(None, description="The refusal's code (null when it would start)")
    status_code: Optional[int] = Field(None, description="The status the start route would have answered with (null when it would start)")
    level: Optional[int] = Field(None, description="CoPilot's classification of the request")
    mode: Optional[Mode] = Field(None, description="That level's mode in the customer's policy now")
    record_id: int = Field(..., description="The talon_automation_start row recording this dry run")


#: CoPilot's severities, highest first, as the verdict context counts them.
VerdictSeverity = Literal["Critical", "High", "Medium", "Low", "Informational"]
#: How much of CoPilot's verdict column talon-analyst could read (``missing``, ``denied``: every alert undecided).
VerdictsReadable = Literal["read", "verdict_only", "missing", "denied"]


class TalonAutomationVerdicts(BaseModel):
    """``GET /api/talon/v2/automation/{customer_code}/verdicts``: the verdict context beside the gate's
    score (talon-analyst AP-2b, SPEC D104 b; its §5.9 FR-API-47), relayed and checked field by field
    (``services/talon_automation_verdicts.py``). Context only: it never earns or demotes a level."""

    success: bool = True
    message: str = "Talon verdict context retrieved"
    customer_code: str
    days: int = Field(..., description="The window: the customer's reports created in the last this many days")
    since: Optional[str] = Field(None, description="The window's start (ISO 8601 UTC)")
    reports: int = Field(..., description="The newest report per alert in the window, testing included")
    testing_left_out: int = Field(..., description="Reports that suspected testing: never counted (D28)")
    undecided: int = Field(..., description="Alerts without a TRUE_POSITIVE or FALSE_POSITIVE verdict")
    unrated: int = Field(..., description="Decided alerts whose report has no known severity")
    true_positive: Dict[VerdictSeverity, int] = Field(..., description="Talon's severity on alerts people called true positives")
    false_positive: Dict[VerdictSeverity, int] = Field(..., description="Talon's severity on alerts people called false positives")
    verdicts: VerdictsReadable
    capped: bool = Field(..., description="More reports than talon-analyst counts in one answer (the newest were)")
    agreed: int = Field(
        ...,
        description="Agreeing: a true positive Talon rated High or Critical, a false positive it rated Low or Informational",
    )
    compared: int = Field(..., description="Every true positive and false positive with a known severity but Medium")
    neutral: int = Field(..., description="True and false positives Talon rated Medium: they count neither way")
