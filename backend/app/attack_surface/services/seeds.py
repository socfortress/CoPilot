"""The domains, names and ranges declared as a customer's (#1468). They are its scan scope, so only an
admin adds or removes one, and every change is audited in its own transaction, which also brings the scope
of the assets found so far in line (``scope.follow_seeds``).

A seed is typed in or imported. An import takes what Customer Knowledge (an own domain, a public range)
and the customer's WAFs (the sites they serve) already say is the customer's. The browser only names the
items and the values it was shown: CoPilot reads each source again, and adds an item only while its
source still says that value.

Outside services are asked about a seed when it is saved (``hints.refresh``), and no seed waits for
their answer to exist: it is committed first.
"""

import asyncio
import ipaddress
from typing import Any
from typing import Dict
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.utils.text import reported
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.schema.attack_surface import SEED_CHECKS
from app.attack_surface.schema.attack_surface import TEXT_MAX
from app.attack_surface.schema.attack_surface import VALUE_MAX
from app.attack_surface.schema.attack_surface import ImportResult
from app.attack_surface.schema.attack_surface import SeedCreate
from app.attack_surface.schema.attack_surface import SeedImport
from app.attack_surface.schema.attack_surface import SeedOut
from app.attack_surface.schema.attack_surface import Suggestion
from app.attack_surface.schema.attack_surface import UnreadWaf
from app.attack_surface.services import hints
from app.attack_surface.services.common import audit_event
from app.attack_surface.services.common import flush_or_conflict
from app.attack_surface.services.common import lock_one
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.knowledge import SEED_FACTS
from app.attack_surface.services.knowledge import live_facts
from app.attack_surface.services.lookups import lookups_enabled
from app.attack_surface.services.scope import follow_seeds
from app.audit.models.audit import AuditAction
from app.audit.services.audit import add_audit_events
from app.auth.models.users import User
from app.customer_waf.services.crypto import WafTokenCryptoError
from app.customer_waf.services.customer_waf import fetch_sites
from app.customer_waf.services.customer_waf import list_instances
from app.customer_waf.utils.universal import WafRequestError

MAX_SEEDS = 500
#: The longest a customer's WAF may take to list its sites.
WAF_SECONDS = 20

DUPLICATE = "this customer already has this one"
CHANGED = "this customer's seeds changed meanwhile: look at the list and try again"
TOO_MANY = f"this customer has {MAX_SEEDS} seeds, the most it can have: remove some first"
LOOKUPS_OFF = "this CoPilot asks no outside service about seeds (ATTACK_SURFACE_LOOKUPS_ENABLED)"
NO_ANSWER = "the registry or Microsoft didn't answer: try again later"
NOT_NAMED = "its source doesn't say this any more: look at the list again"
WAF_UNREAD = "its WAF couldn't be read: try again later"
#: In the audit row, which names no other customer.
CLAIMED_ELSEWHERE = "another customer declares some of the same addresses or names"


async def _rows(session: AsyncSession, code: str) -> List[AttackSurfaceSeed]:
    query = select(AttackSurfaceSeed).where(AttackSurfaceSeed.customer_code == code)
    return list((await session.execute(query.order_by(AttackSurfaceSeed.kind, AttackSurfaceSeed.value))).scalars().all())


async def _seed(session: AsyncSession, code: str, seed_id: int) -> AttackSurfaceSeed:
    """By id and customer, locked: another customer's seed is the same 404 as one that doesn't exist, or
    that another request has just removed."""
    seed = await lock_one(session, AttackSurfaceSeed, AttackSurfaceSeed.id == seed_id, AttackSurfaceSeed.customer_code == code)
    if seed is None:
        raise HTTPException(status_code=404, detail="Seed not found")
    return seed


async def list_seeds(session: AsyncSession, code: str, user: User) -> List[SeedOut]:
    return await hints.describe(session, code, await _rows(session, code), user)


def _audited(seed: AttackSurfaceSeed) -> Dict[str, Any]:
    return seed.model_dump(include={"kind", "value", "source", "source_ref", "note"})


async def _add(session: AsyncSession, code: str, seeds: Sequence[AttackSurfaceSeed], user: User, request: Optional[Request]) -> None:
    """Store new seeds and their audit rows together, or none of them."""
    now = naive_now()
    for seed in seeds:
        seed.customer_code = code
        seed.family = ipaddress.ip_network(seed.value).version if seed.kind == "range" else None
        seed.created_at = now
        seed.created_by_username = user.username
    claimed = await hints.claimed_elsewhere(session, code, [(seed.kind, seed.value) for seed in seeds])
    session.add_all(seeds)
    await flush_or_conflict(session, CHANGED)
    await add_audit_events(
        session,
        [
            audit_event(
                AuditAction.ATTACK_SURFACE_SEED_CREATE,
                user,
                request,
                code,
                "attack_surface_seed",
                seed.id,
                new=_audited(seed),
                details=CLAIMED_ELSEWHERE if claimed[seed.kind, seed.value] else None,
            )
            for seed in seeds
        ],
    )
    await follow_seeds(session, code, now, actor=user.username)
    await session.commit()


async def create_seed(session: AsyncSession, code: str, body: SeedCreate, user: User, request: Optional[Request] = None) -> SeedOut:
    existing = await _rows(session, code)
    if (body.kind, body.value) in {(seed.kind, seed.value) for seed in existing}:
        raise HTTPException(status_code=409, detail=DUPLICATE)
    if len(existing) >= MAX_SEEDS:
        raise HTTPException(status_code=409, detail=TOO_MANY)
    seed = AttackSurfaceSeed(kind=body.kind, value=body.value, note=body.note, source="manual")
    await _add(session, code, [seed], user, request)
    await hints.refresh(session, seed)
    return (await hints.describe(session, code, [seed], user))[0]


async def delete_seed(session: AsyncSession, code: str, seed_id: int, user: User, request: Optional[Request] = None) -> None:
    seed = await _seed(session, code, seed_id)
    await session.delete(seed)
    about = (user, request, code, "attack_surface_seed", seed_id)
    await add_audit_events(session, [audit_event(AuditAction.ATTACK_SURFACE_SEED_DELETE, *about, old=_audited(seed))])
    await follow_seeds(session, code, naive_now(), actor=user.username)
    await session.commit()


async def check_seed(session: AsyncSession, code: str, seed_id: int, user: User) -> SeedOut:
    """Ask the outside services about a seed again."""
    seed = await _seed(session, code, seed_id)
    if not lookups_enabled():
        raise HTTPException(status_code=409, detail=LOOKUPS_OFF)
    if not await hints.refresh(session, seed):
        raise HTTPException(status_code=502, detail=NO_ANSWER)
    return (await hints.describe(session, code, [seed], user))[0]


# --- imports ----------------------------------------------------------------------------------------


class _Offer(NamedTuple):
    """What a source says is the customer's."""

    source: str
    source_ref: str
    source_name: Optional[str]
    label: Optional[str]
    kind: str
    value: str
    problem: Optional[str]


def _offer(source: str, source_ref: str, source_name: Optional[str], label: Optional[str], kind: str, value: Any) -> _Offer:
    """``value`` as a seed would store it, or as its source wrote it and why it can't be one."""
    try:
        stored, problem = SEED_CHECKS[kind](value), None
    except ValueError as e:
        stored, problem = reported(value, VALUE_MAX), str(e)
    return _Offer(source, source_ref, source_name, reported(label or "", TEXT_MAX) or None, kind, stored, problem)


async def _read_waf(waf: Any) -> Tuple[List[_Offer], Optional[UnreadWaf]]:
    """A WAF's sites, or why they couldn't be read."""
    try:
        sites = await asyncio.wait_for(fetch_sites(waf), WAF_SECONDS)
        return [_offer("waf", f"{waf.id}:{site.id}", waf.name, site.name, "host", site.hostname) for site in sites], None
    except WafRequestError as e:
        reason = e.reason
    except WafTokenCryptoError:
        reason = "token_unreadable"
    except asyncio.TimeoutError:
        reason = "timeout"
    except Exception as e:  # noqa: BLE001 - an answer in a shape CoPilot doesn't know: the other WAFs still count
        logger.warning(f"Attack surface: reading the sites of WAF {waf.id} failed ({type(e).__name__})")
        reason = "bad_response"
    return [], UnreadWaf(waf_id=waf.id, name=waf.name, reason=reason)


async def _offers(session: AsyncSession, code: str, only_wafs: Optional[Set[str]] = None) -> Tuple[List[_Offer], List[UnreadWaf]]:
    """What Customer Knowledge and the customer's WAFs say is its own. ``only_wafs``: ask only these.
    No database connection is held while a WAF answers."""
    found = []
    for fact in await live_facts(session, code, *SEED_FACTS):
        kind, field = SEED_FACTS[fact.kind]
        found.append(_offer("knowledge", str(fact.id), None, fact.note, kind, fact.value.get(field)))
    wafs = [waf for waf in await list_instances(session, code) if waf.enabled and (only_wafs is None or str(waf.id) in only_wafs)]
    await session.commit()
    unread = []
    for offers, problem in await asyncio.gather(*(_read_waf(waf) for waf in wafs)):
        found.extend(offers)
        if problem:
            unread.append(problem)
    return found, unread


async def suggest(session: AsyncSession, code: str) -> Tuple[List[Suggestion], List[UnreadWaf]]:
    """What could be imported, what already is and what can't be."""
    found, unread = await _offers(session, code)
    existing = {(seed.kind, seed.value) for seed in await _rows(session, code)}
    return [Suggestion(**offer._asdict(), added=(offer.kind, offer.value) in existing) for offer in found], unread


async def import_seeds(
    session: AsyncSession,
    code: str,
    body: SeedImport,
    user: User,
    request: Optional[Request] = None,
) -> Tuple[List[ImportResult], List[int]]:
    """Add the items whose source still says them, all in one transaction. Answers what became of each
    item, and the ids of the seeds added, whose hints are still to be looked up."""
    wafs = {item.source_ref.partition(":")[0] for item in body.items if item.source == "waf"}
    found, unread = await _offers(session, code, wafs)
    offers = {(offer.source, offer.source_ref): offer for offer in found}
    unread_wafs = {str(waf.waf_id) for waf in unread}
    taken = {(seed.kind, seed.value) for seed in await _rows(session, code)}
    results, seeds = [], []
    for item in body.items:
        offer = offers.get((item.source, item.source_ref))
        outcome, problem = "refused", None
        if offer is None and item.source == "waf" and item.source_ref.partition(":")[0] in unread_wafs:
            problem = WAF_UNREAD
        elif offer is None or offer.value != item.value:
            problem = NOT_NAMED
        elif offer.problem:
            problem = offer.problem
        elif (offer.kind, offer.value) in taken:
            outcome = "already"
        elif len(taken) >= MAX_SEEDS:
            problem = TOO_MANY
        else:
            outcome = "added"
            taken.add((offer.kind, offer.value))
            seeds.append(AttackSurfaceSeed(kind=offer.kind, value=offer.value, source=offer.source, source_ref=offer.source_ref))
        results.append(ImportResult(**item.model_dump(), outcome=outcome, problem=problem))
    if seeds:
        await _add(session, code, seeds, user, request)
    return results, [seed.id for seed in seeds]
