"""
What the Wazuh manager holds, read only: its own rule and decoder files (``etc/rules``, ``etc/decoders``), the content
of those a release ever named, its version and whether it runs a cluster, and the rules CoPilot's "disable rule"
recorded. Nothing here writes to the manager.

The content is read exactly (``raw=true``), never through ``send_get_request``, which decodes the body as text. A file
the manager lists but can't serve reads as unknown, never as absent.
"""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

import requests
from loguru import logger
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from app.blocking import run_blocking
from app.connectors.utils import get_connector_info_from_db
from app.connectors.wazuh_manager.models.rules import DisabledRule
from app.connectors.wazuh_manager.utils.universal import WAZUH_REQUEST_TIMEOUT
from app.connectors.wazuh_manager.utils.universal import create_wazuh_manager_client
from app.connectors.wazuh_manager.utils.universal import get_cluster_status
from app.connectors.wazuh_manager.utils.universal import invalidate_wazuh_token_cache
from app.connectors.wazuh_manager.utils.universal import send_get_request
from app.db.db_session import AsyncSessionLocal
from app.wazuh_rule_packs.domain.bundle import lf
from app.wazuh_rule_packs.domain.classify import Inventory
from app.wazuh_rule_packs.domain.classify import ManagerFile

CONNECTOR = "Wazuh-Manager"
KINDS = {"etc/rules": "/rules/files", "etc/decoders": "/decoders/files"}
PAGE = 500
MAX_LISTED = 5000  # per directory
MISSING_CODES = frozenset({1006, 1415, 1503})  # no such path, rules file, decoders file
READ_CONCURRENCY = 8


class InventoryError(Exception):
    pass


@dataclass(frozen=True)
class ManagerSnapshot:
    inventory: Inventory
    version: Optional[str]
    cluster_enabled: Optional[bool]


def _items(response: dict) -> Tuple[List[dict], int]:
    data = (response.get("data") or {}).get("data") or {}
    items = data.get("affected_items")
    total = data.get("total_affected_items")
    if not isinstance(items, list) or not isinstance(total, int):
        raise InventoryError("the Wazuh API's answer has no list of files")
    return [i for i in items if isinstance(i, dict)], total


async def list_names(directory: str) -> List[str]:
    """The file names in one of the manager's own directories (``etc/rules`` or ``etc/decoders``)."""
    names: List[str] = []
    offset = 0
    while offset < MAX_LISTED:
        response = await send_get_request(
            endpoint=KINDS[directory],
            params={"relative_dirname": directory, "limit": PAGE, "offset": offset},
            connector_name=CONNECTOR,
        )
        if not response.get("success"):
            raise InventoryError(f"the Wazuh API didn't list {directory}")
        items, total = _items(response)
        names += [i["filename"] for i in items if i.get("relative_dirname") == directory and isinstance(i.get("filename"), str)]
        offset += len(items)
        if not items or offset >= total:
            break
    return names


def _envelope_codes(body: bytes) -> Set[int]:
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return set()
    if not isinstance(data, dict):
        return set()
    codes = {data["code"]} if isinstance(data.get("code"), int) else set()
    failed = (data.get("data") or {}).get("failed_items") if isinstance(data.get("data"), dict) else None
    for item in failed or []:
        code = ((item or {}).get("error") or {}).get("code") if isinstance(item, dict) else None
        if isinstance(code, int):
            codes.add(code)
    return codes


async def read_file(directory: str, name: str) -> Tuple[str, Optional[bytes]]:
    """("ok", bytes), ("missing", None) or ("error", None): one file's exact content."""
    async with AsyncSessionLocal() as session:
        attributes = await get_connector_info_from_db(CONNECTOR, session)
    if not attributes or not attributes.get("connector_url"):
        return "error", None
    url = f"{attributes['connector_url']}{KINDS[directory]}/{name}"
    for attempt in (1, 2):
        headers = await create_wazuh_manager_client(CONNECTOR)
        if not headers:
            return "error", None
        try:
            response = await run_blocking(
                requests.get,
                url,
                headers=dict(headers),
                params={"raw": "true", "relative_dirname": directory},
                verify=False,
                timeout=WAZUH_REQUEST_TIMEOUT,
            )
        except Exception as e:  # noqa: BLE001 - a read failure, never an absence
            logger.warning(f"Wazuh rule packs: {directory}/{name} couldn't be read ({type(e).__name__})")
            return "error", None
        if response.status_code == 401 and attempt == 1:
            await invalidate_wazuh_token_cache(CONNECTOR)
            continue
        if response.status_code == 200 and not response.headers.get("Content-Type", "").startswith("application/json"):
            return "ok", response.content
        if _envelope_codes(response.content) & MISSING_CODES:
            return "missing", None
        return "error", None
    return "error", None


async def _disabled_rule_ids() -> FrozenSet[int]:
    """
    The rules CoPilot's "disable rule" recorded. No migration creates ``disabledrule``, so a database made by Alembic
    alone has no such table: there, as on any database error, none counts as disabled (an edited file then reads as
    edited), never a failed read of the whole manager.
    """
    try:
        async with AsyncSessionLocal() as session:
            rows = (await session.execute(select(DisabledRule.rule_id))).scalars().all()
    except SQLAlchemyError as e:
        logger.warning(f"Wazuh rule packs: the disabled rules can't be read ({type(e).__name__}); none counts as disabled")
        return frozenset()
    return frozenset(int(r) for r in rows if isinstance(r, str) and r.strip().isdigit())


async def _version() -> Optional[str]:
    response = await send_get_request(endpoint="/", connector_name=CONNECTOR)
    version = ((response.get("data") or {}).get("data") or {}).get("api_version") if response.get("success") else None
    return version if isinstance(version, str) and len(version) <= 32 else None


async def _cluster_enabled() -> Optional[bool]:
    response = await get_cluster_status(CONNECTOR)
    enabled = ((response.get("data") or {}).get("data") or {}).get("enabled") if response.get("success") else None
    return {"yes": True, "no": False}.get(enabled) if isinstance(enabled, str) else None


async def read_manager(released: Iterable[Tuple[str, str]]) -> ManagerSnapshot:
    """
    The manager's files, the content of those named in RELEASED ((dir, name) a release ever gave a file), the rules
    CoPilot disabled, the version and the cluster switch. InventoryError when the files can't be listed.
    """
    listed: Dict[Tuple[str, str], None] = {}
    for directory in KINDS:
        for name in await list_names(directory):
            listed[(directory, name)] = None
    released = set(released)
    wanted = [key for key in listed if key in released]
    semaphore = asyncio.Semaphore(READ_CONCURRENCY)

    async def read(key: Tuple[str, str]) -> Tuple[Tuple[str, str], Optional[str]]:
        async with semaphore:
            state, content = await read_file(*key)
        # A file deleted between the list and the read is listed, unreadable: the next read settles it
        return key, hashlib.sha256(lf(content)).hexdigest() if state == "ok" and content is not None else None

    hashes = dict(await asyncio.gather(*(read(key) for key in wanted)))
    # Files no release ever named are only listed: their content is never read (None: not compared)
    files = {key: ManagerFile(name=key[1], dir=key[0], sha256_lf=hashes.get(key)) for key in listed}
    version, cluster = await _version(), await _cluster_enabled()
    return ManagerSnapshot(
        inventory=Inventory(files=files, disabled_rule_ids=await _disabled_rule_ids()),
        version=version,
        cluster_enabled=cluster,
    )


async def read_one(directory: str, name: str) -> Tuple[str, Optional[bytes]]:
    """One file's content for a diff."""
    if directory not in KINDS:
        return "error", None
    return await read_file(directory, name)
