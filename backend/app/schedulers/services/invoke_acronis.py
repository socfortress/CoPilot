import math
from datetime import datetime
from datetime import timedelta
from typing import Optional

from loguru import logger
from sqlalchemy import and_
from sqlalchemy import select

from app.db.db_session import get_db_session
from app.integrations.models.customer_integration_settings import CustomerIntegrations
from app.integrations.modules.routes.acronis import collect_acronis_for_customer
from app.integrations.modules.schema.acronis import InvokeAcronisRequest
from app.integrations.modules.schema.acronis import InvokeAcronisResponse
from app.schedulers.utils.universal import get_scheduled_job_metadata

JOB_ID = "invoke_acronis_integration_collect"
OVERLAP = timedelta(minutes=5)
MAX_WINDOW = timedelta(days=1)


def utcnow() -> datetime:
    return datetime.utcnow()


def collection_time_range(last_success: Optional[datetime], now: datetime) -> str:
    """How far back a run reads: since the last successful run, with an overlap, at most a day.

    `last_success` moves only when a run returns, so a failed run widens the next window instead
    of leaving a gap; the module skips what the customer's index already holds.
    """
    window = MAX_WINDOW if last_success is None else min(max(now - last_success, timedelta(0)) + OVERLAP, MAX_WINDOW)
    return f"-{math.ceil(window.total_seconds() / 60)}m"


async def invoke_acronis_integration_collect() -> InvokeAcronisResponse:
    """
    Collect the Acronis EDR incidents and alerts of every customer with a deployed integration.

    Raises:
        RuntimeError: if collection failed for any customer, so the run is recorded as failed
            (`last_success` is stamped centrally only when the job returns).
    """
    logger.info("Invoking Acronis integration collection.")
    failures = []
    succeeded = 0

    async with get_db_session() as session:
        stmt = select(CustomerIntegrations).where(
            and_(
                CustomerIntegrations.integration_service_name == "Acronis",
                CustomerIntegrations.deployed == True,  # noqa: E712
            ),
        )
        result = await session.execute(stmt)
        customer_codes = [row.customer_code for row in result.scalars()]

        job_metadata = await get_scheduled_job_metadata(JOB_ID)
        if job_metadata is None:
            raise RuntimeError(f"No scheduled_job_metadata row for '{JOB_ID}'; cannot determine the collection window.")
        time_range = collection_time_range(job_metadata.last_success, now=utcnow())

        for customer_code in customer_codes:
            try:
                response = await collect_acronis_for_customer(
                    InvokeAcronisRequest(customer_code=customer_code, integration_name="Acronis", time_range=time_range),
                    session,
                )
            except Exception as e:  # noqa: BLE001
                logger.error(f"Acronis collection raised for customer {customer_code}: {e}")
                failures.append(f"{customer_code}: {e}")
                continue

            if response is None or not response.success:
                message = response.message if response is not None else "no response"
                logger.error(f"Acronis collection failed for customer {customer_code}: {message}")
                failures.append(f"{customer_code}: {message}")
            else:
                succeeded += 1

    if failures:
        raise RuntimeError(
            f"Acronis collection failed for {len(failures)} of {len(customer_codes)} customer(s): " + "; ".join(failures),
        )

    return InvokeAcronisResponse(success=True, message=f"Acronis integration invoked for {succeeded} customer(s).")
