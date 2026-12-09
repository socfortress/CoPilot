"""Which criticality the rules give an agent (#1434). Pure: no FastAPI, no database.

A rule gives its level to every agent with one of its tags, automatic or added by a person. When several
rules match, the highest level counts, and between equals the oldest rule. A level set by hand always stays:
the rules decide only for an agent that is Not set, or whose level a rule gave it.

``services/criticality_rules.py`` reads the rules and the agents, and shows what a change would do before it
is made. ``review_token`` stands for what was shown, so a change that would do something else is refused.
"""

import hashlib
import json
import sys
from dataclasses import dataclass
from functools import cached_property
from functools import lru_cache
from typing import Any
from typing import FrozenSet
from typing import Iterable
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.agents.asset_context.utils.bulk import TagPair
from app.agents.asset_context.utils.bulk import fold_tag
from app.agents.asset_context.utils.criticality import criticality_rank

#: Whose agents a rule covers: every customer's, or only, or all but, the ones it names.
ALL, ONLY, EXCEPT = "all", "only", "except"
#: The id of a rule that isn't stored yet: the newest.
NEW = sys.maxsize


class HeldTag(NamedTuple):
    """A tag on an agent, case-folded."""

    key: str
    value: str
    automatic: bool = False
    #: Whether the software answers other machines. Nothing says so for a tag a person added: it counts.
    on_network: bool = True


@dataclass(frozen=True)
class Rule:
    id: int
    name: str
    level: str
    #: Without a value, the tag counts whatever its value.
    tags: Tuple[TagPair, ...]
    servers_only: bool = False
    listening_only: bool = False
    customer_scope: str = ALL
    customer_codes: Tuple[str, ...] = ()
    enabled: bool = False
    version: int = 1

    @cached_property
    def _wanted(self) -> FrozenSet[TagPair]:
        return frozenset(fold_tag(*pair) for pair in self.tags)

    @cached_property
    def _customers(self) -> FrozenSet[str]:
        return frozenset(code.casefold() for code in self.customer_codes)

    def matches(self, agent: "Agent") -> bool:
        """Whether the agent is one of the rule's, switched on or not."""
        if self.customer_scope != ALL and ((agent.customer_code or "").casefold() in self._customers) != (self.customer_scope == ONLY):
            return False
        if self.servers_only and is_workstation(agent.os):
            return False
        return any(
            (tag.on_network or not self.listening_only) and ((tag.key, "") in self._wanted or (tag.key, tag.value) in self._wanted)
            for tag in agent.tags
        )


@dataclass(frozen=True)
class Agent:
    row_id: int
    agent_id: str
    hostname: str
    customer_code: Optional[str]
    os: str
    level: Optional[str]
    critical_asset: bool
    #: The rule that gave it its level. None when it is Not set, or was set by hand.
    rule_id: Optional[int] = None
    tags: Tuple[HeldTag, ...] = ()
    #: Whether a rule's level is stored for it, an outdated one included.
    stored: bool = False

    @property
    def by_hand(self) -> bool:
        return self.level is not None and self.rule_id is None


@dataclass(frozen=True)
class Outcome:
    """What the rules make of an agent they decide for."""

    agent: Agent
    rule: Optional[Rule]

    @property
    def level(self) -> Optional[str]:
        return self.rule.level if self.rule else None

    @property
    def new_level(self) -> bool:
        return self.level != self.agent.level

    @property
    def changes(self) -> bool:
        """Whether there is anything to write: another rule can give the same level."""
        return self.new_level or (self.rule.id if self.rule else None) != self.agent.rule_id

    @property
    def key(self) -> Tuple[Any, ...]:
        """What is written, and on what."""
        agent = self.agent
        return agent.row_id, agent.customer_code, agent.level, agent.rule_id, self.level, self.rule.id if self.rule else None


@lru_cache(maxsize=4096)
def is_workstation(os: str) -> bool:
    """Windows without "Server" in its name, and macOS. Anything else counts as a server, Linux included:
    nothing says what a Linux machine is used for."""
    name = os.casefold()
    return ("windows" in name and "server" not in name) or name.startswith(("mac", "darwin"))


def outcomes(rules: Sequence[Rule], agents: Iterable[Agent]) -> Iterable[Outcome]:
    """What the rules that are switched on make of each agent they decide for."""
    # The highest level first, and the oldest rule among equals: the first that matches counts.
    ranked = sorted((rule for rule in rules if rule.enabled), key=lambda rule: (-criticality_rank(rule.level), rule.id))
    for agent in agents:
        if not agent.by_hand:
            yield Outcome(agent, next((rule for rule in ranked if rule.matches(agent)), None))


def review_token(asked: Any, changing: Iterable[Outcome]) -> str:
    """Stands for what was reviewed: the change asked for, and what it does to which agents. It guards
    against a stale review, not against the caller, who may ask for any change they like."""
    return hashlib.sha256(json.dumps([asked, sorted(outcome.key for outcome in changing)]).encode()).hexdigest()
