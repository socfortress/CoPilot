"""Request and response shapes for editing many agents at once (#1430), under
``/api/agents/asset-context/bulk``: the changes, the review that shows them before anything is written,
and the edit itself.

A field left out of ``changes`` stays as it is on each agent, and null clears it. A blank text is refused
rather than read as "clear": on 2,000 agents that has to be meant.
"""

from typing import Any
from typing import List
from typing import Literal
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator
from pydantic import model_validator

from app.agents.asset_context.schema.asset_context import BAD_LEVEL
from app.agents.asset_context.schema.asset_context import AssetTagBody
from app.agents.asset_context.schema.asset_context import CriticalityLevel
from app.agents.asset_context.utils import text
from app.agents.asset_context.utils.bulk import FIELDS
from app.agents.asset_context.utils.bulk import Changes
from app.agents.asset_context.utils.bulk import fold_tag
from app.agents.asset_context.utils.criticality import normalize_criticality

#: The most agents one edit takes.
MAX_AGENTS = 2000
#: The most services, or tags, one edit adds or removes.
MAX_ITEMS = 10

BLANK = "write a value, or null to clear it"
NOT_A_LIST = "must be a list"
TOO_MANY_ITEMS = f"at most {MAX_ITEMS} at a time"
BOTH_WAYS = "the same value can't be both added and removed"
NOTHING_ASKED = "choose at least one change"


class AgentToEdit(BaseModel):
    """One agent. An agent id is unique per Wazuh manager only (#1414): the customer and the host name
    say which agent is meant, and they only narrow what the caller may see."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(..., min_length=1, max_length=256)
    customer_code: Optional[str] = Field(None, max_length=50)
    hostname: Optional[str] = Field(None, max_length=256)


class ServicesChange(BaseModel):
    """Hosted services to add and to remove. An agent's other services stay."""

    model_config = ConfigDict(extra="forbid")

    add: List[str] = Field(default_factory=list, description=f"At most {MAX_ITEMS}")
    remove: List[str] = Field(default_factory=list, description=f"At most {MAX_ITEMS}")

    @field_validator("add", "remove", mode="before")
    @classmethod
    def _names(cls, value: Any) -> List[str]:
        if not isinstance(value, list):
            raise ValueError(NOT_A_LIST)
        names = text.service_list(value)
        if len(names) > MAX_ITEMS:
            raise ValueError(TOO_MANY_ITEMS)
        return names

    @model_validator(mode="after")
    def _one_way(self) -> "ServicesChange":
        if {name.casefold() for name in self.add} & {name.casefold() for name in self.remove}:
            raise ValueError(BOTH_WAYS)
        return self


class TagsChange(BaseModel):
    """Tags to add and to remove, each a label or a key and a value. An agent's other tags stay, and
    removing ``env=test`` leaves ``env=prod``."""

    model_config = ConfigDict(extra="forbid")

    add: List[AssetTagBody] = Field(default_factory=list, description=f"At most {MAX_ITEMS}")
    remove: List[AssetTagBody] = Field(default_factory=list, description=f"At most {MAX_ITEMS}")

    @field_validator("add", "remove")
    @classmethod
    def _each_once(cls, tags: List[AssetTagBody]) -> List[AssetTagBody]:
        kept = {}
        for tag in tags:
            kept.setdefault(fold_tag(tag.key, tag.value or ""), tag)
        if len(kept) > MAX_ITEMS:
            raise ValueError(TOO_MANY_ITEMS)
        return list(kept.values())

    @model_validator(mode="after")
    def _one_way(self) -> "TagsChange":
        added, removed = ({fold_tag(tag.key, tag.value or "") for tag in tags} for tags in (self.add, self.remove))
        if added & removed:
            raise ValueError(BOTH_WAYS)
        return self


class AssetChanges(BaseModel):
    """What to change on every agent. Notes aren't here: they are about one machine."""

    model_config = ConfigDict(extra="forbid")

    criticality: Optional[CriticalityLevel] = Field(None, description="Low, Medium, High or Critical; null for Not set")
    role: Optional[str] = Field(None, description=f"At most {text.ROLE_MAX} characters; null clears it")
    owner: Optional[str] = Field(None, description=f"At most {text.NAME_MAX} characters; null clears it")
    business_unit: Optional[str] = Field(None, description=f"At most {text.NAME_MAX} characters; null clears it")
    services: ServicesChange = Field(default_factory=ServicesChange)
    tags: TagsChange = Field(default_factory=TagsChange)

    @field_validator("criticality", mode="before")
    @classmethod
    def _level(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        level = normalize_criticality(value)
        if level is None:
            raise ValueError(BAD_LEVEL)
        return level

    @field_validator("role", mode="before")
    @classmethod
    def _role(cls, value: Any) -> Optional[str]:
        return _set_or_clear(value, text.ROLE_MAX)

    @field_validator("owner", "business_unit", mode="before")
    @classmethod
    def _name(cls, value: Any) -> Optional[str]:
        return _set_or_clear(value, text.NAME_MAX)

    @model_validator(mode="after")
    def _something(self) -> "AssetChanges":
        lists = (self.services.add, self.services.remove, self.tags.add, self.tags.remove)
        if not self.model_fields_set & set(FIELDS) and not any(lists):
            raise ValueError(NOTHING_ASKED)
        return self

    def asked(self, only_missing: bool) -> Changes:
        return Changes(
            fields={name: getattr(self, name) for name in FIELDS if name in self.model_fields_set},
            add_services=tuple(self.services.add),
            remove_services=tuple(self.services.remove),
            add_tags=tuple((tag.key, tag.value or "") for tag in self.tags.add),
            remove_tags=tuple((tag.key, tag.value or "") for tag in self.tags.remove),
            only_missing=only_missing,
        )


def _set_or_clear(value: Any, limit: int) -> Optional[str]:
    if value is None:
        return None
    line = text.one_line(value, limit)
    if line is None:
        raise ValueError(BLANK)
    return line


class BulkPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agents: List[AgentToEdit] = Field(..., min_length=1, max_length=MAX_AGENTS)
    changes: AssetChanges
    only_missing: bool = Field(False, description="Keep the criticality, role, owner and business unit an agent already has")


class BulkEditBody(BulkPreviewBody):
    review: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="The preview's `review`. A 409 means one of these agents changed since: preview again",
    )


class CustomerCount(BaseModel):
    customer_code: Optional[str] = None
    agents: int


class ReplacedValue(BaseModel):
    value: str
    agents: int


class FieldReview(BaseModel):
    """What setting or clearing one field does. The five counts add up to the review's ``agents``."""

    field: Literal["criticality", "role", "owner", "business_unit"]
    value: Optional[str] = Field(None, description="What it is set to; null when it is cleared")
    filled: int = Field(0, description="Agents that have none now and get it")
    replaced: int = Field(0, description="Agents whose value is replaced or cleared")
    unchanged: int = Field(0, description="Agents that already read that way")
    kept: int = Field(0, description="Agents that keep their own value (only_missing)")
    by_rule: int = Field(
        0,
        description=(
            "Agents whose criticality a rule gave (#1434). Set to the same level, they keep it as set by hand. Cleared, they keep it "
            "as the rule's: Not set hands an agent to the rules"
        ),
    )
    replaced_values: List[ReplacedValue] = Field(default_factory=list, description="The values replaced, the most common first")


class ItemReview(BaseModel):
    """What adding or removing one service or tag does."""

    field: Literal["services", "tags"]
    action: Literal["add", "remove"]
    value: str = Field(..., description="The service, or the tag as key or key=value")
    changed: int = Field(0, description="Agents that gain or lose it")
    unchanged: int = Field(0, description="Agents that already have it, or don't have it to lose")


class LoweredAgent(BaseModel):
    """An agent that leaves Critical or High for a lower level, so its alerts lose priority at once."""

    agent_id: str
    hostname: str
    customer_code: Optional[str] = None
    criticality: CriticalityLevel = Field(..., description="The level it has now")


class LeftOutAgent(BaseModel):
    """An agent the edit doesn't touch, as the request named it, and why."""

    agent_id: str
    hostname: Optional[str] = None
    customer_code: Optional[str] = None
    reason: Literal["not_found", "ambiguous", "no_customer", "too_many_services", "too_many_tags"]
    message: str


class RuleEffect(BaseModel):
    """What the criticality rules do right after the edit (#1434), to the agents whose tags it changes or that it
    puts back to Not set."""

    criticality: Optional[CriticalityLevel] = Field(None, description="The level they get; null when they go back to Not set")
    rule: Optional[str] = Field(None, description="The rule that gives it")
    agents: int


class BulkReview(BaseModel):
    agents: int = Field(..., description="Agents the edit covers, the ones left out aside")
    changing: int = Field(..., description="How many of them change")
    customers: List[CustomerCount] = Field(default_factory=list)
    fields: List[FieldReview] = Field(default_factory=list)
    items: List[ItemReview] = Field(default_factory=list)
    lowered: List[LoweredAgent] = Field(default_factory=list, description="The first 50, the most critical first")
    lowered_total: int = 0
    rules: List[RuleEffect] = Field(default_factory=list)
    left_out: List[LeftOutAgent] = Field(default_factory=list)
    review: str = Field(..., description="Send it back to apply exactly this")


class BulkPreviewResponse(BaseModel):
    success: bool
    message: str
    review: BulkReview


class BulkEditResponse(BaseModel):
    success: bool
    message: str
    updated: int = Field(..., description="Agents that changed")
    left_out: List[LeftOutAgent] = Field(default_factory=list)
    edit_id: Optional[str] = Field(None, description="In the details of each audit row of this edit; null when nothing changed")
