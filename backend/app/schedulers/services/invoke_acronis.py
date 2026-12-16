import math
from datetime import datetime
from datetime import timedelta
from typing import Optional

from loguru import logger
from sqlalchemy import and_
from sqlalchemy import select

from app.db.db_session import get_db_session
from app.integrations.acronis.services.collection_cursor import Cursor
from app.integrations.acronis.services.collection_cursor import read_cursor
from app.integrations.acronis.services.collection_cursor import record_read_until
from app.integrations.models.customer_integration_settings import CustomerIntegrations
from app.integrations.modules.routes.acronis import collect_acronis_for_customer
from app.integrations.modules.schema.acronis import InvokeAcronisRequest
from app.integrations.modules.schema.acronis import InvokeAcronisResponse
from app.integrations.modules.services.acronis import collection_lock
from app.integrations.modules.services.acronis import collection_running

OVERLAP = timedelta(minutes=5)
MAX_WINDOW = timedelta(days=1)


def utcnow() -> datetime:
    return datetime.utcnow()


def collection_time_range(cursor: Optional[datetime], now: datetime) -> str:
    """How far back a customer's collection reads: from when its last successful one began, with an
    overlap, at most a day. No cursor (nothing collected yet, or the first collection failed) reads
    the last day; the module skips what the customer's index already holds.

    The cursor is the customer's own, so neither the length of a run nor the other customers
    matter, and it moves only when a collection succeeds, so a failed one is read again.
    """
    window = MAX_WINDOW if cursor is None else min(max(now - cursor, timedelta(0)) + OVERLAP, MAX_WINDOW)
    return f"-{math.ceil(window.total_seconds() / 60)}m"


def missed(cursor: Cursor, now: datetime) -> Optional[timedelta]:
    """How long a customer went without a successful collection, when its read cannot reach back to
    where the last one began with the whole overlap, or, never collected since it was deployed, to
    the Deploy: events from before the last day may not have been collected. None otherwise, and for
    a customer with neither time (deployed before the Deploy was recorded).
    """
    since = cursor.read_until or cursor.deployed_at
    if since is None or now - since + OVERLAP <= MAX_WINDOW:
        return None
    return now - since


def _duration(delta: timedelta) -> str:
    hours, minutes = divmod(int(delta.total_seconds() // 60), 60)
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


async def invoke_acronis_integration_collect() -> InvokeAcronisResponse:
    """
    Collect the Acronis EDR incidents and alerts of every customer with a deployed integration.

    Raises:
        RuntimeError: if collection failed for any customer, or a customer went so long without
            one that events may have been missed, so the run is recorded as failed (`last_success`
            is stamped centrally only when the job returns).
    """
    logger.info("Invoking Acronis integration collection.")
    failures = []
    late = []  # collected, but possibly not back to where the last collection began
    succeeded = 0
    skipped = 0

    async with get_db_session() as session:
        stmt = (
            select(CustomerIntegrations)
            .where(
                and_(
                    CustomerIntegrations.integration_service_name == "Acronis",
                    CustomerIntegrations.deployed == True,  # noqa: E712
                ),
            )
            .order_by(CustomerIntegrations.customer_code)
        )
        result = await session.execute(stmt)
        customer_codes = [row.customer_code for row in result.scalars()]

        for customer_code in customer_codes:
            # A customer being collected or just collected (by an analyst, another run of this job, or
            # a collection CoPilot stopped waiting for that the module may still be shipping) is left to
            # the next run, which reads from the same cursor: started now, this one could read what the
            # other shipped before the index holds it, and ship it again.
            if collection_running(customer_code):
                logger.info(f"Acronis customer {customer_code} is being collected or was just collected; left to the next run")
                skipped += 1
                continue
            async with collection_lock(customer_code):
                began = utcnow()
                try:
                    cursor = await read_cursor(session, customer_code)
                    response = await collect_acronis_for_customer(
                        InvokeAcronisRequest(
                            customer_code=customer_code,
                            integration_name="Acronis",
                            time_range=collection_time_range(cursor.read_until, now=began),
                        ),
                        session,
                    )
                except Exception as e:  # noqa: BLE001
                    # The run's message goes to the Scheduler, where analysts read it: the exception's own
                    # text (a database error's carries SQL) stays in the log.
                    await session.rollback()
                    logger.error(f"Acronis collection raised for customer {customer_code} ({type(e).__name__}): {e}")
                    failures.append(f"{customer_code}: the collection could not run ({type(e).__name__}); the reason is in the log")
                    continue

                if response is None or not response.success:
                    # The collection answers success=False on any error, a database one included: the
                    # shared session must be usable for the next customer.
                    await session.rollback()
                    message = response.message if response is not None else "no response"
                    logger.error(f"Acronis collection failed for customer {customer_code}: {message}")
                    failures.append(f"{customer_code}: {message}")
                    continue

                try:
                    await record_read_until(session, customer_code, began)
                except Exception as e:  # noqa: BLE001
                    # The events were shipped; the next run reads again from the old cursor and skips them.
                    await session.rollback()
                    logger.error(f"Could not record customer {customer_code}'s Acronis cursor ({type(e).__name__})")
                    failures.append(f"{customer_code}: collected, but the collection cursor could not be recorded")
                    continue
                succeeded += 1

                gone = missed(cursor, now=began)
                if gone is not None:
                    logger.warning(
                        f"Acronis customer {customer_code}: no successful collection for {_duration(gone)}; read the last 24 hours",
                    )
                    late.append(
                        f"{customer_code}: no successful collection for {_duration(gone)}, and one collection reads at most the "
                        "last 24 hours, so events from before them may not have been collected",
                    )

    problems = []
    if failures:
        problems.append(f"Acronis collection failed for {len(failures)} of {len(customer_codes)} customer(s): " + "; ".join(failures))
    if late:
        # Collected, so the next run reads as usual; the run fails once so the loss is seen.
        problems.append(
            f"Acronis collection may have missed events for {len(late)} of {len(customer_codes)} customer(s): " + "; ".join(late),
        )
    if problems:
        raise RuntimeError(". ".join(problem.rstrip(".") for problem in problems))

    message = f"Acronis integration invoked for {succeeded} customer(s)"
    if skipped:
        message += f"; {skipped} skipped, being collected or just collected"
    return InvokeAcronisResponse(success=True, message=message + ".")
