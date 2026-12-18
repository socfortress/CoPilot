"""What Customer Knowledge says that external scanning goes by (#1468): the customer's own domains and
public ranges, its Entra tenants and its time zone. Only approved facts that haven't expired count."""

from typing import List
from typing import Optional

from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.customer_knowledge.services.customer_knowledge import APPROVED
from app.db.universal_models import CustomerKnowledgeItem
from app.time_utils import now_utc
from app.time_utils import to_naive_utc

#: A fact's kind -> the seed's kind, and where its value is.
SEED_FACTS = {"own_domain": ("domain", "domain"), "public_range": ("range", "cidr")}


async def live_facts(session: AsyncSession, code: str, *kinds: str) -> List[CustomerKnowledgeItem]:
    query = (
        select(CustomerKnowledgeItem)
        .where(
            CustomerKnowledgeItem.customer_code == code,
            CustomerKnowledgeItem.kind.in_(kinds),
            CustomerKnowledgeItem.status == APPROVED,
            or_(CustomerKnowledgeItem.expires_at.is_(None), CustomerKnowledgeItem.expires_at > to_naive_utc(now_utc())),
        )
        .order_by(CustomerKnowledgeItem.kind, CustomerKnowledgeItem.id)
    )
    return list((await session.execute(query)).scalars().all())


async def time_zone(session: AsyncSession, code: str) -> Optional[str]:
    """The zone in the customer's business profile, of which it has at most one."""
    for fact in await live_facts(session, code, "business_profile"):
        return fact.value["time_zone"]
    return None
