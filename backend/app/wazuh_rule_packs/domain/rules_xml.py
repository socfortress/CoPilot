"""
The rules of a rule file, in file order, read as text the way Wazuh-Rules' ``tools/release.py`` reads them (its
``parse_rules``): Wazuh accepts bare ``&`` and ``<`` in its regexes, which an XML parser refuses, and a rule file is a
list of ``<group>`` elements, not one document. Comments are dropped first.

What a deploy's preview needs per rule: its ID and level, ``overwrite="yes"``, what it hangs on (``if_sid``,
``if_matched_sid``, ``if_group``, ``if_matched_group``), the groups it is in (the ``<group name="">`` around it and its
own ``<group>`` elements) and the CDB lists it reads.
"""

import re
from dataclasses import dataclass
from dataclasses import field
from typing import List
from typing import Set

COMMENT = re.compile(r"<!--.*?-->", re.S)
TOKEN = re.compile(r"<group\s+name\s*=\s*(?:\"([^\"]*)\"|'([^']*)')\s*>|</group>|<rule\b([^>]*)>(.*?)</rule>", re.S)
DESCRIPTION_LIMIT = 300


class RuleFileError(ValueError):
    """A rule whose ID or level isn't a number: the release tool refuses those, so a signed file never has one."""


@dataclass(frozen=True)
class RuleDef:
    id: int
    level: int
    position: int  # its place in the file, from 0
    overwrite: bool = False
    if_sid: List[int] = field(default_factory=list)
    if_matched_sid: List[int] = field(default_factory=list)
    if_group: List[str] = field(default_factory=list)  # OS_Match patterns: "a|b" is either group
    if_matched_group: List[str] = field(default_factory=list)
    groups: Set[str] = field(default_factory=set)
    lists: List[str] = field(default_factory=list)
    description: str = ""


def _attr(tag: str, name: str):
    match = re.search(r"\b%s\s*=\s*(?:\"([^\"]*)\"|'([^']*)')" % name, tag)
    if not match:
        return None
    return match.group(1) if match.group(1) is not None else match.group(2)


def _texts(body: str, tag: str) -> List[str]:
    return re.findall(r"<%s\b[^>]*>(.*?)</%s>" % (tag, tag), body, re.S)


def _names(text: str) -> List[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def _ids(body: str, tag: str) -> List[int]:
    return [int(x) for value in _texts(body, tag) for x in re.split(r"[\s,]+", value.strip()) if x.isdigit()]


def _patterns(body: str, tag: str) -> List[str]:
    return [value.strip() for value in _texts(body, tag) if value.strip()]


def parse_rules(content) -> List[RuleDef]:
    """Every rule of CONTENT (bytes or text), in file order."""
    text = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content
    rules: List[RuleDef] = []
    stack: List[List[str]] = []
    for match in TOKEN.finditer(COMMENT.sub("", text)):
        if match.group(3) is None:
            if match.group(0) == "</group>":
                if stack:
                    stack.pop()
            else:
                stack.append(_names(match.group(1) if match.group(1) is not None else match.group(2)))
            continue
        head, body = match.group(3), match.group(4)
        rule_id, level = _attr(head, "id"), (_attr(head, "level") or "").strip()
        if rule_id is None or not rule_id.strip().isdigit() or not level.isdigit():
            raise RuleFileError(f"a rule with id {rule_id!r} and level {level!r}")
        groups = {g for names in stack for g in names}
        groups.update(g for value in _texts(body, "group") for g in _names(value))
        descriptions = _texts(body, "description")
        rules.append(
            RuleDef(
                id=int(rule_id),
                level=int(level),
                position=len(rules),
                overwrite=(_attr(head, "overwrite") or "").strip() == "yes",
                if_sid=_ids(body, "if_sid"),
                if_matched_sid=_ids(body, "if_matched_sid"),
                if_group=_patterns(body, "if_group"),
                if_matched_group=_patterns(body, "if_matched_group"),
                groups=groups,
                lists=[v.strip() for v in _texts(body, "list") if v.strip()],
                description=" ".join(descriptions[0].split())[:DESCRIPTION_LIMIT] if descriptions else "",
            ),
        )
    return rules


def parse_ids(text: object) -> List[int]:
    """The rule IDs of an API ``details.if_sid`` value ("5700", "60009, 60010")."""
    if isinstance(text, (int,)) and not isinstance(text, bool):
        return [text]
    if not isinstance(text, str):
        return []
    return [int(x) for x in re.split(r"[\s,]+", text.strip()) if x.isdigit()]


def group_string(groups) -> str:
    """A rule's groups as analysisd holds them, for ``if_group`` matching: every name followed by a comma."""
    return "".join(f"{g}," for g in groups)


def matches_group(pattern: str, groups_text: str) -> bool:
    """Whether an ``if_group`` pattern matches a rule's groups, as Wazuh's OS_Match does: "a|b" is either, each a
    case-insensitive substring, "^" and "$" anchor it."""
    haystack = groups_text.lower()
    for alternative in pattern.lower().split("|"):
        alternative = alternative.strip()
        if not alternative:
            continue
        start, end = alternative.startswith("^"), alternative.endswith("$")
        needle = alternative[1 if start else 0 : len(alternative) - 1 if end else len(alternative)]
        if start and end:
            if haystack == needle:
                return True
        elif start:
            if haystack.startswith(needle):
                return True
        elif end:
            if haystack.endswith(needle):
                return True
        elif needle in haystack:
            return True
    return False
