"""Whether a seed looks like the customer's (#1468). Hints for an admin: none blocks a seed, or a scan.

Two kinds, kept apart. What outside services answered is stored on the seed (``AttackSurfaceSeed.hints``)
and asked for again only on request: ``registration`` for a range, ``entra_tenant_id`` for a domain. A key
that is there with no value means "asked, and there is none". What CoPilot can tell by itself is worked
out for every answer, so it is never out of date: how a domain's tenant compares with the tenants Customer
Knowledge records, whether the fact or WAF a seed came from is still there, and whether another customer
declares some of the same addresses or names.

**That last one never says whose, and only a caller who sees every customer is told.** For anyone else it
would be a way to find out what other customers declare.
"""

import ipaddress
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from loguru import logger
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.schema.attack_surface import SeedHints
from app.attack_surface.schema.attack_surface import SeedOut
from app.attack_surface.services import lookups
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.knowledge import SEED_FACTS
from app.attack_surface.services.knowledge import live_facts
from app.attack_surface.utils import addresses
from app.attack_surface.utils import names
from app.auth.models.users import User
from app.db.db_session import AsyncSessionLocal
from app.db.universal_models import CustomerWafInstance
from app.middleware.customer_access import customer_access_handler
from app.time_utils import as_utc

#: Lookups in a row that may fail before the rest of an import goes without: the services are out of reach.
MAX_FAILURES = 3

#: A session for work after the response (the unit tests replace it).
new_session = AsyncSessionLocal


async def look_up(kind: str, value: str) -> Dict[str, Any]:
    """What outside services say about a seed, or {} for a single name, which nothing is asked about.
    Raises ``LookupFailed``."""
    if kind == "range":
        return {"registration": await lookups.registration(value)}
    if kind == "domain":
        return {"entra_tenant_id": await lookups.entra_tenant(value)}
    return {}


async def refresh(session: AsyncSession, seed: AttackSurfaceSeed) -> bool:
    """Ask about a seed again and store what is answered. False when nobody did: an earlier answer stays.
    No database connection is held while it waits."""
    await session.commit()
    try:
        found = await look_up(seed.kind, seed.value) if lookups.lookups_enabled() else {}
    except lookups.LookupFailed as e:
        logger.warning(f"Attack surface: looking up seed {seed.id} failed: {e}")
        return False
    if found:
        # By id, not through the object: a seed deleted meanwhile is left alone.
        answered = update(AttackSurfaceSeed).where(AttackSurfaceSeed.id == seed.id).values(hints=found, hints_checked_at=naive_now())
        await session.execute(answered)
        await session.commit()
    return True


async def refresh_later(seed_ids: Sequence[int]) -> None:
    """The hints of seeds just imported, after the response and one at a time: registries limit how
    often one address may ask."""
    failures = 0
    async with new_session() as session:
        for seed_id in seed_ids:
            seed = await session.get(AttackSurfaceSeed, seed_id)
            if seed is None:
                continue
            failures = 0 if await refresh(session, seed) else failures + 1
            if failures == MAX_FAILURES:
                logger.warning(f"Attack surface: {MAX_FAILURES} lookups in a row failed; the other imported seeds have no hints yet")
                return


def _claims(seeds: Sequence[Tuple[str, str]]) -> Tuple[list, list]:
    """``(kind, value)`` pairs as networks and as names, each name with whether it covers what is under it."""
    networks = [ipaddress.ip_network(value) for kind, value in seeds if kind == "range"]
    return networks, [(value, kind == "domain") for kind, value in seeds if kind != "range"]


async def claimed_elsewhere(session: AsyncSession, code: str, seeds: Sequence[Tuple[str, str]]) -> Dict[Tuple[str, str], bool]:
    """For each ``(kind, value)``, whether another customer declares some of the same addresses or names."""
    query = select(AttackSurfaceSeed.kind, AttackSurfaceSeed.value).where(AttackSurfaceSeed.customer_code != code)
    other_networks, other_names = _claims([tuple(row) for row in (await session.execute(query)).all()])
    networks, own_names = _claims(seeds)
    ranges = [seed for seed in seeds if seed[0] == "range"]
    rest = [seed for seed in seeds if seed[0] != "range"]
    return dict(zip(ranges, addresses.overlapping(networks, other_networks))) | dict(zip(rest, names.overlapping(own_names, other_names)))


def _entra(stored: Dict[str, Any], tenants: Sequence[str]) -> Optional[str]:
    if "entra_tenant_id" not in stored:
        return None
    tenant = stored["entra_tenant_id"]
    if tenant is None:
        return "no_tenant"
    if not tenants:
        return "not_recorded"
    return "match" if tenant in tenants else "differs"


async def describe(session: AsyncSession, code: str, seeds: Sequence[AttackSurfaceSeed], user: User) -> List[SeedOut]:
    """Stored seeds as this caller sees them."""
    facts = await live_facts(session, code, "identity_tenant", *SEED_FACTS)
    tenants = [fact.value["tenant_id"] for fact in facts if fact.kind == "identity_tenant" and fact.value["provider"] == "entra"]
    named = {(str(fact.id), fact.value[SEED_FACTS[fact.kind][1]]) for fact in facts if fact.kind in SEED_FACTS}
    wafs = (await session.execute(select(CustomerWafInstance.id).where(CustomerWafInstance.customer_code == code))).scalars().all()
    waf_ids = {str(waf_id) for waf_id in wafs}
    everyone = "*" in await customer_access_handler.get_user_accessible_customers(user, session)
    claimed = await claimed_elsewhere(session, code, [(seed.kind, seed.value) for seed in seeds]) if everyone else {}

    def gone(seed: AttackSurfaceSeed) -> bool:
        if seed.source == "knowledge":
            return (seed.source_ref, seed.value) not in named
        return seed.source == "waf" and (seed.source_ref or "").partition(":")[0] not in waf_ids

    described = []
    for seed in seeds:
        stored = seed.hints or {}
        described.append(
            SeedOut(
                **seed.model_dump(include={"id", "kind", "value", "family", "source", "source_ref", "note", "created_by_username"}),
                source_gone=gone(seed),
                created_at=as_utc(seed.created_at),
                hints=SeedHints(
                    checked_at=as_utc(seed.hints_checked_at),
                    registration=stored.get("registration"),
                    entra_tenant_id=stored.get("entra_tenant_id"),
                    entra=_entra(stored, tenants),
                    claimed_elsewhere=claimed.get((seed.kind, seed.value)),
                ),
            ),
        )
    return described
