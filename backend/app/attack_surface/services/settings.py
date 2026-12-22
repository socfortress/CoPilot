"""Who is scanned, what for and when: a customer's settings and the deployment's switch (#1468).

A customer is scanned only while nothing is in ``blocked_by``: its switch is on, an admin has confirmed
that its end customer approved, and the deployment's switch is on. Every scan route and every scheduler
run asks ``scan_blocks``; none may decide for itself.

**The confirmation is the server's to check.** Switching on needs the version of the approval text the
admin was shown, and it has to be the current one. Who confirmed, when and which version is kept on the
row and in the audit log. Switching off clears it, so switching on asks again. A newer text stops no
scan: it is asked for the next time an admin opens the settings. A new range or domain doesn't ask
again; the audit log says who added it.

Changing the text means adding one to ``APPROVAL_TEXT_VERSION`` (a test pins each version's text): the
number on a row says what that admin read.
"""

from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from fastapi import HTTPException
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceGlobal
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.schema.attack_surface import Acknowledgement
from app.attack_surface.schema.attack_surface import ApprovalText
from app.attack_surface.schema.attack_surface import GlobalResponse
from app.attack_surface.schema.attack_surface import GlobalUpdate
from app.attack_surface.schema.attack_surface import SettingsOut
from app.attack_surface.schema.attack_surface import SettingsResponse
from app.attack_surface.schema.attack_surface import SettingsUpdate
from app.attack_surface.services.common import SYSTEM
from app.attack_surface.services.common import audit_event
from app.attack_surface.services.common import flush_or_conflict
from app.attack_surface.services.common import lock_one
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.knowledge import time_zone
from app.attack_surface.services.runner_client import runner_configured
from app.audit.models.audit import AuditAction
from app.audit.services.audit import add_audit_events
from app.auth.models.users import User
from app.time_utils import as_utc

APPROVAL_TEXT_VERSION = 1
APPROVAL_TEXT = (
    "Always seek approval from the end customer before setting up external scanning. Scanning sends probes to every address "
    "and name listed for this customer, on the schedule below, and can take a fragile service down."
)

GLOBAL_ID = 1
#: What a save replaces. The confirmation is recorded on its own (``_confirm``).
SETTINGS = ("enabled", "daily_enabled", "weekly_enabled", "udp_enabled", "ssl_enum_ciphers", "extra_ports", "max_rate", "windows")

STALE = "these settings changed after you opened them: open them again to edit the latest version"
NOT_CONFIRMED = "confirm that the end customer approved before switching scanning on"
OTHER_TEXT = "the approval text changed after you opened it: read the new one and confirm it"
CONFIRMED_WHILE_OFF = "an approval is confirmed when scanning is switched on, not while it is off"


def default_windows(zone: str) -> Dict[str, Any]:
    """Six hours every night, and the weekend from Friday evening to Sunday evening."""
    return {
        "timezone": zone,
        "daily": {"start": "01:00", "hours": 6},
        "weekly": {"weekday": 4, "start": "22:00", "hours": 48},
    }


def blocked_by(settings: Optional[AttackSurfaceSettings], switch: Optional[AttackSurfaceGlobal]) -> List[str]:
    """Why this customer isn't scanned, or an empty list. A missing row reads as off."""
    blocks = []
    if settings is None or not settings.enabled:
        blocks.append("customer_off")
    elif settings.acknowledged_text_version is None:
        blocks.append("not_acknowledged")
    if switch is None or not switch.scanning_enabled:
        blocks.append("deployment_off")
    return blocks


async def _settings_row(session: AsyncSession, code: str) -> Optional[AttackSurfaceSettings]:
    return (await session.execute(select(AttackSurfaceSettings).where(AttackSurfaceSettings.customer_code == code))).scalar_one_or_none()


async def _switch_row(session: AsyncSession) -> Optional[AttackSurfaceGlobal]:
    return (await session.execute(select(AttackSurfaceGlobal).where(AttackSurfaceGlobal.id == GLOBAL_ID))).scalar_one_or_none()


async def scan_blocks(session: AsyncSession, code: str) -> List[str]:
    """``blocked_by`` as the database has it now."""
    return blocked_by(await _settings_row(session, code), await _switch_row(session))


async def _defaults(session: AsyncSession, code: str) -> AttackSurfaceSettings:
    """A customer's settings before anyone saved any: off, with the windows in its own time zone when
    Customer Knowledge records one. Version 0: there is no row."""
    return AttackSurfaceSettings(customer_code=code, windows=default_windows(await time_zone(session, code) or "UTC"), version=0)


def _values(row: AttackSurfaceSettings) -> Dict[str, Any]:
    return {name: getattr(row, name) for name in SETTINGS}


async def _response(session: AsyncSession, row: AttackSurfaceSettings, message: str) -> SettingsResponse:
    acknowledged = row.acknowledged_text_version
    return SettingsResponse(
        message=message,
        settings=SettingsOut(
            customer_code=row.customer_code,
            acknowledgement=Acknowledgement(
                text_version=acknowledged,
                username=row.acknowledged_by_username,
                at=as_utc(row.acknowledged_at),
            )
            if acknowledged is not None
            else None,
            version=row.version,
            updated_at=as_utc(row.updated_at) if row.version else None,
            updated_by_username=row.updated_by_username,
            **_values(row),
        ),
        approval=ApprovalText(version=APPROVAL_TEXT_VERSION, text=APPROVAL_TEXT),
        needs_acknowledgement=acknowledged != APPROVAL_TEXT_VERSION,
        blocked_by=blocked_by(row, await _switch_row(session)),
        runner_configured=runner_configured(),
    )


async def read_settings(session: AsyncSession, code: str) -> SettingsResponse:
    row = await _settings_row(session, code) or await _defaults(session, code)
    return await _response(session, row, "Scan settings" if row.version else "No scan settings saved yet")


def _forget_confirmation(row: AttackSurfaceSettings) -> None:
    row.acknowledged_text_version = row.acknowledged_by_user_id = row.acknowledged_by_username = row.acknowledged_at = None


def _confirm(row: AttackSurfaceSettings, confirmed: Optional[int], user: User) -> bool:
    """Keep the row's confirmation in step with its switch, or refuse the save. True when this save
    recorded one."""
    if not row.enabled:
        if confirmed is not None:
            raise HTTPException(status_code=422, detail=CONFIRMED_WHILE_OFF)
        _forget_confirmation(row)
        return False
    if confirmed is None:
        if row.acknowledged_text_version is None:
            raise HTTPException(status_code=422, detail=NOT_CONFIRMED)
        return False
    if confirmed != APPROVAL_TEXT_VERSION:
        raise HTTPException(status_code=409, detail=OTHER_TEXT)
    if row.acknowledged_text_version == confirmed:
        return False
    row.acknowledged_text_version = confirmed
    row.acknowledged_by_user_id = user.id
    row.acknowledged_by_username = user.username
    row.acknowledged_at = naive_now()
    return True


async def save_settings(
    session: AsyncSession,
    code: str,
    body: SettingsUpdate,
    user: User,
    request: Optional[Request] = None,
) -> SettingsResponse:
    """Replace a customer's settings. A save that changes nothing writes nothing."""
    row = await lock_one(session, AttackSurfaceSettings, AttackSurfaceSettings.customer_code == code)
    first = row is None
    row = row or await _defaults(session, code)
    if body.expected_version != row.version:
        raise HTTPException(status_code=409, detail=STALE)
    old = _values(row)
    for name, value in body.model_dump(include=set(SETTINGS)).items():
        setattr(row, name, value)
    confirmed = _confirm(row, body.acknowledge_text_version, user)
    new = _values(row)
    if new == old and not confirmed:
        return await _response(session, row, "Nothing changed")

    row.version += 1
    row.updated_at = naive_now()
    row.updated_by_username = user.username
    session.add(row)
    await flush_or_conflict(session, STALE)
    about = (user, request, code, "attack_surface_settings", row.id)
    events = []
    if new != old:
        events.append(audit_event(AuditAction.ATTACK_SURFACE_SETTINGS_UPDATE, *about, None if first else old, new))
    if confirmed:
        events.append(audit_event(AuditAction.ATTACK_SURFACE_APPROVAL_ACKNOWLEDGED, *about, new={"text_version": APPROVAL_TEXT_VERSION}))
    await add_audit_events(session, events)
    await session.commit()
    return await _response(session, row, "Scan settings saved")


async def switch_off(session: AsyncSession, code: str, why: str) -> bool:
    """Switch a customer's scanning off for a reason of CoPilot's own, with the confirmation. Whether it was on."""
    row = await lock_one(session, AttackSurfaceSettings, AttackSurfaceSettings.customer_code == code)
    if row is None or not row.enabled:
        await session.rollback()
        return False
    old = _values(row)
    row.enabled = False
    _forget_confirmation(row)
    row.version += 1
    row.updated_at = naive_now()
    row.updated_by_username = SYSTEM
    about = (None, None, code, "attack_surface_settings", row.id)
    await add_audit_events(session, [audit_event(AuditAction.ATTACK_SURFACE_SETTINGS_UPDATE, *about, old, _values(row), why)])
    await session.commit()
    return True


def _global(row: Optional[AttackSurfaceGlobal]) -> GlobalResponse:
    allowed = row is not None and row.scanning_enabled
    return GlobalResponse(
        message="Customers that are switched on are scanned" if allowed else "No customer is scanned",
        scanning_enabled=allowed,
        updated_at=as_utc(row.updated_at) if row is not None else None,
        updated_by_username=row.updated_by_username if row is not None else None,
    )


async def read_global(session: AsyncSession) -> GlobalResponse:
    return _global(await _switch_row(session))


async def save_global(session: AsyncSession, body: GlobalUpdate, user: User, request: Optional[Request] = None) -> GlobalResponse:
    """Switch external scanning on or off for every customer."""
    row = await lock_one(session, AttackSurfaceGlobal, AttackSurfaceGlobal.id == GLOBAL_ID)
    row = row or AttackSurfaceGlobal(id=GLOBAL_ID, scanning_enabled=False)
    old, new = row.scanning_enabled, body.scanning_enabled
    if old != new:
        row.scanning_enabled = new
        row.updated_at = naive_now()
        row.updated_by_username = user.username
        session.add(row)
        await flush_or_conflict(session, STALE)
        about = (user, request, None, "attack_surface_global", GLOBAL_ID)
        change = ({"scanning_enabled": old}, {"scanning_enabled": new})
        await add_audit_events(session, [audit_event(AuditAction.ATTACK_SURFACE_GLOBAL_UPDATE, *about, *change)])
        await session.commit()
    return _global(row)
