"""Waiting for row locks for a few seconds instead of MySQL's 50.

For a request that locks rows another change may hold for minutes: a Talon response action keeps its
host's ``agents`` rows locked while Velociraptor runs (``talon_action_execution``, which has its own copy
of this, left as it is).
"""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from loguru import logger
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

#: MySQL's and MariaDB's "lock wait timeout exceeded" and "deadlock found".
_LOCK_ERRORS = (1205, 1213)


def is_lock_conflict(error: DBAPIError) -> bool:
    """Whether a statement failed because another transaction holds the rows."""
    arguments = getattr(error.orig, "args", None) or (None,)
    return arguments[0] in _LOCK_ERRORS


async def can_skip_locked(session: AsyncSession) -> bool:
    """Whether the database can leave out the rows that another transaction has locked, instead of waiting for them. MySQL
    learned it in 8.0.1, together with ``FOR SHARE``, which SQLAlchemy looks for. MariaDB, which has it from 10.6, counts as
    one that can't."""
    return getattr((await session.connection()).dialect, "use_mysql_for_share", False)


@asynccontextmanager
async def lock_wait(session: AsyncSession, seconds: int) -> AsyncIterator[None]:
    """The block's statements wait at most ``seconds`` for a row lock. Commit or roll back after the
    block, not inside it: both hand the connection back to the pool, where the setting must never
    follow. If it can't be put back, the connection is dropped, and the transaction with it.

    Another database (the tests' SQLite) has no such setting."""
    connection = await session.connection()
    if connection.dialect.name != "mysql":
        yield
        return
    await session.execute(text(f"SET SESSION innodb_lock_wait_timeout = {int(seconds)}"))
    try:
        yield
    finally:
        try:
            await session.execute(text("SET SESSION innodb_lock_wait_timeout = DEFAULT"))
        except Exception as e:  # noqa: BLE001 - never return the connection with our setting
            logger.error(f"Resetting the lock wait failed ({type(e).__name__}); dropping the connection")
            await connection.invalidate()
