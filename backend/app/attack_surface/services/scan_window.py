"""The scan host as Customer Knowledge knows it (#1468): one ``expected_activity`` fact for every customer that
is scanned, with the addresses the scans come from and when they run. An investigation of an alert that a
scan set off can then tell what it was.

CoPilot keeps the fact itself. It covers the window that is open now, or the next one, and what someone
started by hand outside them; it stays for a while after the end, for the alerts that come in late; and
it's gone once the customer isn't scanned any more. It needs the addresses the runner is known by on the
internet (``EASM_PUBLIC_ADDRESSES``), and without them there is none. A change someone makes to it is undone within
a minute, which its note says. It isn't audited: nobody decided anything.
"""

from datetime import datetime
from datetime import timedelta
from typing import Dict
from typing import List
from typing import Optional

from loguru import logger
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services.runner_client import RunnerClient
from app.attack_surface.services.runner_client import RunnerError
from app.attack_surface.services.settings import _switch_row
from app.attack_surface.services.settings import blocked_by
from app.attack_surface.utils import runs
from app.attack_surface.utils.windows import Window
from app.attack_surface.utils.windows import next_window
from app.attack_surface.utils.windows import open_window
from app.customer_knowledge.schema.customer_knowledge import KnowledgeItemBody
from app.customer_knowledge.services.customer_knowledge import APPROVED
from app.customer_knowledge.services.customer_knowledge import MAX_FACTS
from app.customer_knowledge.services.customer_knowledge import CheckedItem
from app.customer_knowledge.services.customer_knowledge import check_item
from app.db.universal_models import CustomerKnowledgeItem
from app.time_utils import as_utc

KIND = "expected_activity"
#: What tells CoPilot's own fact from the SOC's, and keeps a customer from having two.
SOURCE = "attack_surface"
KEY = "attack_surface:scan_window"
KEEPER = "external scanning"
NOTE = "CoPilot's external scans of this customer. CoPilot keeps this fact up to date itself, and undoes any change made here."
#: How long after a scan alerts about it may still come in.
AFTER = timedelta(hours=1)


async def keep_facts(session: AsyncSession, runner: RunnerClient, now: datetime) -> int:
    """Bring every customer's fact up to date. How many changed."""
    customers = {row.customer_code: row for row in (await session.execute(select(AttackSurfaceSettings))).scalars()}
    if not customers:
        return 0
    switch = await _switch_row(session)
    scanned = {code: row for code, row in customers.items() if not blocked_by(row, switch)}
    query = select(CustomerKnowledgeItem).where(
        CustomerKnowledgeItem.customer_code.in_(list(customers)),
        CustomerKnowledgeItem.kind == KIND,
        CustomerKnowledgeItem.source == SOURCE,
    )
    facts = {fact.customer_code: fact for fact in (await session.execute(query)).scalars()}
    started = await _started_by_hand(session) if scanned else {}
    await session.commit()
    session.expunge_all()
    if not scanned and not facts:
        return 0
    try:
        addresses = (await runner.health()).public_addresses if scanned else []
    except RunnerError:
        # Its addresses aren't known now: what is stored stays, but for the customers that aren't scanned.
        customers, addresses = {code: row for code, row in customers.items() if code not in scanned}, []
    changed = 0
    for code in customers:
        try:
            wanted = _wanted(scanned[code], addresses, started.get(code), facts.get(code), now) if code in scanned and addresses else None
            changed += await _keep(session, code, facts.get(code), wanted, now)
        except Exception as e:  # noqa: BLE001 - the other customers' facts are kept, and this one again in a minute
            logger.error(f"Attack surface: a customer's scan window couldn't be noted in Customer Knowledge ({type(e).__name__})")
            await session.rollback()
    return changed


async def _started_by_hand(session: AsyncSession) -> Dict[str, Window]:
    """From when to when the runs under way may take that no window starts. By customer."""
    deadline = AttackSurfaceScan.request[("plan", "deadline")].label("deadline")
    active = select(AttackSurfaceScan.run_id, deadline).where(
        AttackSurfaceScan.status.in_(runs.ACTIVE),
        AttackSurfaceScan.trigger_type != runs.SCHEDULE,
    )
    ends = {row.run_id: datetime.fromisoformat(row.deadline) for row in (await session.execute(active)).all() if row.deadline}
    if not ends:
        return {}
    began = select(AttackSurfaceScan.customer_code, AttackSurfaceScan.run_id, func.min(AttackSurfaceScan.queued_at).label("began")).where(
        AttackSurfaceScan.run_id.in_(list(ends)),
    )
    found: Dict[str, List[Window]] = {}
    for row in (await session.execute(began.group_by(AttackSurfaceScan.customer_code, AttackSurfaceScan.run_id))).all():
        found.setdefault(row.customer_code, []).append(Window(row.began, ends[row.run_id]))
    return {code: _together(windows) for code, windows in found.items()}


def _together(windows: List[Window]) -> Window:
    return Window(min(window.start for window in windows), max(window.end for window in windows))


def _wanted(
    settings: AttackSurfaceSettings,
    addresses: List[str],
    started: Optional[Window],
    fact: Optional[CustomerKnowledgeItem],
    now: datetime,
) -> Optional[CheckedItem]:
    """The fact as it should be, or None when this customer isn't scanned at any time."""
    kinds = runs.window_kinds(settings)
    open_now = [window for window in (open_window(settings.windows, kind, now) for kind in kinds) if window]
    if open_now or started:
        when = _together([*open_now, *([started] if started else [])])
        starts, ends = when.start, when.end + AFTER
    elif fact is not None and fact.expires_at is not None and fact.expires_at > now >= _starts(fact):
        starts, ends = _starts(fact), fact.expires_at
    else:
        coming = min((window for window in (next_window(settings.windows, kind, now) for kind in kinds) if window), default=None)
        if coming is None:
            return None
        starts, ends = coming.start, coming.end + AFTER
    value = {"what": "scanner", "source_cidrs": addresses, "starts_at": as_utc(starts)}
    return check_item(KnowledgeItemBody(kind=KIND, value=value, note=NOTE, expires_at=as_utc(ends)), as_utc(now), fact)


def _starts(fact: CustomerKnowledgeItem) -> datetime:
    return datetime.fromisoformat(fact.value["starts_at"]).replace(tzinfo=None)


async def _keep(
    session: AsyncSession,
    code: str,
    fact: Optional[CustomerKnowledgeItem],
    wanted: Optional[CheckedItem],
    now: datetime,
) -> bool:
    """Write the fact if it isn't as it should be. Whether anything was written."""
    if fact is None:
        return wanted is not None and await _add(session, code, wanted, now)
    if wanted is not None and (fact.value, fact.note, fact.expires_at) == (wanted.value, wanted.note, wanted.expires_at):
        return False
    query = select(CustomerKnowledgeItem).where(CustomerKnowledgeItem.id == fact.id, CustomerKnowledgeItem.source == SOURCE)
    row = (await session.execute(query.with_for_update())).scalar_one_or_none()
    if row is None:
        await session.rollback()
        return False  # someone deleted it: the next minute adds it again
    if wanted is None:
        await session.delete(row)
    else:
        row.value, row.note, row.expires_at, row.natural_key = wanted.value, wanted.note, wanted.expires_at, KEY
        row.version += 1
        row.updated_at, row.updated_by_user_id, row.updated_by_username = now, None, KEEPER
    await session.commit()
    return True


async def _add(session: AsyncSession, code: str, wanted: CheckedItem, now: datetime) -> bool:
    count = select(func.count()).select_from(CustomerKnowledgeItem).where(CustomerKnowledgeItem.customer_code == code)
    if (await session.execute(count)).scalar_one() >= MAX_FACTS:
        await session.commit()
        return False
    session.add(
        CustomerKnowledgeItem(
            customer_code=code,
            branch=wanted.branch,
            kind=wanted.kind,
            value=wanted.value,
            note=wanted.note,
            status=APPROVED,
            source=SOURCE,
            natural_key=KEY,
            expires_at=wanted.expires_at,
            created_at=now,
            updated_at=now,
            updated_by_username=KEEPER,
        ),
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()  # another backend was faster, or the customer is being deleted
        return False
    return True
