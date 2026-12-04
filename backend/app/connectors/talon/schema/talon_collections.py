"""Shapes of the collection start route for investigations and its service-account setting
(talon-analyst EA-4b, D77; ``services/talon_collections.py``).

The start body is strict (``extra="forbid"``). Its ``parameters`` are checked by the service, with
fixed texts, never echoing a value: a validation error's answer would carry the value back.
``alert_id`` and ``job_id`` (talon-analyst plan AP-2a): the Talon service account must send
``alert_id`` (else a fixed 403), and its start is bound to CoPilot's own record of that alert
(``services/talon_triggers.py``); ``job_id`` is recorded in the audit event, never trusted. Both are
optional in the schema, and other callers' starts ignore them. ``model`` (talon-analyst plan AP-2b,
D104 g): the requesting run's investigation model, optional, recorded on the service account's start
and dry-run rows (``services/talon_automation_gate.py``). ``file_path`` (talon-analyst plan AP-6f,
SPEC D107): one file for the service account only, with ``artifact_name`` ``Generic.Collectors.File``
and no ``parameters``; its rules are the service's, with fixed texts (``services/talon_file_paths.py``),
so the schema leaves it a plain string.
"""
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StrictBool


class CollectStartBody(BaseModel):
    """``POST /api/artifacts/collect/start``: the host, its client id, the artifact, and its
    parameters as ``{"env": [{"key": …, "value": …}]}`` (talon-analyst's shape, as for an approved
    ``collect_artifact``), or none."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "hostname": "WIN-EXAMPLE-01",
                "velociraptor_id": "C.0123456789abcdef",
                "artifact_name": "Windows.System.Services",
                "parameters": {"env": [{"key": "Calculate_hashes", "value": "N"}, {"key": "CertificateInfo", "value": "N"}]},
                "alert_id": 1234,
                "job_id": "copilot-inv-1234-1761048000000",
            },
        },
    )

    hostname: str = Field(..., min_length=1, max_length=256, description="The host, as its agents row names it")
    velociraptor_id: str = Field(..., min_length=1, max_length=64, description="The host's root-org Velociraptor client id")
    artifact_name: str = Field(..., min_length=1, max_length=256, description="The artifact to collect")
    parameters: Optional[Dict[str, Any]] = Field(None, description='{"env": [{"key": name, "value": text}]}, or none')
    alert_id: Optional[int] = Field(
        None,
        ge=1,
        le=2147483647,
        description="The alert the investigation is about: the Talon service account's start is bound to CoPilot's record of it",
    )
    job_id: Optional[str] = Field(
        None,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9._:-]+$",
        description="talon-analyst's job id, recorded in the audit event, never trusted",
    )
    model: Optional[str] = Field(
        None,
        min_length=1,
        max_length=80,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}$",
        description=(
            "The requesting run's investigation model (talon-analyst plan AP-2b, D104 g): recorded on the start's row; a model "
            "other than the last one seen demotes every automation level 2-4 on auto"
        ),
    )
    file_path: Optional[str] = Field(
        None,
        description=(
            "One file to collect (talon-analyst plan AP-6f, D107): the Talon service account only, with artifact_name "
            "Generic.Collectors.File and no parameters. CoPilot checks it against its path rules, its deny list, the customer's "
            "globs and where it came from (the alert's own context, or a level-1 collection CoPilot started for the alert)"
        ),
    )


class CollectStartResponse(BaseModel):
    """A started flow: never rows. ``flow_id`` is ``F.`` and 1-64 letters or digits."""

    success: bool
    message: str
    flow_id: str
    client_id: str
    artifact: str


class TalonCollectionSettingsResponse(BaseModel):
    success: bool
    message: str
    connector_name: str
    service_username: str = Field(..., description="The CoPilot user held to the allowlist (talon-analyst's service account)")
    service_username_configured: Optional[str] = Field(None, description="The name an admin set; null means the default")
    service_user_exists: bool = Field(..., description="Whether exactly one CoPilot user has that name now")
    service_user_id: Optional[int] = Field(None, description="That user's id now, if one")
    recorded_service_user_id: Optional[int] = Field(None, description="The id recorded at the last save, held to the gate too")
    allowed_artifacts: Optional[List[str]] = Field(None, description="The auto-run artifacts it may start; null: none")
    auto_run_catalogue: Dict[str, Dict[str, str]] = Field(..., description="Every auto-run artifact CoPilot knows, with its pins")
    level_2_artifacts: Optional[List[str]] = Field(
        None,
        description="The artifacts approved for automation level 2 (talon-analyst SPEC D105 c); null: none",
    )
    level_2_catalogue: Dict[str, Dict[str, str]] = Field(
        default_factory=dict,
        description="Every level-2 artifact CoPilot knows, with the pins it is always sent with (nothing else is)",
    )
    level_2_definition_hashes: Dict[str, Dict[str, str]] = Field(
        default_factory=dict,
        description="Per approved level-2 artifact, the SHA-256 of its and its dependencies' definitions, as saved",
    )
    level_2_definitions_match: Dict[str, Optional[bool]] = Field(
        default_factory=dict,
        description="Per approved level-2 artifact, whether Velociraptor's definitions still have those hashes (null: unreadable)",
    )
    file_collection_approved: bool = Field(
        False,
        description="Whether Generic.Collectors.File is approved for level 2's single files (talon-analyst plan AP-6f, D107)",
    )
    file_pins: Dict[str, Dict[str, str]] = Field(
        default_factory=dict,
        description="Per OS (windows, linux), the values a single-file collection is sent with (nothing else is settable)",
    )
    file_definition_hash: Optional[Dict[str, str]] = Field(
        None,
        description="The SHA-256 of Generic.Collectors.File's and its dependencies' definitions, as approved",
    )
    file_definition_matches: Optional[bool] = Field(
        None,
        description="Whether Velociraptor's definitions still have those hashes (null: not approved, or unreadable)",
    )
    definition_hashes: Dict[str, Dict[str, str]] = Field(
        default_factory=dict,
        description="Per allowed artifact, the SHA-256 of its and its dependencies' definitions, as saved",
    )
    definitions_match: Dict[str, Optional[bool]] = Field(
        default_factory=dict,
        description="Per allowed artifact, whether Velociraptor's definitions still have those hashes (null: unreadable)",
    )
    updated_by_user_id: Optional[int] = None
    updated_at: Optional[datetime] = None


class TalonCollectionSettingsUpdate(BaseModel):
    """The first two fields every time: ``null`` puts one back to its default (the ``talon-analyst``
    name; no artifacts). ``level_2_artifacts`` (talon-analyst SPEC D105 c) only when it changes: left
    out, the approved level-2 list and its pins stay as they are; ``null`` approves none.
    ``file_collection_approved`` (talon-analyst plan AP-6f, D107) likewise: left out, unchanged."""

    model_config = ConfigDict(extra="forbid")

    service_username: Optional[str] = Field(..., max_length=256)
    allowed_artifacts: Optional[List[str]] = Field(..., max_length=32)
    level_2_artifacts: Optional[List[str]] = Field(None, max_length=32)
    file_collection_approved: Optional[StrictBool] = Field(
        None,
        description=(
            "Level 2's single files (talon-analyst plan AP-6f, D107), only when it changes: true approves Generic.Collectors.File "
            "and pins its definition as Velociraptor has it now; false withdraws the approval; left out, it stays as it is"
        ),
    )
