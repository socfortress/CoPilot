"""Scoping a follow-up search to an incident's entities and time.

A related CoPilot Search (chosen by ``followup``) is run as its own ``graylog.query`` ANDed
with an *entity scope* and bounded to a *time window* around the incident, so it finds only
activity on the same host / user / address -- not every hit of that detection everywhere.

The scope is a Lucene clause. One entity value is matched across every field that could hold
it, because sources disagree: a host is ``agent_name`` to Wazuh, ``data_win_system_computer``
in a Sysmon event, ``sophos_endpoint_name`` to Sophos, ``MachineName`` to Trellix. The field
list is derived from the same source profiles the extractor reads, so the two can never
drift. Pure: values and the window are passed in (the runner expands an asset to its known
addresses and names via the identity graph before calling here).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Tuple

from app.correlation.domain.entities import EntityType
from app.correlation.domain.profiles import BUILTIN_PROFILES

#: Entity types worth pivoting on: they identify the same subject across detections. Process
#: GUIDs and logon ids are host-local to one event chain and never recur in another search,
#: so they are not pivots.
PIVOTABLE: Tuple[EntityType, ...] = (EntityType.HOST, EntityType.IP, EntityType.USER, EntityType.MAC, EntityType.HASH, EntityType.DOMAIN)

#: Extra raw fields not named in a profile's entity rules but worth matching a value against.
_EXTRA_FIELDS: Dict[EntityType, Tuple[str, ...]] = {
    EntityType.HOST: (
        "agent_name",
        "data_win_system_computer",
        "data_win_eventdata_workstationName",
        "sophos_endpoint_name",
        "MachineName",
        "host",
        "hostname",
    ),
    EntityType.IP: ("agent_ip", "data_srcip", "data_dstip", "srcip", "dstip"),
    EntityType.USER: (
        "data_win_eventdata_user",
        "data_win_eventdata_targetUserName",
        "data_win_eventdata_subjectUserName",
        "data_office365_UserId",
        "sophos_username",
        "UserName",
        "data_srcuser",
        "data_dstuser",
    ),
    EntityType.HASH: ("data_win_eventdata_hashes", "sha256", "md5", "sha1"),
}


def _fields_for(entity_type: EntityType) -> Tuple[str, ...]:
    fields = {rule.field for profile in BUILTIN_PROFILES for rule in profile.fields if rule.type is entity_type}
    fields.update(_EXTRA_FIELDS.get(entity_type, ()))
    return tuple(sorted(fields))


#: Field list per pivotable entity type, computed once.
ENTITY_FIELDS: Dict[EntityType, Tuple[str, ...]] = {t: _fields_for(t) for t in PIVOTABLE}


def escape_lucene(value: str) -> str:
    """Escape a value for use inside a Lucene ``field:"..."`` phrase.

    ``scope_clause`` always quotes, and inside a quoted phrase Lucene treats every character
    literally except the backslash and the double quote -- so only those two are escaped.
    Escaping ``-``/``:``/parens here instead would put literal backslashes into the match.
    """
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


@dataclass(frozen=True)
class PivotPolicy:
    window: timedelta = timedelta(hours=1)
    #: Cap values per type so one busy incident cannot build a thousand-clause query.
    max_values_per_type: int = 25
    pivot_types: Tuple[EntityType, ...] = (EntityType.HOST, EntityType.IP, EntityType.USER)


def scope_clause(values_by_type: Mapping[EntityType, Iterable[str]], policy: PivotPolicy = PivotPolicy()) -> str:
    """A Lucene clause matching any of the given entity values, across every field that holds them.

    ``(agent_name:"WS-01" OR data_win_system_computer:"WS-01" OR ...) AND (data_win_eventdata_user:"jdoe" OR ...)``.
    Types are ANDed (the host *and* the user), values within a type ORed. Empty when nothing
    pivotable is present -- the caller then skips the follow-up rather than running it fleet-wide.
    """
    groups: List[str] = []
    for entity_type in policy.pivot_types:
        values = [v for v in dict.fromkeys(values_by_type.get(entity_type, ())) if v][: policy.max_values_per_type]
        fields = ENTITY_FIELDS.get(entity_type, ())
        if not values or not fields:
            continue
        terms = [f'{field}:"{escape_lucene(value)}"' for value in values for field in fields]
        groups.append("(" + " OR ".join(terms) + ")")
    return " AND ".join(groups)


def followup_query(rule_query: str, scope: str) -> str:
    """The rule's own query, confined to the scope: ``(<rule>) AND (<scope>)``."""
    rule_query = (rule_query or "").strip()
    if not scope:
        return rule_query
    if not rule_query or rule_query == "*":
        return scope
    return f"({rule_query}) AND ({scope})"


@dataclass(frozen=True)
class PivotWindow:
    start: datetime
    end: datetime

    def as_range(self, fmt: str = "yyyy-MM-dd HH:mm:ss.SSS") -> dict:
        """An OpenSearch ``range`` filter on ``timestamp`` with an explicit format.

        The explicit ``format`` matters: alert indices store timestamps in several formats,
        and without it a query against a mixed set fails to parse the bound (seen on real
        clusters). ``%`` strftime is deliberately not used -- these are Java date patterns.
        """
        return {
            "range": {
                "timestamp": {
                    "gte": self.start.strftime("%Y-%m-%d %H:%M:%S.000"),
                    "lte": self.end.strftime("%Y-%m-%d %H:%M:%S.999"),
                    "format": fmt,
                },
            },
        }


def pivot_window(first_seen: datetime, last_seen: datetime, policy: PivotPolicy = PivotPolicy()) -> PivotWindow:
    """The time window to hunt in: the incident's span, padded by ``policy.window`` each side."""
    return PivotWindow(first_seen - policy.window, last_seen + policy.window)
