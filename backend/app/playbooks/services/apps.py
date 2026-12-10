"""Is each app of the Response Builder configured? (``GET /api/playbooks/node-types``'s ``apps``.)

This reports **configuration, not reachability**, and never touches the network, so a configured service that
is down still reads ``ready``. What it checks per requirement (decided in D03, recorded in the backlog):

- **a connector** (VirusTotal, OpenCTI, Velociraptor, Wazuh-Manager, Wazuh-Indexer): its row exists **and is
  verified**. This is VirusTotal's runner's own first check; the OpenCTI and Wazuh runners only need the row
  (Wazuh-Indexer also a non-placeholder URL), so for them it is stricter than the runner: a row that was never
  verified reads ``not_configured`` ("... connector is not verified") although the block might run;
- **the SOCFortress license**: a license key exists;
- **COPILOT_API_KEY**: it is set (checked before Velociraptor for a CoPilot Action, so its reason is shown);
- **Velociraptor under ``simulate_endpoints()``**: ``simulated``, without reading its row.

A block's status is the worst of its requirements; an app's is derived from its blocks (``app_check``), so an
app header never contradicts the blocks under it.

Nothing from a connector row or the license leaves this module: a row is reduced to one word
(``connector_state``) and every reason is a fixed text. The checks run one at a time on the request's one
``AsyncSession`` (an ``AsyncSession`` can't run two statements at once). A lookup that fails reads
``unknown`` and never fails the caller.
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set

from loguru import logger

from app.connectors.utils import get_connector_info_from_db
from app.playbooks.domain.nodes import APPS
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.nodes import REQ_COPILOT_API_KEY
from app.playbooks.domain.nodes import REQ_OPENCTI
from app.playbooks.domain.nodes import REQ_SHUFFLE
from app.playbooks.domain.nodes import REQ_SOCFORTRESS_LICENSE
from app.playbooks.domain.nodes import REQ_VELOCIRAPTOR
from app.playbooks.domain.nodes import REQ_VIRUSTOTAL
from app.playbooks.domain.nodes import REQ_WAZUH_INDEXER
from app.playbooks.domain.nodes import REQ_WAZUH_MANAGER
from app.playbooks.domain.nodes import NodeType
from app.playbooks.domain.nodes import simulate_endpoints
from app.playbooks.services.copilot_action_catalog import NOT_CONFIGURED_REASON
from app.playbooks.services.copilot_action_catalog import copilot_action_key

READY = "ready"
NOT_CONFIGURED = "not_configured"
SIMULATED = "simulated"
UNKNOWN = "unknown"

#: Connector requirement -> the exact ``connectors.connector_name`` its runner reads.
CONNECTOR_OF_REQUIREMENT: Dict[str, str] = {
    REQ_VIRUSTOTAL: "VirusTotal",
    REQ_OPENCTI: "OpenCTI",
    REQ_VELOCIRAPTOR: "Velociraptor",
    REQ_WAZUH_MANAGER: "Wazuh-Manager",
    REQ_WAZUH_INDEXER: "Wazuh-Indexer",
    # SH1: the Shuffle blocks read the connector's URL and key; which org a customer uses is ``/shuffle/status``.
    REQ_SHUFFLE: "Shuffle",
}

SIMULATED_REASON = "Simulated: PLAYBOOKS_SIMULATE_ENDPOINTS is on, so endpoint actions never reach a live endpoint"
NO_LICENSE_REASON = "No license key is configured for SOCFortress Threat Intel"
LICENSE_UNKNOWN_REASON = "Couldn't check the SOCFortress license"
KEY_UNKNOWN_REASON = "Couldn't check COPILOT_API_KEY"
UNKNOWN_REQUIREMENT_REASON = "CoPilot doesn't know how to check this requirement"
#: RB-12: the reason ``AppStatusReport.unavailable`` gives when a check's own reason is not one of ``known_reasons()``
#: (never reached today: every reason is a fixed text; a guard so nothing else can ever reach the browser).
UNAVAILABLE_FALLBACK_REASON = "Its app is not configured on this deployment"


def not_configured_reason(name: str) -> str:
    return f"{name} connector is not configured"


def not_verified_reason(name: str) -> str:
    return f"{name} connector is not verified"


def unknown_connector_reason(name: str) -> str:
    return f"Couldn't check the {name} connector"


def known_reasons() -> set:
    """Every text a reason can be (for the tests: nothing else may ever reach the browser)."""
    out = {SIMULATED_REASON, NO_LICENSE_REASON, LICENSE_UNKNOWN_REASON, KEY_UNKNOWN_REASON, UNKNOWN_REQUIREMENT_REASON}
    out.add(UNAVAILABLE_FALLBACK_REASON)
    out.add(NOT_CONFIGURED_REASON)
    for name in CONNECTOR_OF_REQUIREMENT.values():
        out.update({not_configured_reason(name), not_verified_reason(name), unknown_connector_reason(name)})
    return out


@dataclass(frozen=True)
class Check:
    status: str
    reason: Optional[str] = None

    @property
    def available(self) -> Optional[bool]:
        if self.status in (READY, SIMULATED):
            return True
        if self.status == NOT_CONFIGURED:
            return False
        return None


_RANK = {NOT_CONFIGURED: 3, UNKNOWN: 2, SIMULATED: 1, READY: 0}


def _field(row: Any, name: str) -> Any:
    if isinstance(row, dict):
        return row.get(name)
    return getattr(row, name, None)


def connector_state(row: Any) -> str:
    """A connector row reduced to one word: ``missing`` · ``verified`` · ``unverified`` (credentials set,
    not verified) · ``blank`` (the row startup seeds for every connector, with nothing filled in)."""
    if row is None:
        return "missing"
    if _field(row, "connector_verified"):
        return "verified"
    for name in ("connector_url", "connector_api_key", "connector_username"):
        value = _field(row, name)
        if isinstance(value, str) and value.strip():
            return "unverified"
    return "blank"


def combine(checks: Iterable[Check]) -> Check:
    """The worst of several checks (not configured > unknown > simulated > ready); its reason is the first
    worst one's, so a requirement listed first wins."""
    best: Optional[Check] = None
    for check in checks:
        if best is None or _RANK.get(check.status, 2) > _RANK.get(best.status, 2):
            best = check
    return best or Check(READY)


def app_check(block_checks: Iterable[Check]) -> Check:
    """An app's status from its blocks' checks. Usable when **any** block is: ``simulated`` if a usable block
    is simulated, else ``ready``; the blocks that aren't usable carry their own reasons. When none is usable:
    ``unknown`` if any block couldn't be checked (it might work), else ``not_configured`` with the first
    block's reason. An app with no blocks is ``ready``."""
    checks = list(block_checks)
    if not checks:
        return Check(READY)
    usable = [c for c in checks if c.available is True]
    if usable:
        return next((c for c in usable if c.status == SIMULATED), Check(READY))
    return next((c for c in checks if c.status != NOT_CONFIGURED), checks[0])


@dataclass(frozen=True)
class AppStatusReport:
    requirements: Dict[str, Check]
    simulate: bool

    def _req(self, req: str) -> Check:
        return self.requirements.get(req) or Check(UNKNOWN, UNKNOWN_REQUIREMENT_REASON)

    def app(self, app_id: str) -> Check:
        if app_id not in APPS:
            return Check(UNKNOWN, UNKNOWN_REQUIREMENT_REASON)
        return app_check(self.node(nt) for nt in REGISTRY.values() if nt.app == app_id)

    def node(self, node_type: NodeType) -> Check:
        return combine(self._req(r) for r in getattr(node_type, "requires", ()) or ())

    def unavailable(self, types: Optional[Iterable[str]] = None) -> Dict[str, str]:
        """RB-12: ``{block type: reason}`` for every block type (or only those in ``types``) whose check reads
        ``available: false``, exactly what /node-types sends as ``available`` and ``unavailable_reason`` (``node``).
        Unknown (couldn't be checked, or a requirement not checked) and simulated never count. A reason outside
        ``known_reasons()`` is replaced by ``UNAVAILABLE_FALLBACK_REASON``: only fixed texts leave this module."""
        wanted = None if types is None else {t for t in types if isinstance(t, str)}
        known = known_reasons()
        out: Dict[str, str] = {}
        for node_type in REGISTRY.values():
            if wanted is not None and node_type.type not in wanted:
                continue
            check = self.node(node_type)
            if check.available is False:
                out[node_type.type] = check.reason if check.reason in known else UNAVAILABLE_FALLBACK_REASON
        return out


async def _read_license(session):
    # Imported here: ``app.middleware.license`` can't be imported outside a running event loop.
    from app.middleware.license import get_license

    return await get_license(session, raise_on_missing=False)


def _unknown_check(req: str) -> Check:
    name = CONNECTOR_OF_REQUIREMENT.get(req)
    if name:
        return Check(UNKNOWN, unknown_connector_reason(name))
    if req == REQ_SOCFORTRESS_LICENSE:
        return Check(UNKNOWN, LICENSE_UNKNOWN_REASON)
    if req == REQ_COPILOT_API_KEY:
        return Check(UNKNOWN, KEY_UNKNOWN_REASON)
    return Check(UNKNOWN, UNKNOWN_REQUIREMENT_REASON)


async def _check(req: str, session, simulate: bool) -> Check:
    if req == REQ_VELOCIRAPTOR and simulate:
        # The runners simulate before reading the connector: nothing reaches a live endpoint.
        return Check(SIMULATED, SIMULATED_REASON)
    name = CONNECTOR_OF_REQUIREMENT.get(req)
    if name:
        state = connector_state(await get_connector_info_from_db(name, session))
        if state == "verified":
            return Check(READY)
        if state == "unverified":
            return Check(NOT_CONFIGURED, not_verified_reason(name))
        return Check(NOT_CONFIGURED, not_configured_reason(name))
    if req == REQ_SOCFORTRESS_LICENSE:
        lic = await _read_license(session)
        return Check(READY) if getattr(lic, "license_key", None) else Check(NOT_CONFIGURED, NO_LICENSE_REASON)
    if req == REQ_COPILOT_API_KEY:
        return Check(READY) if copilot_action_key() else Check(NOT_CONFIGURED, NOT_CONFIGURED_REASON)
    return Check(UNKNOWN, UNKNOWN_REQUIREMENT_REASON)


def _requirements() -> List[str]:
    seen: Dict[str, None] = {}
    for node_type in REGISTRY.values():
        for req in getattr(node_type, "requires", ()) or ():
            seen.setdefault(req, None)
    return list(seen)


def requirements_of(types: Iterable[str]) -> Set[str]:
    """RB-12: the requirements of every block type in ``types`` that the registry knows."""
    out: Set[str] = set()
    for type_name in types or ():
        node_type = REGISTRY.get(type_name) if isinstance(type_name, str) else None
        if node_type is not None:
            out.update(getattr(node_type, "requires", ()) or ())
    return out


async def app_statuses(session, only: Optional[Iterable[str]] = None) -> AppStatusReport:
    """Check every requirement a block names, once each, one at a time. Never raises.

    RB-12: ``only`` limits the checks to those requirements (``requirements_of`` a graph's block types, for /validate);
    an unchecked requirement then reads ``unknown``, which never warns. An empty ``only`` reads nothing at all."""
    try:
        simulate = simulate_endpoints()
        requirements = _requirements()
        if only is not None:
            wanted = set(only)
            requirements = [r for r in requirements if r in wanted]
    except Exception as exc:
        logger.warning(f"playbooks apps: could not list requirements ({type(exc).__name__})")
        return AppStatusReport({}, False)
    checks: Dict[str, Check] = {}
    for req in requirements:
        try:
            checks[req] = await _check(req, session, simulate)
        except Exception as exc:
            # Only the requirement id and the exception's class: a connector row carries its URL and key.
            logger.warning(f"playbooks apps: could not check {req} ({type(exc).__name__})")
            checks[req] = _unknown_check(req)
            if session is not None:
                with contextlib.suppress(Exception):
                    await session.rollback()
    return AppStatusReport(checks, simulate)
