"""What the Wazuh rule packs routes answer: the stored release, the sync's state, and each pack against the manager."""

from enum import Enum
from typing import List
from typing import Optional

from pydantic import BaseModel


class SyncOutcome(str, Enum):
    """What one check of the release ended with. Recorded in status.json."""

    STORED = "stored"  # a newer release verified and stored
    UP_TO_DATE = "up_to_date"  # HTTP 304, or the release already stored
    OLDER = "older"  # an earlier release than the stored one: refused (never rolled back)
    CONFLICT = "conflict"  # the stored release's number with other content: refused
    OFF = "off"  # WAZUH_RULE_PACKS_SYNC=off: nothing fetched
    NOT_CONFIGURED = "not_configured"  # no trusted release key in this CoPilot version: nothing fetched
    INVALID_URL = "invalid_url"
    NOT_PUBLISHED = "not_published"  # HTTP 404
    HTTP_ERROR = "http_error"
    UNREACHABLE = "unreachable"
    TOO_LARGE = "too_large"
    REDIRECT_REFUSED = "redirect_refused"
    VERIFICATION_FAILED = "verification_failed"
    STORAGE_ERROR = "storage_error"


FAILED_OUTCOMES = frozenset(
    {
        SyncOutcome.OLDER,
        SyncOutcome.CONFLICT,
        SyncOutcome.INVALID_URL,
        SyncOutcome.NOT_PUBLISHED,
        SyncOutcome.HTTP_ERROR,
        SyncOutcome.UNREACHABLE,
        SyncOutcome.TOO_LARGE,
        SyncOutcome.REDIRECT_REFUSED,
        SyncOutcome.VERIFICATION_FAILED,
        SyncOutcome.STORAGE_ERROR,
    },
)


class StoredRelease(BaseModel):
    """release/state.json: the release this CoPilot holds."""

    sequence: int
    commit: str
    created_at: str
    key_id: str
    bundle_sha256: str
    manifest_sha256: str
    stored_at: str
    source: str  # "github" or "upload"
    uploaded_by: Optional[str] = None
    etag: Optional[str] = None  # the ETag of the answer it came in, sent back as If-None-Match
    previous_sequence: Optional[int] = None
    changed_packs: List[str] = []  # packs whose rules changed since previous_sequence


class SyncCheck(BaseModel):
    """status.json: the last check."""

    checked_at: str
    outcome: SyncOutcome
    message: str
    sequence: Optional[int] = None
    trigger: str = "scheduled"  # "scheduled", "manual", "startup" or "upload"


class SyncStatus(BaseModel):
    enabled: bool
    url: str
    trusted_key_ids: List[str]
    running: bool
    release: Optional[StoredRelease] = None
    last_check: Optional[SyncCheck] = None


class FileState(str, Enum):
    NEW = "new"  # not on the manager
    CURRENT = "current"  # the release's content
    OUTDATED = "outdated"  # an earlier release's content
    CHANGED_HERE = "changed_here"  # content no release had: edited on this manager (left alone)
    RENAMED = "renamed"  # an earlier release's content under the name it had then
    OWNED_ELSEWHERE = "owned_elsewhere"  # another CoPilot feature installs this file
    UNKNOWN = "unknown"  # listed by the manager, but its content couldn't be read


class PackState(str, Enum):
    NOT_INSTALLED = "not_installed"
    UP_TO_DATE = "up_to_date"
    UPDATE_AVAILABLE = "update_available"
    PARTLY_INSTALLED = "partly_installed"
    CHANGED_HERE = "changed_here"
    UNKNOWN = "unknown"


class PackFile(BaseModel):
    name: str
    dir: str
    state: FileState
    reason: Optional[str] = None  # changed_here: "edited" or "rules_disabled"; unknown: "unreadable"
    installed_as: Optional[str] = None  # the earlier name it is on the manager under (renamed, or changed there)
    leftovers: List[str] = []  # earlier names still on the manager beside it: their rules load twice
    rule_count: int = 0
    disabled_rules: List[int] = []  # its rules CoPilot's "disable rule" recorded


class PackPrerequisite(BaseModel):
    kind: str
    text: str
    rules: Optional[List[str]] = None
    snippet: Optional[str] = None


class PackReview(BaseModel):
    group: str
    date: str


class PackStatus(BaseModel):
    id: str
    title: str
    summary: str
    folder: str
    ranges: List[str]
    state: PackState
    changed_in: int
    changed_since_previous: bool  # its rules changed in the newest release
    ignored: bool  # an admin dismissed this pack's update until it changes again
    rule_count: int
    files: List[PackFile]
    prerequisites: List[PackPrerequisite]
    review_by: List[PackReview]
    readme: Optional[str] = None
    warnings: List[str] = []


class RetiredFile(BaseModel):
    """A file SOCFortress took out of the release that the manager still loads."""

    name: str
    dir: str
    released_content: bool  # its content is one a release had (False: edited on this manager)


class LocalFile(BaseModel):
    name: str
    dir: str


class ManagerInfo(BaseModel):
    reachable: bool
    error: Optional[str] = None
    version: Optional[str] = None
    cluster_enabled: Optional[bool] = None
    read_at: Optional[str] = None


class PackCounts(BaseModel):
    packs: int = 0
    up_to_date: int = 0
    update_available: int = 0  # not counting the ignored ones
    not_installed: int = 0
    changed_here: int = 0
    partly_installed: int = 0
    unknown: int = 0
    ignored: int = 0
    retired_installed: int = 0


class PacksOverview(BaseModel):
    release: Optional[StoredRelease] = None
    wazuh_tested: List[str] = []
    manager: ManagerInfo
    counts: PackCounts
    packs: List[PackStatus] = []
    retired: List[RetiredFile] = []
    local_files: List[LocalFile] = []


class FileDiff(BaseModel):
    name: str
    dir: str
    state: FileState
    installed_as: Optional[str] = None
    diff: Optional[str] = None  # unified diff, manager → release; None when the file isn't on the manager
    truncated: bool = False
    release_content: Optional[str] = None  # the release's file, when the manager has none
