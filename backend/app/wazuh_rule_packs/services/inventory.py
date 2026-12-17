"""
What the Wazuh manager holds, read only: its own rule and decoder files (``etc/rules``, ``etc/decoders``), the content
of those a release ever named, its version and whether it runs a cluster, and the rules CoPilot's "disable rule"
recorded. Nothing here writes to the manager.

The manager is reached through ``WazuhRulesetApi`` (the ruleset transaction's adapter), so the packs tab, the preview
and the deploy read it one way, and tests give them a fake. Content is read exactly (``raw=true``); a file the manager
lists but can't serve reads as unknown, never as absent.
"""

import hashlib
from dataclasses import dataclass
from dataclasses import field
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import Optional
from typing import Tuple

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from app.connectors.wazuh_manager.models.rules import DisabledRule
from app.connectors.wazuh_manager.services.ruleset_api import DECODERS_DIR
from app.connectors.wazuh_manager.services.ruleset_api import RULES_DIR
from app.connectors.wazuh_manager.services.ruleset_api import RawRead
from app.connectors.wazuh_manager.services.ruleset_api import RulesetApiError
from app.connectors.wazuh_manager.services.ruleset_api import WazuhRulesetApi
from app.connectors.wazuh_manager.services.ruleset_api import gather_limited
from app.db.db_session import AsyncSessionLocal
from app.wazuh_rule_packs.domain.bundle import lf
from app.wazuh_rule_packs.domain.classify import Inventory
from app.wazuh_rule_packs.domain.classify import ManagerFile

DIRECTORIES = (RULES_DIR, DECODERS_DIR)
READ_CONCURRENCY = 8

# The manager's files couldn't be listed
InventoryError = RulesetApiError


@dataclass(frozen=True)
class ManagerSnapshot:
    inventory: Inventory
    version: Optional[str]
    cluster_enabled: Optional[bool]
    contents: Dict[Tuple[str, str], RawRead] = field(default_factory=dict)  # with keep_contents: every file read


async def _disabled_rule_ids() -> FrozenSet[int]:
    """
    The rules CoPilot's "disable rule" recorded (``disabledrule``). A database error reading them counts none as
    disabled (an edited file then reads as edited), never a failed read of the whole manager.
    """
    try:
        async with AsyncSessionLocal() as session:
            rows = (await session.execute(select(DisabledRule.rule_id))).scalars().all()
    except SQLAlchemyError as e:
        logger.warning(f"Wazuh rule packs: the disabled rules can't be read ({type(e).__name__}); none counts as disabled")
        return frozenset()
    return frozenset(int(r) for r in rows if isinstance(r, str) and r.strip().isdigit())


async def read_manager(released: Iterable[Tuple[str, str]], api=None, keep_contents: bool = False) -> ManagerSnapshot:
    """
    The manager's files, the content of those named in RELEASED ((dir, name) a release ever gave a file), the rules
    CoPilot disabled, the version and the cluster switch. KEEP_CONTENTS: the files read are returned too (a deploy's
    preview diffs them and records what they held). InventoryError when the files can't be listed.
    """
    api = api or WazuhRulesetApi()
    listed: Dict[Tuple[str, str], None] = {}
    for directory in DIRECTORIES:
        for name in await api.list_files(directory):
            listed[(directory, name)] = None
    released = set(released)
    wanted = [key for key in listed if key in released]
    reads = await gather_limited([api.read(*key) for key in wanted], READ_CONCURRENCY)
    contents = dict(zip(wanted, reads))
    # A file deleted between the list and the read is listed, unreadable: the next read settles it
    hashes = {
        key: hashlib.sha256(lf(read.content)).hexdigest() if read.state == "ok" and read.content is not None else None
        for key, read in contents.items()
    }
    # Files no release ever named are only listed: their content is never read (None: not compared)
    files = {key: ManagerFile(name=key[1], dir=key[0], sha256_lf=hashes.get(key)) for key in listed}
    version, cluster = await api.version(), await api.cluster_enabled()
    return ManagerSnapshot(
        inventory=Inventory(files=files, disabled_rule_ids=await _disabled_rule_ids()),
        version=version,
        cluster_enabled=cluster,
        contents=contents if keep_contents else {},
    )


async def read_one(directory: str, name: str, api=None) -> Tuple[str, Optional[bytes]]:
    """One file's content for a diff: ("ok", bytes), ("missing", None) or ("error", None)."""
    if directory not in DIRECTORIES:
        return "error", None
    read = await (api or WazuhRulesetApi()).read(directory, name)
    return read.state, read.content
