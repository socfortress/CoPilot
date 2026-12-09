"""Request and response shapes for the criticality rules (#1434), under ``/api/criticality_rules``: the rules,
the review that shows what a change would do, and the change itself.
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

from app.agents.asset_context.schema.asset_context import AssetTag
from app.agents.asset_context.schema.asset_context import AssetTagBody
from app.agents.asset_context.schema.asset_context import CriticalityLevel
from app.agents.asset_context.utils import text
from app.agents.asset_context.utils.bulk import fold_tag
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.agents.asset_context.utils.criticality_rules import ALL

RULE_NAME_MAX = 64
#: The most tags, and customers, one rule names.
MAX_TAGS = 20
MAX_CUSTOMERS = 500

NO_NAME = "a rule needs a name"
BAD_LEVEL = "must be Low, Medium, High or Critical"
NO_TAGS = "choose at least one tag"
TOO_MANY_TAGS = f"at most {MAX_TAGS} tags"
NO_CUSTOMERS = "choose at least one customer"

CustomerScope = Literal["all", "only", "except"]


class RuleBody(BaseModel):
    """The whole rule: a save replaces it."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., description=f"Shown on the agents it sets (at most {RULE_NAME_MAX} characters)")
    level: CriticalityLevel
    tags: List[AssetTagBody] = Field(
        ...,
        description=f"The agent has to have one of them, automatic or added by a person (at most {MAX_TAGS}). Without a value, any value counts",
    )
    servers_only: bool = Field(False, description="Leave out workstations: Windows without Server in its name, and macOS")
    listening_only: bool = Field(
        False,
        description="An automatic tag counts only when its software answers other machines. Tags people add always count",
    )
    customer_scope: CustomerScope = Field("all", description="Every customer's agents, or only, or all but, those of customer_codes")
    customer_codes: List[str] = Field(default_factory=list, max_length=MAX_CUSTOMERS)
    enabled: bool

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, value: Any) -> str:
        name = text.one_line(value, RULE_NAME_MAX)
        if name is None:
            raise ValueError(NO_NAME)
        return name

    @field_validator("level", mode="before")
    @classmethod
    def _level(cls, value: Any) -> str:
        level = normalize_criticality(value)
        if level is None:
            raise ValueError(BAD_LEVEL)
        return level

    @field_validator("tags")
    @classmethod
    def _each_tag_once(cls, tags: List[AssetTagBody]) -> List[AssetTagBody]:
        kept = {}
        for tag in tags:
            kept.setdefault(fold_tag(tag.key, tag.value or ""), tag)
        if not kept:
            raise ValueError(NO_TAGS)
        if len(kept) > MAX_TAGS:
            raise ValueError(TOO_MANY_TAGS)
        return list(kept.values())

    @model_validator(mode="after")
    def _customers(self) -> "RuleBody":
        if self.customer_scope == ALL:
            self.customer_codes = []
        elif not self.customer_codes:
            raise ValueError(NO_CUSTOMERS)
        return self


class RulePreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: Optional[int] = Field(None, description="The rule to change or delete; null for a new one")
    version: Optional[int] = Field(None, description="That rule's `version` as you read it. A 409 means someone changed it since")
    rule: Optional[RuleBody] = Field(None, description="The rule as it would be; null to delete it")

    @model_validator(mode="after")
    def _something(self) -> "RulePreviewBody":
        if self.rule_id is None and self.rule is None:
            raise ValueError("name a rule, or send a new one")
        if self.rule_id is not None and self.version is None:
            raise ValueError("send the rule's version too")
        return self


class RuleSaveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: RuleBody
    review: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="The preview's `review`. A 409 means the rules or one of the agents changed since: preview again",
    )


class RuleOut(BaseModel):
    id: int
    name: str
    level: CriticalityLevel
    tags: List[AssetTag]
    servers_only: bool
    listening_only: bool
    customer_scope: CustomerScope
    customer_codes: List[str]
    enabled: bool
    version: int
    updated_at: Optional[str] = None
    updated_by: Optional[str] = Field(None, description="Null for a rule that came with CoPilot and nobody has changed")
    matching: int = Field(..., description="Agents it matches, switched on or not")
    setting: int = Field(..., description="Agents whose level it gives now. The others were set by hand, or another rule counts")


class RulesResponse(BaseModel):
    success: bool
    message: str
    rules: List[RuleOut]
    automatic_tags: List[AssetTag] = Field(..., description="Every automatic tag there is, on an agent or not")


class ReviewedAgent(BaseModel):
    agent_id: str
    hostname: str
    customer_code: Optional[str] = None
    criticality: Optional[CriticalityLevel] = Field(None, description="The level it has now")


class RuleReviewGroup(BaseModel):
    """Agents the same thing would happen to."""

    by_hand: bool = Field(False, description="Set by hand, so they keep the level they have")
    criticality: Optional[CriticalityLevel] = Field(None, description="The level now; null for Not set, and for levels set by hand")
    rule: Optional[str] = Field(None, description="The rule that gave it")
    new_criticality: Optional[CriticalityLevel] = Field(None, description="The level after; the same when nothing changes")
    new_rule: Optional[str] = None
    agents: int
    shown: List[ReviewedAgent] = Field(..., description="The first 50 by host name")


class RuleReview(BaseModel):
    matching: int = Field(..., description="Agents the rule matches, switched on or not")
    changing: int = Field(..., description="Agents whose level would change")
    groups: List[RuleReviewGroup] = Field(..., description="Those that would change first, then the rest, then those set by hand")
    alerts_up: int = Field(..., description="Alerts that aren't closed and would get a higher priority")
    alerts_down: int = Field(..., description="Alerts that aren't closed and would get a lower priority")
    review: str = Field(..., description="Send it back to make exactly this change")


class RulePreviewResponse(BaseModel):
    success: bool
    message: str
    review: RuleReview


class RuleChangeResponse(BaseModel):
    success: bool
    message: str
    rule_id: int
    changed: int = Field(..., description="Agents whose level changed")
