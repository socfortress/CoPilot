"""Importing an asset list (#1430): one customer's agents described in a CSV, written as one edit.

- ``template`` gives the customer's agents with what is recorded on them now, tags and notes aside: the
  list to fill in, which can be sent to the customer, whose portal users see neither.
- ``preview`` reads a file and answers what it would change, and the rows it leaves out, by line.
- ``apply`` writes what the preview showed, all of it or nothing, with the bulk edit's audit rows.

The file is read by ``utils/asset_import.py``: an empty cell changes nothing, services and tags are only
added, and a level a rule gave, written back as it was, stays the rule's. Each agent is planned with its
own row by ``utils/bulk.py``, so an import does to an agent exactly what an edit asking the same would.

Tenancy: the customer is named in the request and checked by the route (``verify_customer_code_access``),
then here by its exact-case row. A row is matched only among that customer's agents.

The edit, in two steps (MySQL, REPEATABLE READ):

1. Every agent the list names is read as the review read it and must still read so (``rows_token``), in
   the request's first transaction. An agent the list leaves unchanged is never locked: a Talon response
   action can hold its host's row for minutes, and the import doesn't touch it.
2. The agents that change are locked (``all_or_nothing``: in id order, at most ``LOCK_WAIT_SECONDS``),
   read again, and must still be planned as the review planned them; then written with their audit rows.
"""

import re
from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from uuid import uuid4

from fastapi import HTTPException
from fastapi import Request
from fastapi import UploadFile
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.asset_import import ITEMS_SHOWN
from app.agents.asset_context.schema.asset_import import PROBLEMS_SHOWN
from app.agents.asset_context.schema.asset_import import VALUES_SHOWN
from app.agents.asset_context.schema.asset_import import ImportFieldReview
from app.agents.asset_context.schema.asset_import import ImportProblem
from app.agents.asset_context.schema.asset_import import ImportResponse
from app.agents.asset_context.schema.asset_import import ImportReview
from app.agents.asset_context.schema.bulk import MAX_AGENTS
from app.agents.asset_context.schema.bulk import ItemReview
from app.agents.asset_context.schema.bulk import ReplacedValue
from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.services.bulk import CHANGED
from app.agents.asset_context.services.bulk import LOWERED_SHOWN
from app.agents.asset_context.services.bulk import Found
from app.agents.asset_context.services.bulk import all_or_nothing
from app.agents.asset_context.services.bulk import lowered_agents
from app.agents.asset_context.services.bulk import read_agents
from app.agents.asset_context.services.bulk import rule_effects
from app.agents.asset_context.services.bulk import write_plans
from app.agents.asset_context.services.criticality import VIA_IMPORT
from app.agents.asset_context.services.criticality_rules import after_edit
from app.agents.asset_context.services.criticality_rules import apply_now
from app.agents.asset_context.utils import asset_import
from app.agents.asset_context.utils.asset_import import AssetList
from app.agents.asset_context.utils.asset_import import ListProblem
from app.agents.asset_context.utils.asset_import import Problem
from app.agents.asset_context.utils.asset_import import Row
from app.agents.asset_context.utils.bulk import CRITICALITY
from app.agents.asset_context.utils.bulk import FIELDS
from app.agents.asset_context.utils.bulk import REASONS
from app.agents.asset_context.utils.bulk import Plan
from app.agents.asset_context.utils.bulk import fold_tag
from app.agents.asset_context.utils.bulk import plan
from app.agents.asset_context.utils.bulk import rows_token
from app.agents.asset_context.utils.bulk import tag_text
from app.auth.models.users import User
from app.db.universal_models import Agents
from app.db.universal_models import Customers

#: The most agents one import changes: as many as one edit.
MAX_CHANGING = MAX_AGENTS
#: How an import's audit rows begin, before its id: ``Import 4f1c09ab72de of 3 agent(s): dc01``.
IMPORT_LABEL = "Import"
#: ``customers.customer_code``'s length.
CUSTOMER_CODE_MAX = 50

NO_CUSTOMER = "Customer not found"
TOO_MANY_CHANGING = f"This list changes more than {MAX_CHANGING:,} agents: split it"

_UNSAFE_IN_NAME = re.compile(r"[^A-Za-z0-9._-]")


@dataclass
class _Planned:
    """A list matched to the customer's agents and planned, agent by agent."""

    asset_list: AssetList
    #: Every row that names one agent, with the agent and its plan, in the agents' order.
    pairs: List[Tuple[Row, Found, Plan]] = field(default_factory=list)
    problems: List[Problem] = field(default_factory=list)
    #: What was read of the agents: their rules' levels, their context and tags.
    rules: bool = False
    context: bool = False

    @property
    def covered(self) -> List[Tuple[Row, Found, Plan]]:
        return [pair for pair in self.pairs if pair[2].problem is None]

    @property
    def changing(self) -> List[Tuple[Row, Found, Plan]]:
        return [pair for pair in self.covered if pair[2].changes]

    @property
    def token(self) -> str:
        return rows_token((row.changes, planned) for row, _agent, planned in self.pairs)


# ── reading ──────────────────────────────────────────────────────────────────────────────────────


async def read_upload(file: UploadFile) -> bytes:
    """The uploaded file, at most ``asset_import.MAX_BYTES``."""
    data = await file.read(asset_import.MAX_BYTES + 1)
    if len(data) > asset_import.MAX_BYTES:
        raise HTTPException(status_code=400, detail=asset_import.TOO_BIG)
    return data


async def _customer(customer_code: str, session: AsyncSession) -> str:
    """The customer's code, once its exact-case row is found (MySQL compares ignoring case)."""
    if len(customer_code) > CUSTOMER_CODE_MAX:
        raise HTTPException(status_code=404, detail=NO_CUSTOMER)
    codes = (await session.execute(select(Customers.customer_code).where(Customers.customer_code == customer_code))).scalars().all()
    if customer_code not in codes:
        raise HTTPException(status_code=404, detail=NO_CUSTOMER)
    return customer_code


async def _customer_agents(customer_code: str, session: AsyncSession) -> List[Found]:
    """The customer's agents, in id order."""
    query = select(Agents.id, Agents.agent_id, Agents.customer_code, Agents.hostname).where(Agents.customer_code == customer_code)
    rows = (await session.execute(query.order_by(Agents.id))).all()
    return [Found(*row) for row in rows if same_customer(row.customer_code, customer_code)]


def _read(data: bytes, only_missing: bool) -> AssetList:
    try:
        return asset_import.read_asset_list(data, only_missing=only_missing)
    except ListProblem as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


async def _plan(customer_code: str, data: bytes, only_missing: bool, session: AsyncSession) -> _Planned:
    """The list's rows matched to the customer's agents, and each agent's plan from its own row."""
    asset_list = _read(data, only_missing)
    matched, problems = asset_import.match_rows(asset_list.rows, await _customer_agents(customer_code, session))
    planned = _Planned(asset_list, problems=problems)
    # Read for every row alike, so the agents that change read the same under their locks.
    planned.rules = any(CRITICALITY in row.changes.fields for row, _agent in matched)
    planned.context = any(row.changes.needs_customer for row, _agent in matched)
    read = await read_agents([agent for _row, agent in matched], session, rules=planned.rules, context=planned.context)
    for (row, agent), held in zip(matched, read.held):
        planned.pairs.append((row, agent, plan(held, row.changes)))
    planned.problems += [
        Problem(row.line, row.hostname, unplanned.problem, REASONS[unplanned.problem])
        for row, _agent, unplanned in planned.pairs
        if unplanned.problem is not None
    ]
    planned.problems.sort(key=lambda problem: problem.line)
    if len(planned.changing) > MAX_CHANGING:
        raise HTTPException(status_code=400, detail=TOO_MANY_CHANGING)
    return planned


def _problems(planned: _Planned) -> List[ImportProblem]:
    return [ImportProblem(**vars(problem)) for problem in planned.problems[:PROBLEMS_SHOWN]]


# ── the template ─────────────────────────────────────────────────────────────────────────────────


async def template(customer_code: str, session: AsyncSession) -> Tuple[str, bytes]:
    """The template's file name and its bytes."""
    code = await _customer(customer_code, session)
    read = await read_agents(await _customer_agents(code, session), session, rules=False, context=True)
    return f"asset-list-{_UNSAFE_IN_NAME.sub('_', code)}.csv", asset_import.template(read.held)


# ── the review ───────────────────────────────────────────────────────────────────────────────────


async def preview(customer_code: str, data: bytes, only_missing: bool, session: AsyncSession) -> ImportReview:
    """What the list would do. Writes nothing and locks nothing."""
    code = await _customer(customer_code, session)
    planned = await _plan(code, data, only_missing, session)
    covered = [plans for _row, _agent, plans in planned.covered]
    followed = await after_edit(covered, session)
    lowered = lowered_agents(covered, followed)
    items = _item_reviews(planned)
    return ImportReview(
        customer_code=code,
        rows=len(planned.asset_list.rows),
        empty_rows=sum(not row.problem and not row.asks for row in planned.asset_list.rows),
        agents=len(covered),
        changing=len(planned.changing),
        columns=list(planned.asset_list.columns),
        ignored_columns=list(planned.asset_list.ignored),
        fields=[_field_review(name, planned) for name in FIELDS if name in planned.asset_list.columns],
        items=items[:ITEMS_SHOWN],
        items_total=len(items),
        lowered=lowered[:LOWERED_SHOWN],
        lowered_total=len(lowered),
        rules=rule_effects(followed.values()),
        problems=_problems(planned),
        problems_total=len(planned.problems),
        review=planned.token,
    )


def _field_review(name: str, planned: _Planned) -> ImportFieldReview:
    review = ImportFieldReview(field=name)
    values: Counter = Counter()
    replaced: Counter = Counter()
    for row, _agent, plans in planned.covered:
        if name not in row.changes.fields:
            continue
        current = getattr(plans.held, name)
        if name not in plans.fields:
            if row.changes.fields[name] == current:
                review.unchanged += 1
            else:
                review.kept += 1
            continue
        values[plans.fields[name]] += 1
        if name == CRITICALITY and plans.held.rule:
            review.from_rule += 1
        elif current:
            review.replaced += 1
            replaced[current] += 1
        else:
            review.filled += 1
    review.values = [ReplacedValue(value=value, agents=count) for value, count in values.most_common(VALUES_SHOWN)]
    review.replaced_values = [ReplacedValue(value=value, agents=count) for value, count in replaced.most_common(VALUES_SHOWN)]
    return review


def _item_reviews(planned: _Planned) -> List[ItemReview]:
    """Each service and tag the rows add: how many agents gain it, and how many have it already. The most
    gained first."""
    asked: Counter = Counter()
    gained: Counter = Counter()
    shown: Dict[Tuple[str, Tuple[str, ...]], str] = {}
    for row, _agent, plans in planned.covered:
        for name in row.changes.add_services:
            key = ("services", (name.casefold(),))
            asked[key] += 1
            shown.setdefault(key, name)
        for pair in row.changes.add_tags:
            key = ("tags", fold_tag(*pair))
            asked[key] += 1
            shown.setdefault(key, tag_text(pair))
        if plans.services is not None:
            before = {name.casefold() for name in plans.held.services}
            gained.update(("services", (name.casefold(),)) for name in plans.services if name.casefold() not in before)
        gained.update(("tags", fold_tag(*pair)) for pair in plans.add_tags)
    order = sorted(asked, key=lambda key: (-gained[key], -asked[key], key[0], shown[key].casefold()))
    return [
        ItemReview(field=key[0], action="add", value=shown[key], changed=gained[key], unchanged=asked[key] - gained[key]) for key in order
    ]


# ── the import ───────────────────────────────────────────────────────────────────────────────────


async def apply(
    customer_code: str,
    data: bytes,
    only_missing: bool,
    review: str,
    user: User,
    session: AsyncSession,
    request: Optional[Request] = None,
) -> ImportResponse:
    """Write what the review showed: all of it, or nothing."""
    code = await _customer(customer_code, session)
    planned = await _plan(code, data, only_missing, session)
    if planned.token != review:
        raise HTTPException(status_code=409, detail=CHANGED)
    changing = planned.changing
    await session.commit()  # ends the snapshot these reads were made in
    edit_id = uuid4().hex[:12]
    if changing:
        reviewed = rows_token((row.changes, plans) for row, _agent, plans in changing)
        adds_tags = any(row.changes.add_tags for row, _agent, _plans in changing)
        async with all_or_nothing(session, adds_tags=adds_tags):
            read = await read_agents(
                [agent for _row, agent, _plans in changing],
                session,
                rules=planned.rules,
                context=planned.context,
                lock=True,
            )
            replanned = [(row.changes, plan(held, row.changes)) for (row, _agent, _plans), held in zip(changing, read.held)]
            if rows_token(replanned) != reviewed:
                raise HTTPException(status_code=409, detail=CHANGED)
            plans = [plans for _changes, plans in replanned]
            await write_plans(plans, read, edit_id, user, request, session, via=VIA_IMPORT, label=IMPORT_LABEL)
        logger.info(f"Asset list import {edit_id} by {user.username}: {len(changing)} agent(s) changed")
        followed = [plans.held.row_id for _row, _agent, plans in changing if plans.rules_follow]
        if followed:
            await apply_now(followed, session)
    return ImportResponse(
        success=True,
        message=f"{len(changing)} agent(s) updated" if changing else "Nothing to change",
        updated=len(changing),
        problems=_problems(planned),
        problems_total=len(planned.problems),
        edit_id=edit_id if changing else None,
    )
