"""An agent's asset context as the Customer Portal shows it (#1410): criticality, role, hosted
services, owner and business unit, read-only.

The SOC's own routes (``app/agents/asset_context``) are admin and analyst only and answer with notes
and tags, which are the SOC's. This is the portal's narrower projection, the auth-scope sidestep the
AI reports use: the agent is found as the SOC's routes find it (among the caller's customers' agents;
another customer's is the same 404 as a missing one), and the context counts only while it was
written for the agent's current customer.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import current_context
from app.agents.asset_context.services.asset_context import visible_agent
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.auth.models.users import User
from app.customer_portal.schema.agents import PortalAssetContext


async def portal_asset_context(agent_id: str, user: User, session: AsyncSession) -> PortalAssetContext:
    agent = await visible_agent(agent_id, user, session)
    row = await current_context(agent, session)
    return PortalAssetContext(
        agent_id=agent.agent_id,
        criticality=normalize_criticality(agent.criticality),
        role=row.role if row else None,
        services=list(row.services or []) if row else [],
        owner=row.owner if row else None,
        business_unit=row.business_unit if row else None,
    )
