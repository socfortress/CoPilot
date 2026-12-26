"""What the attack surface services share (#1468): whose setup it is, who may change it, how a row is
locked, how a change is audited and what time it is."""

import asyncio
from datetime import datetime
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import Iterable
from typing import Optional

from fastapi import Depends
from fastapi import HTTPException
from fastapi import Request
from sqlalchemy import bindparam
from sqlalchemy import delete
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models.audit import AuditAction
from app.audit.services.audit import _client_ip
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.db.db_session import get_db
from app.db.lock_wait import is_lock_conflict
from app.db.universal_models import Customers
from app.time_utils import now_utc

ADMIN_ONLY = "Only an admin may change external scanning"
#: Who the audit log names for what CoPilot does by itself.
SYSTEM = "system"
#: Rows of a long list gone through before the event loop gets a turn.
ROWS_PER_TURN = 2000


def naive_now() -> datetime:
    """The time as the columns hold it: naive UTC, in the whole seconds MySQL keeps."""
    return now_utc().replace(tzinfo=None, microsecond=0)


async def in_turns(rows: Iterable[Any]) -> AsyncIterator[Any]:
    """The rows of a long list, with a turn for the event loop every so many."""
    for number, row in enumerate(rows, start=1):
        yield row
        if number % ROWS_PER_TURN == 0:
            await asyncio.sleep(0)


async def require_admin(current_user: User = Depends(AuthHandler().get_current_user)) -> None:
    """By the user's role in the database: a token issued before a demotion still carries ``admin``."""
    if current_user.role_id != RoleEnum.admin:
        raise HTTPException(status_code=403, detail=ADMIN_ONLY)


async def stored_customer_code(customer_code: str, session: AsyncSession = Depends(get_db)) -> str:
    """The path's customer as stored, or a 404: MySQL compares codes without regard to case."""
    query = select(Customers.customer_code).where(Customers.customer_code == customer_code)
    found = (await session.execute(query)).scalars().first()
    if found is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return found


async def lock_one(session: AsyncSession, model: Any, *where: Any) -> Optional[Any]:
    """The row as it is now, locked until the transaction ends, or None. It is looked up without a lock
    first: on MySQL, locking a row that doesn't exist takes the gap it would go in, and two first saves
    would deadlock on their inserts."""
    row_id = (await session.execute(select(model.id).where(*where))).scalar_one_or_none()
    if row_id is None:
        return None
    return (await session.execute(select(model).where(model.id == row_id).with_for_update())).scalar_one_or_none()


def joined_as_written(query: Any, by: Optional[Dict[Any, str]] = None) -> Any:
    """For a query over large tables: MySQL joins them in the order in which it names them, so each has to go with one before
    it. ``by``: the index by which it finds the rows of some of them.

    Left to choose, it can take a table that a job has just filled for an empty one. Then it compares each row of two others
    with each other, or reads all of the table for each row before it: minutes instead of a second."""
    query = query.prefix_with("STRAIGHT_JOIN", dialect="mysql")
    for table, index in (by or {}).items():
        query = query.with_hint(table, f"FORCE INDEX ({index})", "mysql")
    return query


def locked_by_id(query: Any, model: Any, ids: Iterable[int], *, read: bool = False, skip_locked: bool = False) -> Any:
    """``query`` narrowed to the rows with these ids, which it locks: only those, and in the order of their ids, as every
    transaction here does. ``read``: shared. ``skip_locked``: without those that another transaction has. MySQL reads a table
    another way when that looks cheaper, as it does for a small one. It then locks rows that nobody asked for, in an order of
    its own, and two transactions wait for each other."""
    rows = query.where(model.id.in_(sorted(ids))).order_by(model.id)
    return rows.with_hint(model, "FORCE INDEX (PRIMARY)", "mysql").with_for_update(read=read, skip_locked=skip_locked)


async def delete_by_id(session: AsyncSession, model: Any, ids: Iterable[int]) -> None:
    """Delete the rows with these ids, each by itself: for a list, MySQL may go through all of a small table and lock it."""
    rows, table = [{"its_id": row_id} for row_id in sorted(ids)], model.__table__
    if rows:
        await (await session.connection()).execute(delete(table).where(table.c.id == bindparam("its_id")), rows)


async def flush_or_conflict(session: AsyncSession, conflict: str) -> None:
    """Write what is pending. When another request wrote the same meanwhile, or is deleting the customer,
    it is a 409 with this text."""
    try:
        await session.flush()
    except DBAPIError as e:
        await session.rollback()
        if isinstance(e, IntegrityError) or is_lock_conflict(e):
            raise HTTPException(status_code=409, detail=conflict) from None
        raise


def audit_event(
    action: AuditAction,
    user: Optional[User],
    request: Optional[Request],
    customer_code: Optional[str],
    entity_type: str,
    entity_id: Any,
    old: Optional[Dict[str, Any]] = None,
    new: Optional[Dict[str, Any]] = None,
    details: Optional[str] = None,
) -> Dict[str, Any]:
    """A row for ``add_audit_events``, which writes it in the change's own transaction. Without a ``user``,
    CoPilot did it by itself."""
    return {
        "action": action,
        "actor_user_id": user.id if user else None,
        "actor_username": user.username if user else SYSTEM,
        "customer_code": customer_code,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "old_value": old,
        "new_value": new,
        "source_ip": _client_ip(request),
        "details": details,
    }
