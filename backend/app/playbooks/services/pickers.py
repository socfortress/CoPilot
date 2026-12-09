"""Pick lists for the builder's typed inputs (D14): ``GET /api/playbooks/pickers?customer_code=``.

Three inputs take a name CoPilot already stores: Event search's source, Assign alert's username and Tag
alert's tag. This answers, for one customer, the names the analyst may pick from:

- ``event_sources`` — the customer's rows of ``event_sources`` (name and enabled only, never the index pattern);
- ``assignees`` — the SOC users who can see that customer (admins, and analysts/responders assigned to it),
  never a portal user, a scheduler or a disabled account; usernames and role names only, never an email;
- ``tags`` — the tags on that customer's alerts the caller can see (``alert_visibility_filters_for_user``:
  customer scoping and tag RBAC), each as the Tag alert block would write it (``sanitize.normalize_tag``; a tag
  the block would refuse is left out, and two that normalise alike are one). Narrower than the spec's "existing
  alert tag names" on purpose: tag names are deployment-wide free text and can name another tenant or a
  tag-restricted topic, so a tag used only on alerts the caller can't see is never suggested. A customer with no
  tagged alerts gets ``[]``; the builder labels the list "Tags used on <customer>'s alerts" and keeps typed values
  allowed (D15).

The customer is checked before any list is read, and access comes before existence, so a scoped analyst gets
the same 403 for another tenant's code, an unknown one and a wrong-case one (codes can't be probed). Codes are
compared exact-case in Python (MySQL's collation would match ``acme`` to ``ACME``). Every malformed code,
whatever its length, is the same 400 (the route takes the parameter unbounded). The picker is a hint: the
blocks check the value where they run (Assign alert refuses a username outside ``assignable_users``; Tag alert
normalises and refuses like ``normalize_tag``; Event search looks the source up for the run's customer).
"""
from __future__ import annotations

import contextlib
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import List
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import CUSTOMER_SCOPED_SOC_ROLES
from app.auth.models.users import SOC_ROLES
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.models.users import UserCustomerAccess
from app.db.universal_models import Customers
from app.db.universal_models import EventSources
from app.incidents.models import Alert
from app.incidents.models import AlertTag
from app.incidents.models import AlertToTag
from app.incidents.services.db_operations import alert_visibility_filters_for_user
from app.middleware.customer_access import customer_access_handler
from app.playbooks.domain.sanitize import normalize_tag
from app.playbooks.domain.sanitize import strip_unsafe_chars
from app.playbooks.schema.playbooks import PickerAssignee
from app.playbooks.schema.playbooks import PickerEventSource
from app.playbooks.schema.playbooks import PickersResponse

#: Fixed refusal texts: none of them echoes the code asked for.
INVALID_CUSTOMER = "Invalid customer code"
NO_ACCESS = "You do not have access to this customer"
CUSTOMER_NOT_FOUND = "Customer not found"
#: ``customers.customer_code`` is a varchar(50).
CUSTOMER_CODE_MAX = 50

#: Caps per list; a list cut at its cap is named in ``truncated``.
MAX_EVENT_SOURCES = 200
MAX_ASSIGNEES = 500
MAX_TAGS = 500

_SOC_ROLE_IDS = sorted(r.value for r in SOC_ROLES)

#: ``NodeInput.picker`` -> the response list that serves it (``domain.nodes.PICKERS``).
LIST_OF_PICKER = {"event_source": "event_sources", "assignee": "assignees", "alert_tag": "tags"}


def customer_code_ok(code: Any) -> bool:
    """A customer code's shape: 1-50 characters, no edge whitespace, nothing that hides or reorders text.

    The only shape check: the route leaves ``customer_code`` unbounded, so an empty or over-long code gets this
    fixed 400 like every other malformed one, never a 422."""
    return (
        isinstance(code, str)
        and 0 < len(code) <= CUSTOMER_CODE_MAX
        and code == code.strip()
        and strip_unsafe_chars(code, strict=True) == code
    )


async def require_visible_customer(customer_code: Any, user: User, session: AsyncSession) -> str:
    """The customer code, once its shape (400), the caller's access (403) and its exact-case row (404) are checked.

    Access is checked before existence so a scoped caller can't tell another tenant's code from an unknown one;
    an admin is deployment-wide by ``role_id`` and so gets the 404. A non-SOC role (a portal user, a scheduler)
    is refused even for a customer it is assigned to: these lists are the SOC's."""
    if not customer_code_ok(customer_code):
        raise HTTPException(status_code=400, detail=INVALID_CUSTOMER)
    if getattr(user, "role_id", None) not in _SOC_ROLE_IDS:
        raise HTTPException(status_code=403, detail=NO_ACCESS)
    if not await customer_access_handler.check_customer_access(user, customer_code, session):
        raise HTTPException(status_code=403, detail=NO_ACCESS)
    rows = (await session.execute(select(Customers.customer_code).where(Customers.customer_code == customer_code))).scalars().all()
    if customer_code not in rows:
        raise HTTPException(status_code=404, detail=CUSTOMER_NOT_FOUND)
    return customer_code


async def assignable_users(session: AsyncSession, customer_code: str) -> List[Tuple[str, RoleEnum]]:
    """The SOC users who can see ``customer_code``, as ``(username, role)``, sorted case-insensitively.

    Mirrors ``check_customer_access`` per user (an admin sees every customer; an analyst or a responder only the
    customers assigned to them, exact case), the rule Talon's ``recheck_assignee`` applies too. Disabled accounts,
    portal users and scheduler accounts are left out. Reads ids, usernames and role ids only (never an email or a
    password). For the builder's pick list now, and for refusing an assignee outside it later (R16, R26)."""
    users = (
        await session.execute(
            select(User.id, User.username, User.role_id).where(User.role_id.in_(_SOC_ROLE_IDS), User.disabled_at.is_(None)),
        )
    ).all()
    access = (
        await session.execute(
            select(UserCustomerAccess.user_id, UserCustomerAccess.customer_code).where(UserCustomerAccess.customer_code == customer_code),
        )
    ).all()
    scoped = {uid for uid, code in access if code == customer_code}
    seen = set()
    out: List[Tuple[str, RoleEnum]] = []
    for uid, username, role_id in users:
        if not username or username in seen:
            continue
        try:
            role = RoleEnum(role_id)
        except ValueError:
            continue
        if role == RoleEnum.admin or (role in CUSTOMER_SCOPED_SOC_ROLES and uid in scoped):
            seen.add(username)
            out.append((username, role))
    out.sort(key=lambda pair: pair[0].casefold())
    return out


async def _event_sources(session: AsyncSession, customer_code: str) -> Tuple[List[PickerEventSource], bool]:
    # A projection, so the index pattern, time field and columns are never even loaded.
    rows = (
        await session.execute(
            select(EventSources.name, EventSources.enabled, EventSources.customer_code)
            .where(EventSources.customer_code == customer_code)
            .order_by(EventSources.id),
        )
    ).all()
    first = {}
    for name, enabled, code in rows:
        # The first row per exact name is the one the event search's lookup (``.first()``) uses.
        if code == customer_code and name and name not in first:
            first[name] = bool(enabled)
    values = sorted((PickerEventSource(name=n, enabled=e) for n, e in first.items()), key=lambda s: s.name.casefold())
    return values[:MAX_EVENT_SOURCES], len(values) > MAX_EVENT_SOURCES


async def _assignees(session: AsyncSession, customer_code: str) -> Tuple[List[PickerAssignee], bool]:
    values = [PickerAssignee(username=u, role=r.name) for u, r in await assignable_users(session, customer_code)]
    return values[:MAX_ASSIGNEES], len(values) > MAX_ASSIGNEES


async def _tags(session: AsyncSession, customer_code: str, user: User) -> Tuple[List[str], bool]:
    visibility = await alert_visibility_filters_for_user(user, session, customer_codes=[customer_code])
    if visibility is None:
        return [], False
    # A subquery, not a join: the visibility's EXISTS clauses would correlate against a joined Alert.
    ids = select(Alert.id).where(*visibility).scalar_subquery()
    uses = func.count(AlertToTag.alert_id)
    rows = (
        await session.execute(
            select(AlertTag.tag, uses)
            .join(AlertToTag, AlertToTag.tag_id == AlertTag.id)
            .where(AlertToTag.alert_id.in_(ids))
            .group_by(AlertTag.tag)
            .order_by(uses.desc(), AlertTag.tag)
            .limit(MAX_TAGS + 1),
        )
    ).all()
    names: List[str] = []
    for tag, _count in rows:  # most used first
        # Offered only as the block writes it, so a picked tag is reused unchanged, never a near-variant.
        clean, refusal = normalize_tag(tag)
        if not refusal and clean not in names:
            names.append(clean)
    cut = len(rows) > MAX_TAGS
    # The most used are kept when cut; the list is shown alphabetically.
    return sorted(names[:MAX_TAGS], key=str.casefold), cut


async def load_pickers(customer_code: Any, user: User, session: AsyncSession) -> PickersResponse:
    """The three pick lists for one customer, after ``require_visible_customer``. A list that can't be read is
    named in ``unavailable`` (its error stays in the log as a class name) and the others still answer."""
    code = await require_visible_customer(customer_code, user, session)
    out = PickersResponse(customer_code=code)
    loaders: Tuple[Tuple[str, Callable[[], Awaitable[Tuple[list, bool]]]], ...] = (
        ("event_sources", lambda: _event_sources(session, code)),
        ("assignees", lambda: _assignees(session, code)),
        ("tags", lambda: _tags(session, code, user)),
    )
    for name, loader in loaders:
        try:
            values, cut = await loader()
        except Exception as exc:  # one list failing must never blank the others
            logger.warning(f"playbooks pickers: could not load {name} ({type(exc).__name__})")
            with contextlib.suppress(Exception):
                await session.rollback()
            out.unavailable.append(name)
            continue
        setattr(out, name, values)
        if cut:
            out.truncated.append(name)
    out.message = f"{len(out.event_sources)} event source(s), {len(out.assignees)} assignee(s), {len(out.tags)} tag(s)"
    return out
