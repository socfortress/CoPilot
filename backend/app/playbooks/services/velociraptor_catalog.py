"""The Velociraptor artifacts the Response Builder offers its collect node.

The catalogue lists the **read-only collect** artifacts the live Velociraptor server knows. Command,
script, quarantine and remediation artifacts, and artifacts that administer the endpoint or its agent
(``Admin.Client.Uninstall``, ``Generic.Client.Rekey``...), are change actions: ``collect_policy`` keeps
them out of this read-only, no-approval block, and the block and the launch refuse them too, so hiding
them here is not the only guard. Each artifact is classified into a category + OS and given a friendly
display name; the real Velociraptor name is always what executes, so "Windows.System.Pslist" can show as
"Pslist" and still run as ``Windows.System.Pslist``.

**Role-aware, mirroring the collect route.** Admins and responders are not held to the analyst
allowlist (``start_collection_as``'s ``enforce_collect_artifact_policy`` exempts them), so they get
every read-only artifact on the server with all its parameters. An analyst is held to it, so they get
exactly ``ANALYST_ARTIFACTS`` with only the parameters that allowlist permits — never an artifact the
backend would then refuse.

**Truthful about its source.** The live list is read with ``artifact_definitions()`` and keeps CLIENT
artifacts only (server, event and notebook artifacts can't be collected from a host). If the server
can't be used, the catalogue falls back to the allowlist and says so: ``source='allowlist'``,
``degraded=True`` and a fixed ``degraded_reason`` (never exception text). On that fallback, and in
simulate mode (``source='simulated'``), every role gets the allowlist's parameter names.

**Cached in process.** The parsed CLIENT definitions are kept for ``VELOCIRAPTOR_ARTIFACT_CATALOG_TTL_SECONDS``
(default 600; 0 disables the cache), a failed or empty read for 60 s, keyed on the connector row (URL,
config path, last update) so a reconfigured connector is read afresh. One request reads at a time (each
read opens a gRPC channel and can hold a shared worker thread for up to 15 s); role, OS and search are
applied in memory per request.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple
from typing import Union

from loguru import logger

from app.connectors.velociraptor.services.collection_policy import ANALYST_ARTIFACTS
from app.connectors.velociraptor.utils.validation import validate_artifact_name
from app.playbooks.domain.collect_policy import is_collectable
from app.playbooks.domain.nodes import simulate_endpoints
from app.playbooks.schema.playbooks import ArtifactCatalogResponse
from app.playbooks.schema.playbooks import CatalogArtifact
from app.playbooks.schema.playbooks import CatalogParam

#: The live catalogue query: a constant, no values interpolated. ``type`` lets us keep CLIENT artifacts.
DEFINITIONS_VQL = "SELECT name, description, parameters, type FROM artifact_definitions()"
#: Fixed texts for a degraded catalogue (never exception text).
DEGRADED_REASON = "Velociraptor could not be reached; showing the analyst allowlist without descriptions"
EMPTY_REASON = "Velociraptor returned no client artifacts; showing the analyst allowlist without descriptions"
#: Seconds the live definitions query may take before the catalogue falls back.
LIVE_QUERY_TIMEOUT_SECONDS = 15
#: How long parsed definitions are kept (env override), and how long a failed or empty read is.
TTL_ENV = "VELOCIRAPTOR_ARTIFACT_CATALOG_TTL_SECONDS"
DEFAULT_TTL_SECONDS = 600
FAILURE_TTL_SECONDS = 60
MAX_TTL_SECONDS = 86400

#: Operator-facing name overrides: real Velociraptor name -> friendly display name. The artifact
#: still executes under its real name; this only changes the label. Grows over time, or becomes a
#: DB-backed, admin-editable table later; the auto-humanised name is the fallback for everything else.
ARTIFACT_NAME_OVERRIDES: Dict[str, str] = {}

#: Category for a two-segment namespace prefix (e.g. ``Windows.EventLogs``); the fallback is "Other".
_CATEGORY_BY_NAMESPACE: Dict[str, str] = {
    "Windows.EventLogs": "Event Logs",
    "Windows.Forensics": "Forensics",
    "Windows.Timeline": "Forensics",
    "Windows.Carving": "Forensics",
    "Windows.NTFS": "Forensics",
    "Windows.Registry": "Registry",
    "Windows.Sys": "System",
    "Windows.System": "System",
    "Windows.Network": "Network",
    "Windows.Memory": "Memory",
    "Windows.Persistence": "Persistence",
    "Windows.Detection": "Detection",
    "Windows.Attack": "Attack indicators",
    "Windows.Applications": "Applications",
    "Windows.Analysis": "Analysis",
    "Windows.KapeFiles": "Collection",
    "Windows.Search": "Collection",
    "Linux.Sys": "System",
    "Linux.Syslog": "Logs",
    "Linux.Network": "Network",
    "Linux.Proc": "System",
    "Linux.Forensics": "Forensics",
    "Linux.Detection": "Detection",
    "Linux.Ssh": "SSH",
    "Linux.Users": "Users",
    "Linux.Applications": "Applications",
    "Linux.Debian": "Applications",
    "Linux.Mounts": "System",
    "MacOS.System": "System",
    "MacOS.Network": "Network",
    "MacOS.Forensics": "Forensics",
    "MacOS.Detection": "Detection",
    "MacOS.Applications": "Applications",
}

_KNOWN_OS = {"Windows", "Linux", "MacOS", "Generic"}
#: Insert a space at a lower/upper or acronym/word boundary: "ListeningPorts" -> "Listening Ports".
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _os_of(name: str) -> str:
    head = name.split(".", 1)[0]
    return head if head in _KNOWN_OS else "Generic"


def _category_of(name: str) -> str:
    parts = name.split(".")
    return _CATEGORY_BY_NAMESPACE.get(".".join(parts[:2]), "Other")


def _humanise(segment: str) -> str:
    spaced = _CAMEL.sub(" ", segment.replace("_", " ")).strip()
    return spaced or segment


def _friendly_name(name: str) -> str:
    if name in ARTIFACT_NAME_OVERRIDES:
        return ARTIFACT_NAME_OVERRIDES[name]
    return _humanise(name.split(".")[-1])


async def _fetch_definitions() -> List[dict]:
    """Raw ``artifact_definitions()`` rows from the live server. Raises on any failure (the caller degrades)."""
    # Lazy import: velociraptor.utils.universal builds an anyio primitive at import, which needs a loop.
    from app.connectors.velociraptor.utils.universal import UniversalService

    service = None
    try:
        service = await UniversalService.create("Velociraptor")
        result = await service.execute_query_async(DEFINITIONS_VQL, org_id="root", timeout=LIVE_QUERY_TIMEOUT_SECONDS)
    finally:
        channel = getattr(service, "channel", None)
        if channel is not None:
            try:
                channel.close()
            except Exception:
                pass
    if not (isinstance(result, dict) and result.get("success") is True):
        raise RuntimeError("Velociraptor query failed")
    return [r for r in result.get("results") or [] if isinstance(r, dict)]


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value.strip() else None


def _param_default(value: Any) -> Optional[Union[str, bool]]:
    """``CatalogParam.default`` is ``str | bool``: keep those, stringify anything else (never coerce 1 to True)."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, (list, dict)):
        return json.dumps(value, sort_keys=True)
    return str(value)


def _is_client(row: dict) -> bool:
    kind = row.get("type")
    return (kind.strip().lower() if isinstance(kind, str) else "") in ("", "client")


def _param_defs(row: dict) -> Dict[str, dict]:
    params = row.get("parameters")
    if not isinstance(params, list):
        return {}
    out: Dict[str, dict] = {}
    for p in params:
        if isinstance(p, dict) and isinstance(p.get("name"), str) and p["name"] and p["name"] not in out:
            out[p["name"]] = p
    return out


def _client_definitions(rows: List[dict]) -> Dict[str, dict]:
    """The collectable (CLIENT) definitions by name; a malformed row is skipped, never fatal."""
    out: Dict[str, dict] = {}
    for row in rows:
        try:
            name = row.get("name")
            if not isinstance(name, str) or name in out:
                continue
            validate_artifact_name(name)
            if not _is_client(row):
                continue
            out[name] = {"name": name, "description": _text(row.get("description")), "params": _param_defs(row)}
        except Exception:
            continue
    return out


# --- Cache, single flight ----------------------------------------------------------------------


def _clock() -> float:
    return time.monotonic()


_TTL_WARNED = False


def _ttl_seconds() -> int:
    global _TTL_WARNED
    raw = (os.getenv(TTL_ENV) or "").strip()
    if not raw:
        return DEFAULT_TTL_SECONDS
    try:
        n = int(raw)
        if n < 0:
            raise ValueError
    except ValueError:
        if not _TTL_WARNED:
            _TTL_WARNED = True
            logger.warning(f"{TTL_ENV} is not a whole number of seconds >= 0; using {DEFAULT_TTL_SECONDS}")
        return DEFAULT_TTL_SECONDS
    return min(n, MAX_TTL_SECONDS)


@dataclass(frozen=True)
class _Definitions:
    #: SHA-256 of the connector row's URL, config path and last update (never logged or returned).
    fingerprint: str
    by_name: Dict[str, dict]
    reason: Optional[str]
    expires_at: float


_DEFS: Optional[_Definitions] = None
_LOCK: Optional[asyncio.Lock] = None
_LOCK_LOOP: Optional[asyncio.AbstractEventLoop] = None


def _lock() -> asyncio.Lock:
    """One lock per event loop (a lock bound to a finished loop can't be awaited from a new one)."""
    global _LOCK, _LOCK_LOOP
    loop = asyncio.get_running_loop()
    if _LOCK is None or _LOCK_LOOP is not loop:
        _LOCK = asyncio.Lock()
        _LOCK_LOOP = loop
    return _LOCK


def _reset_cache() -> None:
    """Forget the cached definitions (tests)."""
    global _DEFS, _LOCK, _LOCK_LOOP
    _DEFS = None
    _LOCK = None
    _LOCK_LOOP = None


async def _connector_fingerprint() -> str:
    """Which Velociraptor connector the definitions were read from: a digest of its URL, config path and last
    update, through the in-process connector cache. Never raises; an unreadable row is ``"unknown"``."""
    try:
        from app.connectors.utils import get_connector_info_from_db
        from app.db.db_session import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            info = await get_connector_info_from_db("Velociraptor", session)
    except Exception:
        return "unknown"
    if not info:
        return "none"
    raw = "|".join(str(info.get(k) or "") for k in ("connector_url", "connector_api_key", "connector_last_updated"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def _read_definitions() -> Tuple[Dict[str, dict], Optional[str]]:
    """One live read, parsed: ``(by_name, degraded reason or None)``. Never raises."""
    try:
        by_name = _client_definitions(await _fetch_definitions())
    except Exception as exc:
        logger.warning(f"playbooks catalogue: Velociraptor artifact defs unavailable ({type(exc).__name__}); listing the allowlist")
        return {}, DEGRADED_REASON
    return by_name, (None if by_name else EMPTY_REASON)


async def _definitions() -> Tuple[Dict[str, dict], Optional[str]]:
    """The CLIENT definitions by name, from the cache when fresh. Callers treat the dicts as read-only."""
    global _DEFS
    ttl = _ttl_seconds()
    if ttl == 0:  # caching disabled: read every time, keep nothing
        return await _read_definitions()
    fingerprint = await _connector_fingerprint()
    state = _DEFS
    if state is not None and state.fingerprint == fingerprint and _clock() < state.expires_at:
        return state.by_name, state.reason
    async with _lock():
        state = _DEFS
        if state is not None and state.fingerprint == fingerprint and _clock() < state.expires_at:
            return state.by_name, state.reason  # another request read it while this one waited
        by_name, reason = await _read_definitions()
        lifetime = ttl if by_name else min(FAILURE_TTL_SECONDS, ttl)
        _DEFS = _Definitions(fingerprint=fingerprint, by_name=by_name, reason=reason, expires_at=_clock() + lifetime)
        return by_name, reason


async def list_collect_artifacts(
    scopes: Optional[Set[str]] = None,
    os_filter: Optional[str] = None,
    search: Optional[str] = None,
) -> ArtifactCatalogResponse:
    """The read-only collect catalogue for this caller, classified and friendly-named.

    ``scopes`` are the caller's role scopes (``{"admin"}``, ``{"analyst"}``, ``{"responder",
    "analyst"}``...). Admins/responders get every CLIENT artifact the server reports that ``collect_policy``
    lets the read-only block run; an analyst
    gets exactly the ``ANALYST_ARTIFACTS`` allowlist. When the server can't be used the listing falls
    back to the allowlist for everyone, flagged ``degraded`` with a fixed reason.
    """
    privileged = bool(scopes and (scopes & {"admin", "responder"}))

    by_name: Dict[str, dict] = {}
    reason: Optional[str] = None
    if simulate_endpoints():  # in simulate mode, skip the (possibly unreachable) live server
        source = "simulated"
    else:
        by_name, reason = await _definitions()
        source = "live" if by_name else "allowlist"
    degraded = source == "allowlist"

    # Live server list when we have it (admins see all of it); otherwise the allowlist names.
    source_names = sorted(by_name) if by_name else sorted(ANALYST_ARTIFACTS)

    os_norm = (os_filter or "").strip().lower() or None
    search_norm = (search or "").strip().lower() or None

    out: List[CatalogArtifact] = []
    for name in source_names:
        # Change actions (command/script/quarantine/remediation, agent administration) are not collectable here.
        if not is_collectable(name):
            continue
        # Analysts are held to the reviewed allowlist; admins/responders are not.
        if not privileged and name not in ANALYST_ARTIFACTS:
            continue

        os_name = _os_of(name)
        if os_norm and os_name.lower() != os_norm:
            continue
        label = _friendly_name(name)
        defn = by_name.get(name)
        description = defn["description"] if defn else None
        if (
            search_norm
            and search_norm not in name.lower()
            and search_norm not in label.lower()
            and not (description and search_norm in description.lower())
        ):
            continue

        # Which parameters the caller may set. Live: everything declared for a privileged caller, the
        # allowlist's subset of the declared ones for an analyst (an undeclared name is refused at run
        # time). Fallback and simulate: the allowlist's names, for every role.
        defined: Dict[str, dict] = defn["params"] if defn else {}
        if defn is not None and privileged:
            allowed_params = set(defined)
        elif defn is not None:
            allowed_params = set(ANALYST_ARTIFACTS.get(name, frozenset())) & set(defined)
        else:
            allowed_params = set(ANALYST_ARTIFACTS.get(name, frozenset()))
        params: List[CatalogParam] = []
        for pname in sorted(allowed_params):
            d = defined.get(pname)
            params.append(
                CatalogParam(
                    name=pname,
                    label=_humanise(pname),
                    type=_text(d.get("type")) if d else None,
                    default=_param_default(d.get("default")) if d else None,
                    description=_text(d.get("description")) if d else None,
                ),
            )
        out.append(
            CatalogArtifact(
                name=name,
                label=label,
                category=_category_of(name),
                os=os_name,
                description=description,
                parameters=params,
                analyst_allowed=name in ANALYST_ARTIFACTS,
            ),
        )

    suffix = "" if source == "live" else " from the analyst allowlist"
    return ArtifactCatalogResponse(
        success=True,
        message=f"{len(out)} collectable artifact(s){suffix}",
        artifacts=out,
        source=source,
        degraded=degraded,
        degraded_reason=reason if degraded else None,
    )
