r"""Which folder __INSTALLDIRNAME__ stands for in a customer's paths (#1444).

The Windows installer puts its tools (Chainsaw, Sysinternals) in C:\Program Files\<InstallDirName>\, and this CoPilot's
default Sysmon config names that folder with the __INSTALLDIRNAME__ placeholder. A customer's install folder is the first
of these that is set and is a folder name the installer accepts (``usable_as_install_dir``):

1. the customer's own (``sysmon_config_customer_settings.install_dir_name``, set by an admin on the Sysmon Config page),
2. this CoPilot's (``SYSMON_INSTALL_DIR_NAME`` in .env: an installer built with one folder for every customer),
3. the customer code (SOCFortress's installer is built once per customer, its folder named after the customer).

When none is usable, the placeholder stays in, and Upload refuses the config until an admin puts the folder in.

"Add new Configuration" fills the placeholders with the customer's folder, "Save as default" turns the folder the editor
was pre-filled with back into them, and the noise statistics send the customer's folder as __INSTALLDIRNAME__ and look
for it when matching a stored config to a release. A customer's stored config never changes here. Nothing else writes
``sysmon_config_customer_settings``.
"""
import os
from dataclasses import dataclass
from dataclasses import field
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.active_response.schema.sysmon_config import InstallDirSource
from app.active_response.schema.sysmon_config import SysmonInstallDir
from app.active_response.services.sysmon_config import INSTALL_DIR_RULE
from app.active_response.services.sysmon_config import usable_as_install_dir
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.db.universal_models import Customers
from app.db.universal_models import SysmonConfigCustomerSettings
from app.time_utils import now_utc

INSTALL_DIR_ENV = "SYSMON_INSTALL_DIR_NAME"
DEPLOYMENT_IGNORED = (
    f"{INSTALL_DIR_ENV} is set, but is not a folder name the Windows installer accepts ({INSTALL_DIR_RULE}), so it is ignored."
)
CUSTOMER_IGNORED = (
    f"This customer's install folder is not a folder name the Windows installer accepts ({INSTALL_DIR_RULE}), so it is ignored."
)
REFUSED = f"install_dir_name must be a folder name the Windows installer accepts: {INSTALL_DIR_RULE}."
CUSTOMER_NOT_FOUND = "Customer not found"

# Each ignored setting is logged once per process, not at every pre-fill or noise statistics run
_logged: Set[str] = set()


def _log_once(text: str) -> None:
    if text not in _logged:
        _logged.add(text)
        logger.warning(f"Sysmon install folder: {text}")


@dataclass
class InstallDir:
    """A customer's install folder: ``name`` (None: none is usable) and where it comes from."""

    name: Optional[str] = None
    source: Optional[InstallDirSource] = None
    customer_value: Optional[str] = None
    deployment_value: Optional[str] = None
    warnings: List[str] = field(default_factory=list)

    def out(self, customer_code: str) -> SysmonInstallDir:
        return SysmonInstallDir(
            customer_code=customer_code,
            install_dir=self.name,
            source=self.source,
            customer_value=self.customer_value,
            deployment_value=self.deployment_value,
            warnings=list(self.warnings),
        )


def deployment_install_dir() -> Tuple[Optional[str], Optional[str]]:
    """SYSMON_INSTALL_DIR_NAME, read at call time: (the folder, None), (None, why it is ignored), or (None, None) unset.
    The value itself is never logged or returned when it is ignored."""
    raw = (os.getenv(INSTALL_DIR_ENV) or "").strip()
    if not raw:
        return None, None
    if not usable_as_install_dir(raw):
        _log_once(DEPLOYMENT_IGNORED)
        return None, DEPLOYMENT_IGNORED
    return raw, None


def resolve(customer_code: Optional[str], customer_value: Optional[str]) -> InstallDir:
    """The customer's install folder: its own, else this CoPilot's, else its code; the first that is usable. Pure but for
    reading SYSMON_INSTALL_DIR_NAME."""
    deployment, ignored = deployment_install_dir()
    result = InstallDir(customer_value=customer_value or None, deployment_value=deployment)
    if ignored:
        result.warnings.append(ignored)
    # Stored before the rule was this strict (the noise statistics' hint allowed "." and ".."): shown, never used
    if customer_value and not usable_as_install_dir(customer_value):
        _log_once(CUSTOMER_IGNORED)
        result.warnings.append(CUSTOMER_IGNORED)
    candidates = (
        (customer_value, InstallDirSource.CUSTOMER),
        (deployment, InstallDirSource.DEPLOYMENT),
        (customer_code, InstallDirSource.CUSTOMER_CODE),
    )
    for name, source in candidates:
        if usable_as_install_dir(name):
            result.name, result.source = name, source
            break
    return result


def describe(customer_code: str, install: InstallDir) -> str:
    """One sentence: which folder the customer's paths use, and why."""
    if install.source is InstallDirSource.CUSTOMER:
        return f"{customer_code}'s install-folder paths use its own install folder, {install.name}."
    if install.source is InstallDirSource.DEPLOYMENT:
        return f"{customer_code}'s install-folder paths use this CoPilot's install folder, {install.name} ({INSTALL_DIR_ENV})."
    if install.source is InstallDirSource.CUSTOMER_CODE:
        return f"{customer_code}'s install-folder paths use its customer code, {install.name}."
    return (
        f"{customer_code} has no usable install folder: its code is no folder name the installer accepts, and no install "
        "folder is set for it, so the __INSTALLDIRNAME__ placeholders stay in."
    )


async def _row(session: AsyncSession, customer_code: str) -> Optional[SysmonConfigCustomerSettings]:
    return (
        (await session.execute(select(SysmonConfigCustomerSettings).where(SysmonConfigCustomerSettings.customer_code == customer_code)))
        .scalars()
        .first()
    )


async def ensure_customer(session: AsyncSession, customer_code: str) -> None:
    """404 for a customer code that names no customer (exactly, case included: the foreign key's own match aside)."""
    found = (await session.execute(select(Customers.customer_code).where(Customers.customer_code == customer_code))).first()
    if found is None or found[0] != customer_code:
        raise HTTPException(status_code=404, detail=CUSTOMER_NOT_FOUND)


async def read_customer_value(session: AsyncSession, customer_code: str) -> Optional[str]:
    row = await _row(session, customer_code)
    return row.install_dir_name if row is not None else None


async def read_customer_values(session: AsyncSession) -> Dict[str, str]:
    """Every customer's own install folder, by customer code (customers without one left out)."""
    rows = (await session.execute(select(SysmonConfigCustomerSettings.customer_code, SysmonConfigCustomerSettings.install_dir_name))).all()
    return {code: name for code, name in rows if code and name}


async def install_dir_for(session: AsyncSession, customer_code: str) -> InstallDir:
    return resolve(customer_code, await read_customer_value(session, customer_code))


def clean_install_dir(value: Optional[str]) -> Optional[str]:
    """A customer's install folder as stored: trimmed, and None for an empty one. A 400 with a fixed text (never the
    value) for anything that is no folder name the installer accepts."""
    name = value.strip() if isinstance(value, str) else None
    if not name:
        return None
    if not usable_as_install_dir(name):
        raise HTTPException(status_code=400, detail=REFUSED)
    return name


async def set_customer_install_dir(
    session: AsyncSession,
    customer_code: str,
    value: Optional[str],
    *,
    actor,
    request: Optional[Request] = None,
) -> Tuple[InstallDir, bool]:
    """Set (or clear, with None or "") the customer's own install folder. Returns the customer's install folder after it,
    and whether anything changed: a save that changes nothing writes nothing and audits nothing."""
    name = clean_install_dir(value)
    try:
        await ensure_customer(session, customer_code)
        row = await _row(session, customer_code)
        old = row.install_dir_name if row is not None else None
        if old == name:
            await session.rollback()
            return resolve(customer_code, old), False
        if row is None:
            row = SysmonConfigCustomerSettings(customer_code=customer_code)
            session.add(row)
        row.install_dir_name = name
        row.updated_at = now_utc()
        row.updated_by = getattr(actor, "id", None)
        await session.commit()
    except IntegrityError:
        # Another admin saved this customer's first install folder at the same moment (the unique customer_code)
        await session.rollback()
        raise HTTPException(status_code=409, detail="This customer's install folder was changed at the same moment. Reload and try again.")
    except HTTPException:
        await session.rollback()
        raise
    await record_audit_event(
        action=AuditAction.SYSMON_INSTALL_DIR_UPDATE,
        actor_user_id=getattr(actor, "id", None),
        actor_username=getattr(actor, "username", None),
        customer_code=customer_code,
        entity_type="sysmon_config_customer",
        entity_id=customer_code,
        old_value={"install_dir_name": old},
        new_value={"install_dir_name": name},
        request=request,
    )
    return resolve(customer_code, name), True
