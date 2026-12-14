"""
Each pack of a release against what the Wazuh manager holds: pure, the manager's files read by the caller.

A file is compared by the SHA-256 of its content with CRLF made LF (``sha256_lf``), so a copy a Windows checkout wrote
still reads as the release's. The release says which contents its files had before (``previous``) and under which
names (``replaces``), and which files it dropped (``removed``): anything else on the manager is either an edit made
there or a file of the manager's own, and is never treated as SOCFortress's.

CoPilot's "disable rule" writes the rule's whole file back from the manager API's JSON view, with the level changed and
the file's comments and layout lost, so a file with a disabled rule reads as changed on this manager, with that reason,
and as edited once the rule is back.
"""

from dataclasses import dataclass
from dataclasses import field
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import Mapping
from typing import Optional
from typing import Tuple

from app.wazuh_rule_packs.schema.manifest import Manifest
from app.wazuh_rule_packs.schema.manifest import ReleaseFile
from app.wazuh_rule_packs.schema.packs import FileState
from app.wazuh_rule_packs.schema.packs import LocalFile
from app.wazuh_rule_packs.schema.packs import PackCounts
from app.wazuh_rule_packs.schema.packs import PackFile
from app.wazuh_rule_packs.schema.packs import PackPrerequisite
from app.wazuh_rule_packs.schema.packs import PackReview
from app.wazuh_rule_packs.schema.packs import PackState
from app.wazuh_rule_packs.schema.packs import PackStatus
from app.wazuh_rule_packs.schema.packs import RetiredFile

# Files another CoPilot feature installs and keeps current: the Sysmon sensor health rules (Sysmon Config page)
OWNED_ELSEWHERE = frozenset({"sysmon_sensor_health_rules.xml"})

EDITED = "edited"
RULES_DISABLED = "rules_disabled"
UNREADABLE = "unreadable"


@dataclass(frozen=True)
class ManagerFile:
    name: str
    dir: str
    sha256_lf: Optional[str]  # None: listed, but its content couldn't be read


@dataclass(frozen=True)
class Inventory:
    """The manager's own rule and decoder files (etc/rules, etc/decoders), keyed by (dir, name)."""

    files: Mapping[Tuple[str, str], ManagerFile] = field(default_factory=dict)
    disabled_rule_ids: FrozenSet[int] = frozenset()


@dataclass(frozen=True)
class Classification:
    packs: List[PackStatus]
    retired: List[RetiredFile]
    local_files: List[LocalFile]
    counts: PackCounts


def released_names(manifest: Manifest) -> Dict[Tuple[str, str], str]:
    """Every (dir, name) a release ever gave a file: now, before a rename, or before it was dropped. Value: why."""
    names: Dict[Tuple[str, str], str] = {}
    for entry in manifest.files:
        names[(entry.dir, entry.name)] = "current"
        for old in entry.replaces:
            names.setdefault((entry.dir, old.name), "replaced")
    for gone in manifest.removed:
        for directory in ("etc/rules", "etc/decoders"):
            names.setdefault((directory, gone.name), "removed")
    return names


def _content_state(sha: Optional[str], entry: ReleaseFile, disabled: List[int]) -> Tuple[FileState, Optional[str]]:
    if sha is None:
        return FileState.UNKNOWN, UNREADABLE
    if sha == entry.sha256_lf:
        return FileState.CURRENT, None
    if sha in entry.previous:
        return FileState.OUTDATED, None
    return FileState.CHANGED_HERE, RULES_DISABLED if disabled else EDITED


def classify_file(entry: ReleaseFile, inventory: Inventory) -> PackFile:
    disabled = sorted(set(entry.rule_ids) & inventory.disabled_rule_ids)
    common = dict(name=entry.name, dir=entry.dir, rule_count=len(entry.rule_ids), disabled_rules=disabled)
    if entry.name in OWNED_ELSEWHERE:
        return PackFile(state=FileState.OWNED_ELSEWHERE, **common)
    earlier = [(old, inventory.files[(entry.dir, old.name)]) for old in entry.replaces if (entry.dir, old.name) in inventory.files]
    here = inventory.files.get((entry.dir, entry.name))
    if here is not None:
        state, reason = _content_state(here.sha256_lf, entry, disabled)
        return PackFile(state=state, reason=reason, leftovers=[old.name for old, _ in earlier], **common)
    if not earlier:
        return PackFile(state=FileState.NEW, **common)
    (old, found), rest = earlier[0], earlier[1:]
    leftovers = [other.name for other, _ in rest]
    if found.sha256_lf is None:
        state, reason = FileState.UNKNOWN, UNREADABLE
    elif found.sha256_lf in old.sha256_lf:
        state, reason = FileState.RENAMED, None
    else:
        state, reason = FileState.CHANGED_HERE, RULES_DISABLED if disabled else EDITED
    return PackFile(state=state, reason=reason, installed_as=old.name, leftovers=leftovers, **common)


def pack_state(files: List[PackFile]) -> PackState:
    states = [f.state for f in files if f.state != FileState.OWNED_ELSEWHERE]
    if not states:
        return PackState.UP_TO_DATE
    if FileState.UNKNOWN in states:
        return PackState.UNKNOWN
    if all(s == FileState.NEW for s in states):
        return PackState.NOT_INSTALLED
    if FileState.CHANGED_HERE in states:
        return PackState.CHANGED_HERE
    if all(s == FileState.CURRENT for s in states):
        return PackState.UP_TO_DATE
    if any(s in (FileState.OUTDATED, FileState.RENAMED) for s in states):
        return PackState.UPDATE_AVAILABLE
    return PackState.PARTLY_INSTALLED


def _warnings(files: List[PackFile]) -> List[str]:
    warnings = []
    for f in files:
        for old in f.leftovers:
            warnings.append(f"{old} is still on the manager beside {f.name}: their rules load twice, and Wazuh keeps the first.")
    return warnings


def classify(
    manifest: Manifest,
    inventory: Inventory,
    ignored: Mapping[str, int],
    previous_sequence: Optional[int] = None,
) -> Classification:
    """
    The packs of MANIFEST against INVENTORY. IGNORED: pack id → the ``changed_in`` an admin dismissed its update at (the
    dismissal lasts until the pack changes again). PREVIOUS_SEQUENCE: the release stored before, for "changed since".
    """
    by_name = {f.name: f for f in manifest.files}
    counts = PackCounts()
    packs: List[PackStatus] = []
    for pack in manifest.packs:
        entries = [by_name[name] for name in [*pack.files, *pack.decoders] if name in by_name]
        files = [classify_file(entry, inventory) for entry in entries]
        state = pack_state(files)
        ignored_now = ignored.get(pack.id) == pack.changed_in
        status = PackStatus(
            id=pack.id,
            title=pack.title,
            summary=pack.summary,
            folder=pack.folder,
            ranges=list(pack.ranges),
            state=state,
            changed_in=pack.changed_in,
            changed_since_previous=previous_sequence is not None and pack.changed_in > previous_sequence,
            ignored=ignored_now,
            rule_count=sum(len(entry.rule_ids) for entry in entries),
            files=files,
            prerequisites=[PackPrerequisite(**p.model_dump()) for p in pack.prerequisites],
            review_by=[PackReview(**r.model_dump()) for r in pack.review_by],
            readme=pack.readme,
            warnings=_warnings(files),
        )
        packs.append(status)
        counts.packs += 1
        counts.ignored += int(ignored_now)
        if state == PackState.UPDATE_AVAILABLE:
            counts.update_available += int(not ignored_now)
        else:
            attribute = state.value
            setattr(counts, attribute, getattr(counts, attribute) + 1)

    retired: List[RetiredFile] = []
    for gone in manifest.removed:
        for directory in ("etc/rules", "etc/decoders"):
            found = inventory.files.get((directory, gone.name))
            if found is not None:
                retired.append(RetiredFile(name=gone.name, dir=directory, released_content=found.sha256_lf in gone.sha256_lf))
    counts.retired_installed = len(retired)

    named = released_names(manifest)
    local_files = sorted(
        (LocalFile(name=f.name, dir=f.dir) for key, f in inventory.files.items() if key not in named),
        key=lambda f: (f.dir, f.name),
    )
    return Classification(packs=packs, retired=retired, local_files=local_files, counts=counts)


def changed_packs(manifest: Manifest, previous_sequence: Optional[int]) -> List[str]:
    """The packs whose rules changed after PREVIOUS_SEQUENCE; none for the first release a CoPilot stores."""
    if previous_sequence is None:
        return []
    return [pack.id for pack in manifest.packs if pack.changed_in > previous_sequence]
