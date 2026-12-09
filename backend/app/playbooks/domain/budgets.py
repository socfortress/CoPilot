"""RB-7: the per-run budget of indicator lookups (third-party threat-intel calls). Pure: no I/O.

A block whose ``egress`` is ``"indicator"`` (VirusTotal, OpenCTI, EPSS, SOCFortress Threat Intel) sends an indicator to a
third party on every call. Writes (25), comments (10) and Shuffle app runs (10) already have a per-run budget; a for-each
over a fetched list could otherwise send up to 200 indicators per block. Each inline lookup block and each for-each item
that calls out is one of the run's ``max_indicator_lookups()``; once they are spent nothing more is sent, and the block
(or the loop's last row) says so with ``lookup_cap_text``. The engine counts them (``services.executor._WriteBudget``).

RB-8: how many blocks run at once. A wave used to start every ready block together, each with its own database session
(often held across its upstream call), and a graph may hold 500 blocks, while the backend's whole pool is
``DB_POOL_SIZE`` + ``DB_MAX_OVERFLOW`` connections. ``max_parallel_blocks()`` bounds one run's blocks at once
(``PLAYBOOKS_MAX_PARALLEL_BLOCKS``) and ``process_parallel_limit()`` every run's together in this process
(``PLAYBOOKS_MAX_PARALLEL_BLOCKS_PROCESS``, never more than half the pool), and ``user_parallel_limit()`` one
launcher's runs together (half the process's), so one analyst's runs never hold every slot while another tenant's
blocks wait. The engine holds the slots (``services.executor``, ``services.block_slots``).
"""
from __future__ import annotations

import os
import re
from collections import Counter
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Optional

from loguru import logger

from app.playbooks.domain.shuffle import NOT_SENT_PREFIX

#: The ``NodeType.egress`` value of a block that sends an indicator to a third party.
INDICATOR_EGRESS = "indicator"

#: The environment variable that sets the budget, its default and its ceiling.
MAX_INDICATOR_LOOKUPS_ENV = "PLAYBOOKS_MAX_INDICATOR_LOOKUPS_PER_RUN"
DEFAULT_MAX_INDICATOR_LOOKUPS = 50
MAX_INDICATOR_LOOKUPS_CEILING = 1000

#: RB-8: the blocks of one run that execute at once: the environment variable, its default and its ceiling.
MAX_PARALLEL_BLOCKS_ENV = "PLAYBOOKS_MAX_PARALLEL_BLOCKS"
DEFAULT_MAX_PARALLEL_BLOCKS = 8
MAX_PARALLEL_BLOCKS_CEILING = 64
#: RB-8: the blocks of every run of this process that execute at once: the variable, its default and its ceiling.
MAX_PARALLEL_BLOCKS_PROCESS_ENV = "PLAYBOOKS_MAX_PARALLEL_BLOCKS_PROCESS"
DEFAULT_MAX_PARALLEL_BLOCKS_PROCESS = 16
MAX_PARALLEL_BLOCKS_PROCESS_CEILING = 256

_LOOKUP_CAP_RE = re.compile(r"^Not sent: a run may send at most \d+ indicators to third-party threat-intel services")


def is_indicator_lookup(node_type: Any) -> bool:
    """Whether a registered block sends an indicator to a third party (its ``egress`` is ``"indicator"``)."""
    return getattr(node_type, "egress", None) == INDICATOR_EGRESS


def indicator_lookup_types(registry: Dict[str, Any]) -> FrozenSet[str]:
    """Every registered indicator-lookup block type, read at call time."""
    return frozenset(name for name, node_type in registry.items() if is_indicator_lookup(node_type))


def max_indicator_lookups() -> int:
    """The run's lookup budget: ``PLAYBOOKS_MAX_INDICATOR_LOOKUPS_PER_RUN`` when it is a positive integer (at most
    ``MAX_INDICATOR_LOOKUPS_CEILING``), else ``DEFAULT_MAX_INDICATOR_LOOKUPS``. Read at call time; never raises."""
    raw = os.environ.get(MAX_INDICATOR_LOOKUPS_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_MAX_INDICATOR_LOOKUPS
    try:
        value = int(str(raw).strip())
    except ValueError:
        value = 0
    if value <= 0:
        logger.warning(f"{MAX_INDICATOR_LOOKUPS_ENV} is not a positive integer; using {DEFAULT_MAX_INDICATOR_LOOKUPS}")
        return DEFAULT_MAX_INDICATOR_LOOKUPS
    if value > MAX_INDICATOR_LOOKUPS_CEILING:
        logger.warning(f"{MAX_INDICATOR_LOOKUPS_ENV} is above {MAX_INDICATOR_LOOKUPS_CEILING}; using {MAX_INDICATOR_LOOKUPS_CEILING}")
        return MAX_INDICATOR_LOOKUPS_CEILING
    return value


def _positive_int_env(env: str, default: int, ceiling: int) -> int:
    """A positive integer from ``env`` (at most ``ceiling``), else ``default``: unset or blank is the default silently,
    anything else that isn't a positive integer is the default with a warning naming only the variable (never its
    value). Read at call time; never raises."""
    raw = os.environ.get(env)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        value = 0
    if value <= 0:
        logger.warning(f"{env} is not a positive integer; using {default}")
        return default
    if value > ceiling:
        logger.warning(f"{env} is above {ceiling}; using {ceiling}")
        return ceiling
    return value


def max_parallel_blocks() -> int:
    """RB-8: how many of one run's blocks execute at once: ``PLAYBOOKS_MAX_PARALLEL_BLOCKS`` when it is a positive
    integer (at most ``MAX_PARALLEL_BLOCKS_CEILING``), else ``DEFAULT_MAX_PARALLEL_BLOCKS``. Never raises."""
    return _positive_int_env(MAX_PARALLEL_BLOCKS_ENV, DEFAULT_MAX_PARALLEL_BLOCKS, MAX_PARALLEL_BLOCKS_CEILING)


def process_parallel_limit(pool_connections: Optional[int] = None) -> int:
    """RB-8: how many blocks of every run of this process execute at once: ``PLAYBOOKS_MAX_PARALLEL_BLOCKS_PROCESS``
    when it is a positive integer (at most ``MAX_PARALLEL_BLOCKS_PROCESS_CEILING``), else
    ``DEFAULT_MAX_PARALLEL_BLOCKS_PROCESS``; and, given the database pool's size (``pool_connections``: pool plus
    overflow), never more than half of it (at least 1), so playbooks never take the whole pool. Never raises."""
    value = _positive_int_env(MAX_PARALLEL_BLOCKS_PROCESS_ENV, DEFAULT_MAX_PARALLEL_BLOCKS_PROCESS, MAX_PARALLEL_BLOCKS_PROCESS_CEILING)
    if isinstance(pool_connections, int) and not isinstance(pool_connections, bool) and pool_connections > 0:
        bound = max(1, pool_connections // 2)
        if bound < value:
            logger.info(f"{MAX_PARALLEL_BLOCKS_PROCESS_ENV}: using {bound}, half of the database pool")
            return bound
    return value


def user_parallel_limit(process_limit: int) -> int:
    """RB-8: how many blocks of one launcher's runs execute at once in this process: half the process's cap
    (``process_limit``), at least 1, so one analyst's runs (of whatever customer) leave slots for everyone else's. Pure."""
    if not isinstance(process_limit, int) or isinstance(process_limit, bool) or process_limit < 1:
        return 1
    return max(1, process_limit // 2)


def lookup_cap_text(limit: int) -> str:
    """The fixed text of a lookup the run's budget refused (nothing was sent)."""
    return f"{NOT_SENT_PREFIX}a run may send at most {limit} indicators to third-party threat-intel services"


def is_lookup_cap_text(text: Any) -> bool:
    """Whether ``text`` is ``lookup_cap_text`` (whatever its limit), or a loop's cap note built from it."""
    return isinstance(text, str) and _LOOKUP_CAP_RE.match(text) is not None


def lookup_blocks_by_type(graph: Any, registry: Dict[str, Any]) -> Dict[str, int]:
    """How many indicator-lookup blocks a graph has, by type (a for-each block counts once here, per item at run time)."""
    counts: Counter = Counter(n.type for n in getattr(graph, "nodes", None) or [] if is_indicator_lookup(registry.get(n.type)))
    return dict(sorted(counts.items()))
