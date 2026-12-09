"""Keep a customer's open "Ask the SOC" questions open across a playbook comment (#1305 side effect).

The playbook write-backs post through the incidents comment *route handlers* (so the SLA recorder, the
audit row and the portal notification fire exactly as from the alert page). Those handlers end with
``mark_answered_by_comment``: any SOC user's comment marks every open customer question on that alert or
case answered. A run summary or a playbook comment is not an answer to the customer's question, so the
questions that were open before the post are put back to open afterwards.

Only rows this post could have moved are restored: open before it, now ``answered`` *via a comment by
this user*. A question answered in between by someone else (or by hand) is left as it is. Best-effort:
a failure is logged and never refuses the comment that was already posted.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator
from typing import List

from loguru import logger


async def open_question_ids(session, kind: str, target_id: int) -> List[int]:
    """Ids of the open customer questions filed on this alert (``kind="alert"``) or case."""
    try:
        from sqlalchemy import select

        from app.customer_portal.services.soc_request_answers import OPEN
        from app.db.universal_models import CustomerPortalSocRequest

        column = CustomerPortalSocRequest.case_id if kind == "case" else CustomerPortalSocRequest.alert_id
        rows = await session.execute(
            select(CustomerPortalSocRequest.id).where(column == target_id, CustomerPortalSocRequest.status == OPEN),
        )
        return [int(r) for r in rows.scalars().all()]
    except Exception as exc:  # noqa: BLE001 - a courtesy; never blocks the comment
        logger.warning(f"Could not read the open customer questions on {kind} {target_id}: {type(exc).__name__}")
        return []


async def reopen_questions(session, ids: List[int], username: str) -> int:
    """Put back to open the given questions that a comment by ``username`` just marked answered."""
    if not ids:
        return 0
    try:
        from sqlalchemy import update

        from app.customer_portal.services.soc_request_answers import ANSWERED
        from app.customer_portal.services.soc_request_answers import OPEN
        from app.customer_portal.services.soc_request_answers import VIA_COMMENT
        from app.db.universal_models import CustomerPortalSocRequest

        result = await session.execute(
            update(CustomerPortalSocRequest)
            .where(
                CustomerPortalSocRequest.id.in_(ids),
                CustomerPortalSocRequest.status == ANSWERED,
                CustomerPortalSocRequest.answered_via == VIA_COMMENT,
                CustomerPortalSocRequest.answered_by == username,
            )
            .values(status=OPEN, answered_at=None, answered_by=None, answered_via=None),
        )
        await session.commit()
        return int(result.rowcount or 0)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Could not keep {len(ids)} customer question(s) open after a playbook comment: {type(exc).__name__}")
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return 0


@asynccontextmanager
async def keep_customer_questions_open(session, kind: str, target_id: int, username: str) -> AsyncIterator[None]:
    """Wrap a playbook comment post: the customer questions open before it are still open after it."""
    ids = await open_question_ids(session, kind, target_id)
    try:
        yield
    finally:
        await reopen_questions(session, ids, username)
