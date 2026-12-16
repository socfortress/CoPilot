"""Each customer's Acronis collection cursor (`acronis_collection_cursor`)."""

from datetime import datetime
from typing import NamedTuple
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.acronis.models.collection import AcronisCollectionCursor


class Cursor(NamedTuple):
    """When the customer's last successful collection began, and when it was last deployed (naive
    UTC); either is None when there was none, or it predates the record."""

    read_until: Optional[datetime] = None
    deployed_at: Optional[datetime] = None


def _whole_seconds(when: datetime) -> datetime:
    # MySQL's DATETIME rounds to whole seconds, which could put a time after the moment it records.
    return when.replace(microsecond=0)


async def read_cursor(session: AsyncSession, customer_code: str) -> Cursor:
    row = await session.get(AcronisCollectionCursor, customer_code)
    return Cursor() if row is None else Cursor(row.read_until, row.deployed_at)


async def record_read_until(session: AsyncSession, customer_code: str, when: datetime) -> None:
    """Record that the customer's collection that began at `when` succeeded, and commit. Stored in
    whole seconds, rounded down; the customer's `deployed_at` is kept."""
    row = await session.get(AcronisCollectionCursor, customer_code)
    if row is None:
        session.add(AcronisCollectionCursor(customer_code=customer_code, read_until=_whole_seconds(when)))
    else:
        row.read_until = _whole_seconds(when)
    await session.commit()


async def start_over(session: AsyncSession, customer_code: str, deployed_at: datetime) -> None:
    """Replace the customer's cursor with one that says it was deployed at `deployed_at` and nothing
    was collected since, so its next collection reads the last day. The caller commits."""
    row = await session.get(AcronisCollectionCursor, customer_code)
    if row is None:
        session.add(AcronisCollectionCursor(customer_code=customer_code, deployed_at=_whole_seconds(deployed_at)))
    else:
        row.read_until = None
        row.deployed_at = _whole_seconds(deployed_at)
