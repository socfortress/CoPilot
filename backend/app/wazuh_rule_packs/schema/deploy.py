"""What the preview, the deploy and its history answer (#1447, PR D), and what they take."""

from enum import Enum
from typing import Dict
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from app.wazuh_rule_packs.schema.manifest import FileName
from app.wazuh_rule_packs.schema.manifest import PackId
from app.wazuh_rule_packs.schema.packs import FileState
from app.wazuh_rule_packs.schema.packs import PackPrerequisite
from app.wazuh_rule_packs.schema.packs import PackState

DEPLOYMENT_ID = r"^\d{8}T\d{6}Z-[0-9a-f]{8}$"


class DeploySelection(BaseModel):
    """The packs, and single files, to deploy. Every file of a chosen pack is in it."""

    model_config = ConfigDict(extra="forbid")

    packs: List[PackId] = Field(default_factory=list, max_length=500)
    files: List[FileName] = Field(default_factory=list, max_length=2000)


class DeployRequest(DeploySelection):
    review_token: str = Field(pattern=r"^[0-9a-f]{64}$")


class FileAction(str, Enum):
    ADD = "add"  # not on the manager: written
    UPDATE = "update"  # an earlier release's content: replaced
    RENAME = "rename"  # an earlier release's content under its earlier name: written under the new one, the old deleted
    SKIP = "skip"  # left as it is (skip_reason)


class SkipReason(str, Enum):
    CURRENT = "current"  # already the release's
    CHANGED_HERE = "changed_here"  # changed on this manager: never replaced
    OWNED_ELSEWHERE = "owned_elsewhere"  # Sysmon health keeps it current
    UNREADABLE = "unreadable"  # the manager couldn't serve it


class OldName(BaseModel):
    """An earlier name of a file still on the manager."""

    name: str
    delete: bool  # an earlier release's content: deleted with the deploy
    reason: Optional[str] = None  # why it stays


class FilePlan(BaseModel):
    name: str
    dir: str
    pack: str
    state: FileState
    reason: Optional[str] = None  # changed_here: "edited" or "rules_disabled"
    disabled_rules: List[int] = []
    action: FileAction
    skip_reason: Optional[SkipReason] = None
    installed_as: Optional[str] = None
    old_names: List[OldName] = []
    before_sha256: Optional[str] = None  # what the file's name holds now (None: absent)
    after_sha256: Optional[str] = None  # what it will hold (the release's bytes)
    rule_count: int = 0
    diff: Optional[str] = None  # unified diff, manager → release (update, rename, changed here)
    diff_truncated: bool = False


class Conflict(BaseModel):
    """A rule ID another file staying on the manager also defines: Wazuh keeps the first loaded (7612)."""

    rule_id: int
    file: str  # dir/name of the deployed file
    other_file: str
    other_is_stock: bool
    kept: str  # the file whose definition Wazuh keeps
    dropped: str


class ParentProblem(BaseModel):
    """What a rule hangs on that won't be there, as analysisd would say at load."""

    rule_id: int
    file: str
    owner: str  # "deployed": a rule of the deploy; "manager": a rule staying on the manager whose parent the deploy removes
    kind: str  # "if_sid", "if_matched_sid", "if_group", "if_matched_group"
    missing: List[str]
    code: int  # 7617 (that parent ignored), 7619, 7620, 7610 (the rule ignored)
    blocks: bool  # the rule would be ignored
    provided_by: List[str] = []  # packs of the release that define what is missing


class Silence(BaseModel):
    """A rule that hides events: level 0 (an exclusion), or a replacement of another file's rule."""

    rule_id: int
    file: str
    kind: str  # "level0" or "override"
    level: int
    description: str = ""
    target_file: Optional[str] = None  # override: the rule it replaces
    target_level: Optional[int] = None
    target_description: Optional[str] = None
    new: bool = False  # no rule loads with this ID at this level now


class HighLevelRule(BaseModel):
    """A deployed rule at level 12 or more that no rule loads with at that level now."""

    rule_id: int
    file: str
    level: int
    description: str = ""


class ListCheck(BaseModel):
    """A CDB list the deployed rules read: a rule whose list isn't loaded is ignored (7616)."""

    path: str
    declared: Optional[bool]  # in ossec.conf's <ruleset> (None: couldn't be read)
    present: Optional[bool]  # the file is on the manager
    rules: List[int]


class PreviewPack(BaseModel):
    id: str
    title: str
    state: PackState
    prerequisites: List[PackPrerequisite] = []


class Compatibility(BaseModel):
    version: Optional[str] = None
    tested: List[str] = []
    tested_here: Optional[bool] = None
    supported: bool = True
    note: str = ""


class Preview(BaseModel):
    release_sequence: int
    bundle_sha256: str
    selection: DeploySelection
    packs: List[PreviewPack]
    files: List[FilePlan]
    writes: int
    deletes: int
    conflicts: List[Conflict] = []
    parents: List[ParentProblem] = []
    silences: List[Silence] = []
    high_level: List[HighLevelRule] = []
    level_counts: Dict[str, int] = {}
    lists: List[ListCheck] = []
    compatibility: Compatibility
    clustered: bool = False
    nodes: List[str] = []
    blockers: List[str] = []
    warnings: List[str] = []
    can_deploy: bool
    review_token: str
    read_at: str


class DeploymentState(str, Enum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"  # stopped before anything was written: nothing changed
    ROLLED_BACK = "rolled_back"  # failed, and every file was put back (verified)
    ROLLBACK_FAILED = "rollback_failed"  # failed, and the rollback couldn't be verified: the manager needs a look
    INTERRUPTED = "interrupted"  # CoPilot stopped while it ran


class DeploymentStep(BaseModel):
    name: str
    status: str  # "running", "done", "failed", "skipped"
    detail: str = ""
    at: str


class DeploymentFile(BaseModel):
    dir: str
    name: str
    action: str  # "write" or "delete"
    pack: Optional[str] = None
    before_sha256: Optional[str] = None  # None: absent before
    after_sha256: Optional[str] = None  # None: absent after


class OnDiskFile(BaseModel):
    path: str
    sha256: Optional[str] = None
    as_it_was: bool


class RollbackOutcome(BaseModel):
    ok: bool
    detail: str
    restarted: bool = False
    on_disk: List[OnDiskFile] = []


class Deployment(BaseModel):
    id: str
    kind: str  # "deploy" or "rollback"
    rollback_of: Optional[str] = None
    state: DeploymentState
    message: str = ""
    requested_by: Optional[str] = None
    requested_by_id: Optional[int] = None
    started_at: str
    finished_at: Optional[str] = None
    heartbeat_at: Optional[str] = None
    release_sequence: Optional[int] = None
    release_commit: Optional[str] = None
    bundle_sha256: Optional[str] = None
    packs: List[str] = []
    files: List[DeploymentFile] = []
    steps: List[DeploymentStep] = []
    nodes: List[str] = []
    clustered: bool = False
    load_messages: List[str] = []  # logtest's load messages naming the deployed rules
    # logtest's warnings before the write (None: it couldn't run): a rollback of this deployment may bring them back
    messages_before: Optional[List[str]] = None
    log_warnings: List[str] = []  # analysisd's warnings since the restart naming the deployed rules
    rollback: Optional[RollbackOutcome] = None
    rolled_back_by: Optional[str] = None  # the deployment that rolled this one back
    can_roll_back: bool = False


class DeploymentSummary(BaseModel):
    id: str
    kind: str
    rollback_of: Optional[str] = None
    state: DeploymentState
    message: str = ""
    requested_by: Optional[str] = None
    started_at: str
    finished_at: Optional[str] = None
    release_sequence: Optional[int] = None
    packs: List[str] = []
    writes: int = 0
    deletes: int = 0
    rolled_back_by: Optional[str] = None
    can_roll_back: bool = False


class DeployStarted(BaseModel):
    deployment_id: str
    message: str
