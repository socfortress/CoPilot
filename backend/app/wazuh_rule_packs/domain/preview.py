"""
What a deploy of chosen packs would do on this manager (#1447, PR D): pure, from the verified release and what the
caller read on the manager. Nothing here asks the manager anything.

- **Files**: each chosen file is added, updated, written under its new name with the old one deleted, or skipped. A
  file changed on the manager is never replaced (decision 3 of the plan), nor is the Sysmon health file (Sysmon health
  keeps it) or one the manager couldn't serve. An earlier name still on the manager is deleted when it holds an earlier
  release's content, and kept, and named, when someone changed it.
- **The rules after the deploy**, as analysisd would load them: each ``<rule_dir>`` in ossec.conf's order (stock
  ``ruleset/rules`` first), files by name, rules in file order, a file in ``<rule_exclude>`` not at all. Wazuh keeps the
  first definition of an ID (7612: a conflict, which blocks the deploy) unless the later one says ``overwrite="yes"``; a
  parent (``if_sid``) must be loaded before the rule (7617: that parent is ignored; none of them: 7619, the rule is
  ignored), as must an ``if_matched_sid`` (7620) and a rule of an ``if_group``/``if_matched_group`` (7610); a rule whose
  CDB list isn't loaded is ignored (7616). Each "ignored" blocks: they are the load messages the deploy's logtest gate
  fails on. Rules staying on the manager that lose every parent to the deploy block it too. (Verified on Wazuh 4.14.7.)
- **What silences**: level-0 rules (exclusions) and rules that replace another file's (``overwrite="yes"``); one with
  nothing to replace is a warning (7613: loaded as a new rule).
- The **review token** hashes the release, the selection, every change with the hashes before and after, and every
  finding: a deploy whose fresh plan has another token is refused, with the new preview.
"""

import difflib
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from typing import Callable
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from app.connectors.wazuh_manager.services.ruleset_api import RawRead
from app.wazuh_rule_packs.domain.bundle import VerifiedRelease
from app.wazuh_rule_packs.domain.bundle import lf
from app.wazuh_rule_packs.domain.classify import Inventory
from app.wazuh_rule_packs.domain.classify import classify_file
from app.wazuh_rule_packs.domain.classify import pack_state
from app.wazuh_rule_packs.domain.rules_xml import RuleFileError
from app.wazuh_rule_packs.domain.rules_xml import group_string
from app.wazuh_rule_packs.domain.rules_xml import matches_group
from app.wazuh_rule_packs.domain.rules_xml import parse_ids
from app.wazuh_rule_packs.domain.rules_xml import parse_rules
from app.wazuh_rule_packs.schema.deploy import Compatibility
from app.wazuh_rule_packs.schema.deploy import Conflict
from app.wazuh_rule_packs.schema.deploy import DeploySelection
from app.wazuh_rule_packs.schema.deploy import FileAction
from app.wazuh_rule_packs.schema.deploy import FilePlan
from app.wazuh_rule_packs.schema.deploy import HighLevelRule
from app.wazuh_rule_packs.schema.deploy import ListCheck
from app.wazuh_rule_packs.schema.deploy import OldName
from app.wazuh_rule_packs.schema.deploy import ParentProblem
from app.wazuh_rule_packs.schema.deploy import Preview
from app.wazuh_rule_packs.schema.deploy import PreviewPack
from app.wazuh_rule_packs.schema.deploy import Silence
from app.wazuh_rule_packs.schema.deploy import SkipReason
from app.wazuh_rule_packs.schema.manifest import RULES_DIR
from app.wazuh_rule_packs.schema.manifest import ReleaseFile
from app.wazuh_rule_packs.schema.packs import FileState
from app.wazuh_rule_packs.schema.packs import PackPrerequisite

STOCK_DIR = "ruleset/rules"
DEFAULT_RULE_DIRS = (STOCK_DIR, RULES_DIR)
HIGH_LEVEL = 12
MAX_DIFF_LINES = 4000  # per file
MAX_PREVIEW_DIFF_LINES = 20000  # per preview: past it a file's diff is read on its own (the packs tab's diff)
MIN_VERSION = (4, 6, 0)  # relative_dirname on the API's rule and decoder file routes
CHANGED_EARLIER_NAME = "it was changed on this manager: remove or fix it by hand"


class UnknownSelection(ValueError):
    pass


@dataclass(frozen=True)
class LoadedRule:
    """A rule the manager lists (``GET /rules``): every definition of every file, stock ones included."""

    id: int
    level: int
    dir: str
    file: str
    enabled: bool  # False: its file is in <rule_exclude>, so it doesn't load
    groups: Tuple[str, ...] = ()
    if_sid: Tuple[int, ...] = ()
    if_matched_sid: Tuple[int, ...] = ()
    if_group: Tuple[str, ...] = ()
    if_matched_group: Tuple[str, ...] = ()
    description: str = ""
    position: int = 0


def _patterns(value) -> Tuple[str, ...]:
    if isinstance(value, list):
        return tuple(str(p).strip() for p in value if str(p).strip())
    return tuple(p.strip() for p in value.split(",") if p.strip()) if isinstance(value, str) else ()


def loaded_rule(item: dict, position: int) -> Optional[LoadedRule]:
    """One item of ``GET /rules``, or None when it has no usable ID, file or directory."""
    rule_id, filename, directory = item.get("id"), item.get("filename"), item.get("relative_dirname")
    if not isinstance(rule_id, int) or isinstance(rule_id, bool) or not isinstance(filename, str) or not isinstance(directory, str):
        return None
    details = item.get("details") if isinstance(item.get("details"), dict) else {}
    level = item.get("level")
    groups = item.get("groups") if isinstance(item.get("groups"), list) else []
    description = item.get("description")
    return LoadedRule(
        id=rule_id,
        level=level if isinstance(level, int) and not isinstance(level, bool) else 0,
        dir=directory,
        file=filename,
        enabled=item.get("status") != "disabled",
        groups=tuple(str(g) for g in groups if isinstance(g, str)),
        if_sid=tuple(parse_ids(details.get("if_sid"))),
        if_matched_sid=tuple(parse_ids(details.get("if_matched_sid"))),
        if_group=_patterns(details.get("if_group")),
        if_matched_group=_patterns(details.get("if_matched_group")),
        description=" ".join(description.split())[:300] if isinstance(description, str) else "",
        position=position,
    )


@dataclass(frozen=True)
class ManagerView:
    """What the preview reads on the manager, at one moment."""

    inventory: Inventory
    contents: Mapping[Tuple[str, str], RawRead]  # every file a release ever named, read exactly
    rules: Sequence[LoadedRule]
    rule_dirs: Sequence[str] = DEFAULT_RULE_DIRS  # ossec.conf's <rule_dir>, in load order
    rule_exclude: Sequence[str] = ()
    declared_lists: Optional[Sequence[str]] = None  # ossec.conf's <list> (None: unread)
    present_lists: Optional[Sequence[str]] = None  # CDB list files on the manager (None: unread)
    ruleset_read: bool = True  # False: ossec.conf's <ruleset> couldn't be read; the defaults are assumed
    version: Optional[str] = None
    clustered: bool = False
    nodes: Sequence[str] = ("manager",)
    read_at: str = ""


@dataclass(frozen=True)
class Change:
    """One file the deploy writes or deletes, with what it must hold until then (None: absent)."""

    dir: str
    name: str
    content: Optional[bytes]  # None: delete
    expected_sha256: Optional[str]
    pack: Optional[str] = None


@dataclass
class Plan:
    preview: Preview
    changes: List[Change] = field(default_factory=list)


def sha256(content: Optional[bytes]) -> Optional[str]:
    return hashlib.sha256(content).hexdigest() if content is not None else None


def _unique(values: Iterable) -> list:
    return list(dict.fromkeys(values))


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def selected_entries(release: VerifiedRelease, selection: DeploySelection) -> Tuple[List[ReleaseFile], List[str]]:
    """The release's files the selection names, in the release's order, and the packs they belong to."""
    names: List[str] = []
    packs: List[str] = []
    for pack_id in selection.packs:
        pack = release.pack(pack_id)
        if pack is None:
            raise UnknownSelection(f"The stored release has no pack {pack_id}.")
        packs.append(pack.id)
        names += [*pack.files, *pack.decoders]
    for name in selection.files:
        entry = release.file(name)
        if entry is None:
            raise UnknownSelection(f"The stored release has no file {name}.")
        names.append(name)
        packs.append(entry.pack)
    if not names:
        raise UnknownSelection("Choose at least one pack or file.")
    wanted = set(names)
    return [entry for entry in release.manifest.files if entry.name in wanted], _unique(packs)


def _text(content: bytes) -> str:
    return content.decode("utf-8", errors="replace").replace("\r\n", "\n")


def _diff(before: bytes, after: bytes, from_name: str, to_name: str, budget: List[int]) -> Tuple[str, bool]:
    lines = list(difflib.unified_diff(_text(before).splitlines(keepends=True), _text(after).splitlines(keepends=True), from_name, to_name))
    room = max(0, min(MAX_DIFF_LINES, budget[0]))
    budget[0] -= min(len(lines), room)
    return "".join(lines[:room]), len(lines) > room


def _readable(read: Optional[RawRead]) -> Optional[bytes]:
    return read.content if read is not None and read.state == "ok" and read.content is not None else None


def _plan_file(entry: ReleaseFile, view: ManagerView, release: VerifiedRelease, budget: List[int]) -> Tuple[FilePlan, List[Change]]:
    status = classify_file(entry, view.inventory)
    content = release.files[entry.name]
    plan = FilePlan(
        name=entry.name,
        dir=entry.dir,
        pack=entry.pack,
        state=status.state,
        reason=status.reason,
        disabled_rules=status.disabled_rules,
        action=FileAction.SKIP,
        installed_as=status.installed_as,
        rule_count=len(entry.rule_ids),
    )
    changes: List[Change] = []
    on_manager = status.installed_as or entry.name
    here = _readable(view.contents.get((entry.dir, on_manager)))
    if status.state == FileState.NEW:
        plan.action, plan.after_sha256 = FileAction.ADD, sha256(content)
        changes.append(Change(entry.dir, entry.name, content, None, entry.pack))
    elif status.state in (FileState.OUTDATED, FileState.RENAMED) and here is not None:
        renamed = status.state == FileState.RENAMED
        plan.action = FileAction.RENAME if renamed else FileAction.UPDATE
        plan.before_sha256 = None if renamed else sha256(here)
        plan.after_sha256 = sha256(content)
        changes.append(Change(entry.dir, entry.name, content, plan.before_sha256, entry.pack))
        if renamed:
            changes.append(Change(entry.dir, on_manager, None, sha256(here), entry.pack))
    else:
        plan.skip_reason = {
            FileState.CURRENT: SkipReason.CURRENT,
            FileState.CHANGED_HERE: SkipReason.CHANGED_HERE,
            FileState.OWNED_ELSEWHERE: SkipReason.OWNED_ELSEWHERE,
        }.get(status.state, SkipReason.UNREADABLE)
        if plan.skip_reason == SkipReason.CURRENT:
            plan.before_sha256 = plan.after_sha256 = sha256(here) if here is not None else None

    if here is not None and status.state in (FileState.OUTDATED, FileState.RENAMED, FileState.CHANGED_HERE):
        plan.diff, plan.diff_truncated = _diff(
            here,
            content,
            f"manager/{entry.dir}/{on_manager}",
            f"release {release.sequence}/{entry.dir}/{entry.name}",
            budget,
        )

    # Earlier names still beside it: deleted when they hold an earlier release's content and the file itself is in shape
    in_shape = plan.action != FileAction.SKIP or plan.skip_reason == SkipReason.CURRENT
    for old in status.leftovers:
        found = _readable(view.contents.get((entry.dir, old)))
        known = next((e.sha256_lf for e in entry.replaces if e.name == old), [])
        if not in_shape:
            plan.old_names.append(OldName(name=old, delete=False, reason="its file isn't deployed, so it stays"))
        elif found is None:
            plan.old_names.append(OldName(name=old, delete=False, reason="it couldn't be read"))
        elif hashlib.sha256(lf(found)).hexdigest() not in known:
            plan.old_names.append(OldName(name=old, delete=False, reason=CHANGED_EARLIER_NAME))
        else:
            plan.old_names.append(OldName(name=old, delete=True))
            changes.append(Change(entry.dir, old, None, sha256(found), entry.pack))
    return plan, changes


@dataclass
class _Rule:
    id: int
    level: int
    dir: str
    file: str
    position: int
    groups_text: str
    if_sid: Tuple[int, ...]
    if_matched_sid: Tuple[int, ...]
    if_group: Tuple[str, ...]
    if_matched_group: Tuple[str, ...]
    lists: Tuple[str, ...]
    description: str
    overwrite: bool
    ours: bool

    @property
    def path(self) -> str:
        return f"{self.dir}/{self.file}"


def _from_release(rules, directory: str, name: str) -> List[_Rule]:
    return [
        _Rule(
            id=d.id,
            level=d.level,
            dir=directory,
            file=name,
            position=d.position,
            groups_text=group_string(sorted(d.groups)),
            if_sid=tuple(d.if_sid),
            if_matched_sid=tuple(d.if_matched_sid),
            if_group=tuple(d.if_group),
            if_matched_group=tuple(d.if_matched_group),
            lists=tuple(d.lists),
            description=d.description,
            overwrite=d.overwrite,
            ours=True,
        )
        for d in rules
    ]


def _from_manager(rule: LoadedRule) -> _Rule:
    return _Rule(
        id=rule.id,
        level=rule.level,
        dir=rule.dir,
        file=rule.file,
        position=rule.position,
        groups_text=group_string(rule.groups),
        if_sid=rule.if_sid,
        if_matched_sid=rule.if_matched_sid,
        if_group=rule.if_group,
        if_matched_group=rule.if_matched_group,
        lists=(),
        description=rule.description,
        overwrite=False,
        ours=False,
    )


def _list_path(path: str) -> str:
    path = path.strip().strip("/")
    return path[: -len(".cdb")] if path.endswith(".cdb") else path


def _version_parts(text: Optional[str]) -> Optional[Tuple[int, ...]]:
    match = re.match(r"^v?(\d+(?:\.\d+){0,3})", (text or "").strip())
    return tuple(int(x) for x in match.group(1).split(".")) if match else None


def _tested_on(version: Tuple[int, ...], tested: str) -> bool:
    """Whether VERSION is TESTED at the precision TESTED is given in ("4.14" covers 4.14.7)."""
    parts = _version_parts(tested)
    if parts is None:
        return False
    padded = version + (0,) * max(0, len(parts) - len(version))
    return padded[: len(parts)] == parts


_RELEASE_GROUPS: Dict[str, List[Tuple[str, str]]] = {}


def _release_groups(release: VerifiedRelease) -> List[Tuple[str, str]]:
    """(pack, groups text) of every rule of the release, for "deploy that pack too" (parsed once per release)."""
    cached = _RELEASE_GROUPS.get(release.bundle_sha256)
    if cached is None:
        cached = []
        for entry in release.manifest.files:
            if entry.dir != RULES_DIR:
                continue
            try:
                cached += [(entry.pack, group_string(sorted(d.groups))) for d in parse_rules(release.files[entry.name])]
            except RuleFileError:
                continue
        _RELEASE_GROUPS.clear()
        _RELEASE_GROUPS[release.bundle_sha256] = cached
    return cached


class _Simulation:
    """The rules after the deploy, in load order."""

    def __init__(self, files: Dict[Tuple[str, str], List[_Rule]], order: Callable[[str, str], Tuple[int, str]]):
        self.order = order
        keys = sorted(files, key=lambda key: order(*key))
        self.rules = [rule for key in keys for rule in sorted(files[key], key=lambda r: r.position)]
        self.by_id: Dict[int, List[_Rule]] = {}
        for rule in self.rules:
            self.by_id.setdefault(rule.id, []).append(rule)

    def load_key(self, rule: _Rule) -> Tuple[int, str, int]:
        return (*self.order(rule.dir, rule.file), rule.position)


def _conflicts(simulation: _Simulation) -> List[Conflict]:
    """Every pair of definitions of one ID, one of them deployed, where the later one doesn't replace the first."""
    conflicts: List[Conflict] = []
    seen: Set[Tuple] = set()
    for rule in (r for r in simulation.rules if r.ours):
        for other in simulation.by_id[rule.id]:
            if other is rule:
                continue
            first, second = sorted((rule, other), key=simulation.load_key)
            if second.overwrite:
                continue  # a replacement, not a duplicate
            pair = (first.path, first.position, second.path, second.position)
            if pair in seen:
                continue
            seen.add(pair)
            conflicts.append(
                Conflict(
                    rule_id=rule.id,
                    file=rule.path,
                    other_file=other.path,
                    other_is_stock=other.dir == STOCK_DIR,
                    kept=first.path,
                    dropped=second.path,
                ),
            )
    return conflicts


def build_preview(release: VerifiedRelease, selection: DeploySelection, view: ManagerView) -> Plan:
    entries, pack_ids = selected_entries(release, selection)
    budget = [MAX_PREVIEW_DIFF_LINES]
    plans: List[FilePlan] = []
    changes: List[Change] = []
    for entry in entries:
        plan, file_changes = _plan_file(entry, view, release, budget)
        plans.append(plan)
        changes += file_changes

    blockers: List[str] = []
    warnings: List[str] = []
    rule_dirs = list(view.rule_dirs) or list(DEFAULT_RULE_DIRS)
    excluded = {name.rsplit("/", 1)[-1] for name in view.rule_exclude}

    def order(directory: str, name: str) -> Tuple[int, str]:
        return (rule_dirs.index(directory) if directory in rule_dirs else len(rule_dirs), name)

    if not view.ruleset_read:
        warnings.append(
            "ossec.conf's <ruleset> couldn't be read: the default load order is assumed, and CDB lists and excluded files aren't checked.",
        )
    if RULES_DIR not in rule_dirs:
        blockers.append(f"ossec.conf's <ruleset> doesn't load {RULES_DIR}, where the packs are deployed: their rules would never load.")

    # The rules after the deploy: the manager's that stay, and the written files' as the release has them
    gone = {(c.dir, c.name) for c in changes}
    files: Dict[Tuple[str, str], List[_Rule]] = {}
    for rule in view.rules:
        if rule.enabled and (rule.dir, rule.file) not in gone:
            files.setdefault((rule.dir, rule.file), []).append(_from_manager(rule))
    for change in changes:
        if change.content is None or change.dir != RULES_DIR:
            continue
        if change.name in excluded:
            warnings.append(
                f"{change.dir}/{change.name} is in ossec.conf's <rule_exclude>: it is written but doesn't load, so its rules stay off.",
            )
            continue
        try:
            files[(change.dir, change.name)] = _from_release(parse_rules(change.content), change.dir, change.name)
        except RuleFileError:
            blockers.append(f"The rules of {change.name} couldn't be read.")
    simulation = _Simulation(files, order)
    conflicts = _conflicts(simulation)

    providers: Dict[int, str] = {}
    for entry in release.manifest.files:
        for rule_id in entry.rule_ids:
            providers.setdefault(rule_id, entry.pack)
    chosen = set(pack_ids)

    def packs_with_ids(missing: Iterable[int]) -> List[str]:
        return sorted({providers[i] for i in missing if i in providers and providers[i] not in chosen})

    def packs_with_groups(patterns: Iterable[str]) -> List[str]:
        return sorted(
            {pack for pack, text in _release_groups(release) if pack not in chosen and any(matches_group(p, text) for p in patterns)},
        )

    declared = {_list_path(p) for p in view.declared_lists} if view.declared_lists is not None else None
    present = {_list_path(p) for p in view.present_lists} if view.present_lists is not None else None
    parents: List[ParentProblem] = []
    silences: List[Silence] = []
    list_rules: Dict[str, List[int]] = {}
    defined: Set[int] = set()
    group_texts: Set[str] = set()
    first_definition: Dict[int, _Rule] = {}
    current = {(r.id, r.level) for r in view.rules if r.enabled}
    for rule in simulation.rules:
        if not rule.ours:
            defined.add(rule.id)
            first_definition.setdefault(rule.id, rule)
            group_texts.add(rule.groups_text)
            continue
        ignored = False
        target = first_definition.get(rule.id) if rule.overwrite else None
        if rule.overwrite and target is None:
            warnings.append(
                f"Rule {rule.id} in {rule.path} replaces a rule (overwrite) that isn't loaded before it: Wazuh loads it as a new rule (7613).",
            )
        if target is None:  # a replacement keeps the parents of the rule it replaces
            for kind, sids, code in (("if_sid", rule.if_sid, 7619), ("if_matched_sid", rule.if_matched_sid, 7620)):
                missing = _unique(s for s in sids if s not in defined)
                if not missing:
                    continue
                blocks = kind == "if_matched_sid" or len(missing) == len(set(sids))
                ignored = ignored or blocks
                parents.append(
                    ParentProblem(
                        rule_id=rule.id,
                        file=rule.path,
                        owner="deployed",
                        kind=kind,
                        missing=[str(m) for m in missing],
                        code=code if blocks else 7617,
                        blocks=blocks,
                        provided_by=packs_with_ids(missing),
                    ),
                )
            for kind, patterns in (("if_group", rule.if_group), ("if_matched_group", rule.if_matched_group)):
                lost = [p for p in patterns if not any(matches_group(p, text) for text in group_texts)]
                if lost:
                    ignored = True
                    parents.append(
                        ParentProblem(
                            rule_id=rule.id,
                            file=rule.path,
                            owner="deployed",
                            kind=kind,
                            missing=lost,
                            code=7610,
                            blocks=True,
                            provided_by=packs_with_groups(lost),
                        ),
                    )
        for path in rule.lists:
            path = _list_path(path)
            list_rules.setdefault(path, []).append(rule.id)
            if (declared is not None and path not in declared) or (present is not None and path not in present):
                ignored = True
        if rule.level == 0:
            silences.append(
                Silence(
                    rule_id=rule.id,
                    file=rule.path,
                    kind="level0",
                    level=0,
                    description=rule.description,
                    new=(rule.id, 0) not in current,
                ),
            )
        if target is not None:
            silences.append(
                Silence(
                    rule_id=rule.id,
                    file=rule.path,
                    kind="override",
                    level=rule.level,
                    description=rule.description,
                    target_file=target.path,
                    target_level=target.level,
                    target_description=target.description,
                    new=(rule.id, rule.level) not in current,
                ),
            )
        if not ignored:
            defined.add(rule.id)
            first_definition.setdefault(rule.id, rule)
            group_texts.add(rule.groups_text)

    # Rules staying on the manager whose parents leave with the deploy
    removed = {r.id for r in view.rules if r.enabled} - defined
    removed_groups = {group_string(r.groups) for r in view.rules if r.enabled and (r.dir, r.file) in gone}
    for rule in (r for r in simulation.rules if not r.ours):
        for kind, sids, code in (("if_sid", rule.if_sid, 7619), ("if_matched_sid", rule.if_matched_sid, 7620)):
            lost = [s for s in sids if s in removed]
            if not lost:
                continue
            blocks = kind == "if_matched_sid" or not any(s in defined for s in sids)
            parents.append(
                ParentProblem(
                    rule_id=rule.id,
                    file=rule.path,
                    owner="manager",
                    kind=kind,
                    missing=[str(s) for s in lost],
                    code=code if blocks else 7617,
                    blocks=blocks,
                ),
            )
        for kind, patterns in (("if_group", rule.if_group), ("if_matched_group", rule.if_matched_group)):
            lost = [
                p
                for p in patterns
                if any(matches_group(p, text) for text in removed_groups) and not any(matches_group(p, text) for text in group_texts)
            ]
            if lost:
                parents.append(
                    ParentProblem(rule_id=rule.id, file=rule.path, owner="manager", kind=kind, missing=lost, code=7610, blocks=True),
                )

    lists = [
        ListCheck(
            path=path,
            declared=(path in declared) if declared is not None else None,
            present=(path in present) if present is not None else None,
            rules=sorted(set(ids)),
        )
        for path, ids in sorted(list_rules.items())
    ]
    ours = [r for r in simulation.rules if r.ours]
    high_level = [
        HighLevelRule(rule_id=r.id, file=r.path, level=r.level, description=r.description)
        for r in ours
        if r.level >= HIGH_LEVEL and (r.id, r.level) not in current
    ]
    level_counts = {str(level): count for level, count in sorted(Counter(r.level for r in ours).items())}

    version = _version_parts(view.version)
    tested = list(release.manifest.wazuh_tested)
    compatibility = Compatibility(version=view.version, tested=tested)
    if version is None:
        compatibility.note = "The manager's version couldn't be read."
        warnings.append(compatibility.note)
    else:
        version = (version + (0, 0, 0))[:3]
        compatibility.supported = version >= MIN_VERSION
        compatibility.tested_here = any(_tested_on(version, t) for t in tested)
        if not compatibility.supported:
            compatibility.note = f"Deploying needs Wazuh 4.6 or later (its API's relative_dirname); this manager runs {view.version}."
            blockers.append(compatibility.note)
        elif not compatibility.tested_here:
            compatibility.note = (
                f"SOCFortress tested this release on Wazuh {', '.join(tested) or 'no version'}; this manager runs {view.version}."
            )
            warnings.append(compatibility.note)
        else:
            compatibility.note = f"SOCFortress tested this release on the Wazuh version this manager runs ({view.version})."

    if conflicts:
        ids = sorted({c.rule_id for c in conflicts})
        blockers.append(
            f"{len(ids)} deployed rule {_plural(len(ids), 'ID is', 'IDs are')} also defined in a file staying on the manager: "
            "Wazuh would keep only the first definition of each (7612). Remove or renumber the other definitions first.",
        )
    ignored_ours = sorted({p.rule_id for p in parents if p.blocks and p.owner == "deployed"})
    if ignored_ours:
        blockers.append(
            f"{len(ignored_ours)} deployed {_plural(len(ignored_ours), 'rule hangs', 'rules hang')} on a rule or group that wouldn't be "
            "loaded before it: Wazuh would ignore "
            f"{_plural(len(ignored_ours), 'it', 'them')} (7619, 7620, 7610). Deploy the packs that define them too.",
        )
    orphaned = sorted({p.rule_id for p in parents if p.blocks and p.owner == "manager"})
    if orphaned:
        blockers.append(
            f"{len(orphaned)} {_plural(len(orphaned), 'rule', 'rules')} staying on the manager would lose every parent to this deploy: "
            f"Wazuh would ignore {_plural(len(orphaned), 'it', 'them')}.",
        )
    for check in lists:
        if check.declared is False or check.present is False:
            what = "isn't declared in ossec.conf's <ruleset>" if check.declared is False else "isn't on the manager"
            shown = ", ".join(str(r) for r in check.rules[:10]) + ("…" if len(check.rules) > 10 else "")
            blockers.append(f"The CDB list {check.path} {what}: rules {shown} would be ignored (7616). Add the list first.")
    if lists and (declared is None or present is None):
        warnings.append("The manager's CDB lists couldn't be read: whether the rules that read one load isn't checked.")
    partial = [p for p in parents if not p.blocks]
    if partial:
        warnings.append(
            f"{len(partial)} {_plural(len(partial), 'rule keeps', 'rules keep')} only some of {_plural(len(partial), 'its', 'their')} "
            "parents: Wazuh ignores the missing ones (7617).",
        )
    for plan in plans:
        if plan.skip_reason == SkipReason.UNREADABLE:
            warnings.append(f"{plan.dir}/{plan.installed_as or plan.name} couldn't be read on the manager: it is left as it is.")
        for old in plan.old_names:
            if old.reason == CHANGED_EARLIER_NAME:
                warnings.append(f"{plan.dir}/{old.name}, an earlier name of {plan.name}, was changed on this manager and stays.")

    writes = len([c for c in changes if c.content is not None])
    if not changes:
        blockers.append("Nothing to deploy: every chosen file is up to date or left as it is.")

    packs_out = []
    for pack_id in pack_ids:
        pack = release.pack(pack_id)
        pack_files = [classify_file(e, view.inventory) for e in release.manifest.files if e.pack == pack_id]
        packs_out.append(
            PreviewPack(
                id=pack.id,
                title=pack.title,
                state=pack_state(pack_files),
                prerequisites=[PackPrerequisite(**p.model_dump()) for p in pack.prerequisites],
            ),
        )

    preview = Preview(
        release_sequence=release.sequence,
        bundle_sha256=release.bundle_sha256,
        selection=DeploySelection(packs=sorted(set(selection.packs)), files=sorted(set(selection.files))),
        packs=packs_out,
        files=plans,
        writes=writes,
        deletes=len(changes) - writes,
        conflicts=conflicts,
        parents=parents,
        silences=silences,
        high_level=high_level,
        level_counts=level_counts,
        lists=lists,
        compatibility=compatibility,
        clustered=view.clustered,
        nodes=list(view.nodes),
        blockers=blockers,
        warnings=_unique(warnings),
        can_deploy=not blockers,
        review_token="",
        read_at=view.read_at,
    )
    preview.review_token = review_token(preview, changes)
    return Plan(preview=preview, changes=changes)


def review_token(preview: Preview, changes: Sequence[Change]) -> str:
    """What the admin reviewed, as one hash: the release, the selection, every change and every finding."""
    document = {
        "release": [preview.release_sequence, preview.bundle_sha256],
        "selection": preview.selection.model_dump(),
        "changes": [[c.dir, c.name, c.content is not None, c.expected_sha256, sha256(c.content)] for c in changes],
        "conflicts": [c.model_dump() for c in preview.conflicts],
        "parents": [p.model_dump() for p in preview.parents],
        "silences": [s.model_dump() for s in preview.silences],
        "lists": [x.model_dump() for x in preview.lists],
        "blockers": preview.blockers,
        "manager": [preview.compatibility.version, preview.clustered, list(preview.nodes)],
    }
    return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
