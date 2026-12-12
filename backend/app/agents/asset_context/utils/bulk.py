"""What one edit of many agents changes (#1430). Pure: no FastAPI, no database.

``plan`` turns what an agent holds and what is asked for into what changes on it, or into the reason the
agent is left out. ``services/bulk.py`` reads the agents, shows the plans as a review, and writes exactly
them: ``review_token`` stands for what was reviewed, so an edit of agents that changed since is refused.

Each agent is planned on its own, with its own ``Changes``: one edit gives every agent the same ones, an
imported asset list (``utils/asset_import.py``) each agent its own row's, and ``rows_token`` stands for those.
"""

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from app.agents.asset_context.utils import text

#: A tag as a key and a value ('' for a plain label).
TagPair = Tuple[str, str]

CRITICALITY = "criticality"
#: What an edit sets or clears. Hosted services and tags are added and removed instead.
FIELDS: Tuple[str, ...] = (CRITICALITY, "role", "owner", "business_unit")

NOT_FOUND = "not_found"
AMBIGUOUS = "ambiguous"
NO_CUSTOMER = "no_customer"
TOO_MANY_SERVICES = "too_many_services"
TOO_MANY_TAGS = "too_many_tags"

#: Why an agent is left out, as the review says it.
REASONS: Dict[str, str] = {
    NOT_FOUND: "Agent not found",
    AMBIGUOUS: "Several of your agents answer to this: name the customer and the host name",
    NO_CUSTOMER: "No customer yet: only its criticality can be set",
    TOO_MANY_SERVICES: f"Would hold more than {text.SERVICES_MAX} services",
    TOO_MANY_TAGS: f"Would hold more than {text.TAGS_MAX} tags",
}


@dataclass(frozen=True)
class HeldTag:
    id: int
    key: str
    value: str


@dataclass(frozen=True)
class Held:
    """An agent as stored. Context and tags written for a previous customer are never in here."""

    row_id: int
    agent_id: str
    hostname: str
    customer_code: Optional[str]
    criticality: Optional[str] = None
    critical_asset: bool = False
    #: The rule that gave it its criticality (#1434).
    rule: Optional[str] = None
    role: Optional[str] = None
    owner: Optional[str] = None
    business_unit: Optional[str] = None
    services: Tuple[str, ...] = ()
    tags: Tuple[HeldTag, ...] = ()


@dataclass(frozen=True)
class Changes:
    """What is asked for. ``fields`` names only the fields to set (to a value) or to clear (None)."""

    fields: Dict[str, Optional[str]] = field(default_factory=dict)
    add_services: Tuple[str, ...] = ()
    remove_services: Tuple[str, ...] = ()
    add_tags: Tuple[TagPair, ...] = ()
    remove_tags: Tuple[TagPair, ...] = ()
    #: Keep the criticality, role, owner and business unit an agent already has.
    only_missing: bool = False
    #: A level a rule gave stays the rule's when it is asked for again: only another level is set by hand. An
    #: asset list sent back as its template wrote it (#1430's import) changes nothing. In the edit dialog,
    #: choosing a level is a person's choice, the rule's own included.
    keep_rule_level: bool = False

    @property
    def customer_texts(self) -> bool:
        """Whether it touches what the customer's portal users read, beside the criticality."""
        return bool(self.add_services or self.remove_services or set(self.fields) - {CRITICALITY})

    @property
    def needs_customer(self) -> bool:
        """Whether it touches what is recorded per customer: everything but the criticality."""
        return self.customer_texts or bool(self.add_tags or self.remove_tags)


@dataclass(frozen=True)
class Plan:
    """What changes on one agent."""

    held: Held
    #: The new value of each field that changes.
    fields: Dict[str, Optional[str]] = field(default_factory=dict)
    #: The new list of services, when it changes.
    services: Optional[Tuple[str, ...]] = None
    add_tags: Tuple[TagPair, ...] = ()
    remove_tags: Tuple[HeldTag, ...] = ()
    #: Why the agent is left out: then nothing on it changes.
    problem: Optional[str] = None

    @property
    def context_changes(self) -> bool:
        return self.services is not None or bool(set(self.fields) - {CRITICALITY})

    @property
    def tags_change(self) -> bool:
        return bool(self.add_tags or self.remove_tags)

    @property
    def changes(self) -> bool:
        return bool(self.fields) or self.services is not None or self.tags_change

    @property
    def rules_follow(self) -> bool:
        """Whether it can alter what the criticality rules say of the agent (#1434)."""
        return self.tags_change or (CRITICALITY in self.fields and self.fields[CRITICALITY] is None)


def tag_text(pair: TagPair) -> str:
    """``env=prod``, or ``PCI`` for a plain label."""
    key, value = pair
    return f"{key}={value}" if value else key


def fold_tag(key: str, value: str) -> TagPair:
    """Tags are told apart ignoring case."""
    return key.casefold(), (value or "").casefold()


def _unaccented(value: str) -> str:
    if value.isascii():
        return value.casefold()
    return "".join(ch for ch in unicodedata.normalize("NFKD", value) if not unicodedata.combining(ch)).casefold()


def _clash_key(key: str, value: str) -> TagPair:
    """What two tags must differ in to be on one agent: MySQL's usual collations ignore accents too, so
    the table's unique key reads ``site=Zürich`` as ``site=Zurich``."""
    return _unaccented(key), _unaccented(value)


def _planned_services(held: Held, changes: Changes) -> Optional[Tuple[str, ...]]:
    """The agent's services after the edit, or None when they stay. A service it already has keeps its
    spelling."""
    gone = {name.casefold() for name in changes.remove_services}
    kept = [name for name in held.services if name.casefold() not in gone]
    known = {name.casefold() for name in kept}
    after = tuple(kept + [name for name in changes.add_services if name.casefold() not in known])
    return after if after != held.services else None


def _planned_tags(held: Held, changes: Changes) -> Tuple[Tuple[TagPair, ...], Tuple[HeldTag, ...]]:
    """The tags the agent gains and the ones it loses."""
    gone = {fold_tag(*pair) for pair in changes.remove_tags}
    removed = tuple(tag for tag in held.tags if fold_tag(tag.key, tag.value) in gone)
    present = {_clash_key(tag.key, tag.value) for tag in held.tags if tag not in removed}
    added = []
    for pair in changes.add_tags:
        if _clash_key(*pair) not in present:
            present.add(_clash_key(*pair))
            added.append(pair)
    return tuple(added), removed


def plan(held: Held, changes: Changes) -> Plan:
    """What ``changes`` does to the agent."""
    if changes.needs_customer and not held.customer_code:
        return Plan(held, problem=NO_CUSTOMER)
    fields = {}
    for name, value in changes.fields.items():
        current = getattr(held, name)
        if name == CRITICALITY and held.rule and not changes.keep_rule_level:
            # A rule's level set by hand is a change, the same level included. Clearing it isn't: Not set hands
            # an agent to the rules.
            same = value is None
        else:
            same = value == current
        if same or (changes.only_missing and current):
            continue
        fields[name] = value
    services = _planned_services(held, changes)
    if services is not None and len(services) > text.SERVICES_MAX:
        return Plan(held, problem=TOO_MANY_SERVICES)
    add_tags, remove_tags = _planned_tags(held, changes)
    if add_tags and len(held.tags) - len(remove_tags) + len(add_tags) > text.TAGS_MAX:
        return Plan(held, problem=TOO_MANY_TAGS)
    return Plan(held, fields=fields, services=services, add_tags=add_tags, remove_tags=remove_tags)


def _asked(changes: Changes) -> List[Any]:
    return [
        sorted(changes.fields.items()),
        [changes.add_services, changes.remove_services, changes.add_tags, changes.remove_tags],
        changes.only_missing,
    ]


def _held(agent: Held) -> List[Any]:
    return [
        agent.row_id,
        agent.agent_id,
        agent.hostname,
        agent.customer_code,
        agent.rule,
        *(getattr(agent, name) for name in FIELDS),
        agent.services,
        sorted((tag.key, tag.value) for tag in agent.tags),
    ]


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def review_token(changes: Changes, plans: Iterable[Plan]) -> str:
    """Stands for what was reviewed: the changes asked for, the agents and what each of them held.

    The bulk form of a context's ``expected_version``. It guards against a stale review, not against the
    caller, who may ask for any change they like."""
    held = [_held(agent) for agent in sorted((planned.held for planned in plans), key=lambda agent: agent.row_id)]
    return _digest([_asked(changes), held])


def rows_token(planned: Iterable[Tuple[Changes, Plan]]) -> str:
    """``review_token`` for an imported asset list (#1430), where each agent has its own row: every agent the
    list covers, what it held and what its row asks of it."""
    by_agent = sorted(planned, key=lambda pair: pair[1].held.row_id)
    return _digest([[_held(plan.held), _asked(changes)] for changes, plan in by_agent])
