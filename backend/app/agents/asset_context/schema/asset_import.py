"""Response shapes for importing an asset list (#1430), under ``/api/agents/asset-context/import``: the
review of a file, before anything is written, and the import itself. The file is read by
``utils/asset_import.py``; its rows are matched and planned by ``services/asset_import.py``.
"""

from typing import List
from typing import Literal
from typing import Optional

from pydantic import BaseModel
from pydantic import Field

from app.agents.asset_context.schema.bulk import ItemReview
from app.agents.asset_context.schema.bulk import LoweredAgent
from app.agents.asset_context.schema.bulk import ReplacedValue
from app.agents.asset_context.schema.bulk import RuleEffect

#: The most problems, services and tags, and values per field a review lists.
PROBLEMS_SHOWN = 500
ITEMS_SHOWN = 50
VALUES_SHOWN = 20

ProblemReason = Literal[
    "no_hostname",
    "bad_value",
    "extra_cells",
    "not_found",
    "ambiguous",
    "duplicate",
    "too_many_services",
    "too_many_tags",
]


class ImportProblem(BaseModel):
    """A row left out, and why."""

    line: int = Field(..., description="The row's line in the file, the column names being line 1")
    hostname: Optional[str] = Field(None, description="As the row writes it, control and invisible characters dropped")
    reason: ProblemReason
    message: str


class ImportFieldReview(BaseModel):
    """What one column does, on the agents whose row fills it. The five counts add up to those agents."""

    field: Literal["criticality", "role", "owner", "business_unit"]
    filled: int = Field(0, description="Agents that have none now and get the row's")
    replaced: int = Field(0, description="Agents whose value is replaced by the row's")
    unchanged: int = Field(0, description="Agents that already read as their row does, a level a rule gave included: it stays the rule's")
    kept: int = Field(0, description="Agents that keep their own value (only_missing)")
    from_rule: int = Field(
        0,
        description="Agents whose criticality a rule gave (#1434) and whose row asks another level: it becomes theirs, set by hand",
    )
    values: List[ReplacedValue] = Field(default_factory=list, description="The values the rows set, the most common first")
    replaced_values: List[ReplacedValue] = Field(default_factory=list, description="The values replaced, the most common first")


class ImportReview(BaseModel):
    customer_code: str
    rows: int = Field(..., description="The rows read, blank lines aside")
    empty_rows: int = Field(0, description="Rows that set nothing")
    agents: int = Field(..., description="The agents the rows name, the rows left out aside")
    changing: int = Field(..., description="How many of them change")
    columns: List[str] = Field(default_factory=list, description="The columns read")
    ignored_columns: List[str] = Field(default_factory=list, description="What the first line names that isn't a column: left alone")
    fields: List[ImportFieldReview] = Field(default_factory=list)
    items: List[ItemReview] = Field(default_factory=list, description="The services and tags added, the most common first")
    items_total: int = 0
    lowered: List[LoweredAgent] = Field(default_factory=list, description="The first 50, the most critical first")
    lowered_total: int = 0
    rules: List[RuleEffect] = Field(default_factory=list)
    problems: List[ImportProblem] = Field(default_factory=list, description=f"The first {PROBLEMS_SHOWN}, by line")
    problems_total: int = 0
    review: str = Field(..., description="Send it back with the same file to import exactly this")


class ImportPreviewResponse(BaseModel):
    success: bool
    message: str
    review: ImportReview


class ImportResponse(BaseModel):
    success: bool
    message: str
    updated: int = Field(..., description="Agents that changed")
    problems: List[ImportProblem] = Field(default_factory=list, description=f"The rows left out, the first {PROBLEMS_SHOWN}")
    problems_total: int = 0
    edit_id: Optional[str] = Field(None, description="In the details of each audit row of this import; null when nothing changed")
