"""PB-5: a Prompt block nobody answers expires. Pure: no I/O.

A change action's approval expires after ``APPROVAL_TTL_MINUTES`` (R15); a prompt used to wait for ever, so an abandoned
run sat in "Waiting for me" for weeks and never finished. A prompt now expires ``prompt_ttl_hours()`` after it began
waiting (``PLAYBOOKS_PROMPT_TTL_HOURS``, default 24, at most 720, read at call time): its row settles ``expired`` with
``expired_summary``, the blocks after it are skipped with ``PROMPT_EXPIRED_SKIP`` (a Decision on its answer never sees
one, an optional reader never reads its default), nothing runs, and the run finishes once nothing else is open.

The reference time is when the prompt began waiting (``awaiting_since``, stamped by ``runs.mark_node_prompting``), else
when it was claimed (``started_at``, a row from before PB-5), else the run's launch. Stale means strictly past the
deadline, as for approvals. The expiry is enforced where approvals expire (``services.executor``): a run read, a listing
and an answer, which is refused with ``PROMPT_EXPIRED_REFUSAL``.

The fixed texts are mirrored by the frontend (``components/responseBuilder/promptExpiry.ts``), pinned by a drift test:
keep each on one line.
"""
from __future__ import annotations

from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from app.playbooks.domain.budgets import _positive_int_env
from app.playbooks.domain.nodes import REGISTRY

PROMPT_TTL_ENV = "PLAYBOOKS_PROMPT_TTL_HOURS"
DEFAULT_PROMPT_TTL_HOURS = 24
MAX_PROMPT_TTL_HOURS = 720

#: The expired prompt's summary (its run-log line); ``{window}`` is ``window_text`` of the hours in force.
PROMPT_EXPIRED_SUMMARY = "Expired — not answered within {window}"
#: The 409 an answer to an expired prompt gets. Nothing is answered and nothing runs.
PROMPT_EXPIRED_REFUSAL = "This prompt expired before anyone answered it, so nothing after it ran. Re-launch the playbook to ask again"
#: Why a block after an expired prompt was skipped.
PROMPT_EXPIRED_SKIP = "Skipped: the prompt before it expired without an answer"
#: The audited reason code of a refused answer.
PROMPT_EXPIRED_CODE = "prompt_expired"
#: A prompt past its window on an interrupted run (nothing on a frozen run expires): what the queue and the card say.
PROMPT_PAST_WINDOW_NOTICE = "Past its answer window — resuming the run will expire it; cancel the run to close it"


def prompt_ttl_hours() -> int:
    """How long a prompt waits for an answer, in hours: ``PLAYBOOKS_PROMPT_TTL_HOURS`` when it is a positive integer (at
    most ``MAX_PROMPT_TTL_HOURS``), else ``DEFAULT_PROMPT_TTL_HOURS``. Read at call time; never raises."""
    return _positive_int_env(PROMPT_TTL_ENV, DEFAULT_PROMPT_TTL_HOURS, MAX_PROMPT_TTL_HOURS)


def window_text(hours: int) -> str:
    """'1 hour' or 'N hours'."""
    return "1 hour" if int(hours) == 1 else f"{int(hours)} hours"


def expired_summary(hours: int) -> str:
    """The summary an expired prompt is settled with: 'Expired — not answered within 24 hours'."""
    return PROMPT_EXPIRED_SUMMARY.format(window=window_text(hours))


def _naive(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


def prompt_waiting_since(awaiting_since: Any, started_at: Any, created_at: Any) -> Optional[datetime]:
    """When a prompt began waiting (naive UTC): ``awaiting_since``, else ``started_at``, else the run's launch."""
    for value in (awaiting_since, started_at, created_at):
        naive = _naive(value)
        if naive is not None:
            return naive
    return None


def prompt_deadline(awaiting_since: Any, started_at: Any, created_at: Any, hours: int) -> Optional[datetime]:
    """When a prompt expires (naive UTC), or None when no reference time is known (it never expires then)."""
    reference = prompt_waiting_since(awaiting_since, started_at, created_at)
    if reference is None:
        return None
    return reference + timedelta(hours=int(hours))


def prompt_row_is_stale(node: Any, run: Any, now_naive: datetime, hours: int) -> bool:
    """Whether this row is a prompt still waiting past its deadline (strictly)."""
    if getattr(node, "status", None) != "awaiting_prompt":
        return False
    deadline = prompt_deadline(
        getattr(node, "awaiting_since", None),
        getattr(node, "started_at", None),
        getattr(run, "created_at", None),
        hours,
    )
    return deadline is not None and now_naive > deadline


def prompt_expiry_view(node: Any, run: Any, now_naive: datetime, hours: int) -> Tuple[Optional[datetime], Optional[int], bool]:
    """For an open prompt's row: when it expires (naive UTC), the seconds left by the server's clock (never below 0) and
    whether it is past its window (``prompt_row_is_stale``). ``(None, None, False)`` for any other row, or one with no
    reference time. A prompt past its window is only ever shown on a frozen (interrupted) run: a read of any other run
    settles it ``expired`` first."""
    if getattr(node, "status", None) != "awaiting_prompt":
        return None, None, False
    deadline = prompt_deadline(
        getattr(node, "awaiting_since", None),
        getattr(node, "started_at", None),
        getattr(run, "created_at", None),
        hours,
    )
    if deadline is None:
        return None, None, False
    return deadline, max(0, int((deadline - now_naive).total_seconds())), now_naive > deadline


def stale_prompt_ids(nodes: Optional[Iterable[Any]], run: Any, now_naive: datetime, hours: int) -> List[str]:
    """The ids of a run's prompts still waiting past their deadline."""
    return [n.node_id for n in (nodes or []) if prompt_row_is_stale(n, run, now_naive, hours)]


def is_prompt_type(node_type: Any) -> bool:
    """Whether ``node_type`` is a Prompt block (its registry risk is 'prompt')."""
    return getattr(REGISTRY.get(str(node_type or "")), "risk", None) == "prompt"
