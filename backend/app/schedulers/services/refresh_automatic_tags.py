"""Automatic tags, and the criticality rules that go by them (#1434), every 30 minutes and once at startup.

- Wazuh's inventory says what an agent runs (``automatic_tags.refresh``).
- External scans say which agents the internet reaches (#1468): each open port is matched to the agents that
  answer on it (``agent_matching.match_ports``), and those get their tag (``automatic_tags.set_exposed``).
- Then the rules (``criticality_rules.apply_rules``).

Each part writes the same answer however often it runs, so replicas are safe.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.automatic_tags import refresh
from app.agents.asset_context.services.automatic_tags import set_exposed
from app.agents.asset_context.services.criticality_rules import apply_rules
from app.attack_surface.services.agent_matching import match_ports
from app.attack_surface.services.agent_matching import read_exposed
from app.db.db_session import async_engine


async def refresh_automatic_tags() -> None:
    """One run. Never raises into APScheduler: what is left stays as it was, and the next run tries again. When
    the inventory can't be read, the rules aren't applied either. After some hours without a run, the Agents
    page says the agents weren't checked."""
    try:
        async with AsyncSession(async_engine) as session:
            done = await refresh(session)
            logger.info(
                f"Automatic tags: {done.agents} agent(s), {done.incomplete} not fully checked, {done.failed} left for the next run; "
                f"{done.added} tag(s) added, {done.removed} removed",
            )
            await _find_exposed(session)
            applied = await apply_rules(session)
            if applied.changed or applied.failed:
                logger.info(f"Criticality rules: {applied.changed} agent(s) changed level, {applied.failed} left for the next run")
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"Automatic tags and criticality rules: the run stopped: {type(e).__name__}: {e}")


async def _find_exposed(session: AsyncSession) -> None:
    """Which agents external scans reach. The rules are applied even when this fails."""
    try:
        matched = await match_ports(session)
        tagged = await set_exposed(await read_exposed(session), session)
    except Exception as e:  # noqa: BLE001 - the next run tries again
        await session.rollback()
        logger.error(f"Agents on open ports: the run stopped: {type(e).__name__}: {e}")
        return
    if matched.changed or matched.failed or any(tagged):
        logger.info(
            f"Agents on open ports: {matched.ports} port(s), {matched.changed} match(es) changed, "
            f"{matched.failed} asset(s) left for the next run; {tagged.added} agent(s) tagged as exposed, "
            f"{tagged.removed} no longer, {tagged.failed} left for the next run",
        )
