"""The approvals queue (R22): every change action awaiting approval that the caller may decide, or that they asked for.

``scope=decidable`` lists the blocks the caller may approve or deny right now, across runs and launchers, within their
customers: the same rules the approve route applies (``can_view_run`` then ``can_decide_node``'s rules, R13), never a
second definition. Its role test runs first and needs no query (an analyst decides no endpoint change), then the caller's
customers (``scoped_customer_codes``: none assigned is an empty list and no query). ``scope=mine`` lists the blocks of
runs the caller launched, each with an honest ``can_decide``.

Read-only but for R15's expiry: approvals past their TTL are settled ``expired`` (a guarded UPDATE each) and never
listed, so a dead approval is never offered, and their deferred downstream settles in the background (never a resume
inline, never an execution).

Bounded reads, never one per run or per host: the candidates come a page at a time (one query each, keyset-paged, newest
first), and each page's blocks are judged together (``can_decide_nodes``: the role test with no query, the customer
check memoized per request, every target host of the page resolved in one statement per hundred hosts). Paging goes on
until more than ``MAX_APPROVALS`` items are found or ``MAX_SCANNED_ROWS`` candidates were read, so blocks the caller
can't decide (a host not enrolled for the run's customer, say) never push decidable ones out of the answer;
``truncated`` says when more may exist. The decidable read leaves out, in SQL, runs that can never be decided (finished
or interrupted).

The answer carries the record as stored: the exact queued inputs, their untrusted provenance and the queue-time target
snapshot (R15's host shape or SH3's Shuffle shape); nothing is read live from Velociraptor or Shuffle, and nothing secret
is stored there to begin with.

RB-9: open prompts (Prompt blocks ``awaiting_prompt``) are listed apart, in ``prompts`` (``kind`` 'prompt'), whatever the
approvals part says (an analyst decides no endpoint change but answers their own prompts). ``can_answer`` is the respond
route's own rule (``can_answer_prompt``: the launcher, an admin, a responder with the run's customer) on a run that isn't
frozen. ``scope=decidable`` lists only the prompts the caller may answer; ``scope=mine`` the open prompts of runs the
caller launched (an interrupted or stale run's with ``can_answer`` False and ``needs_resume``). Never a prompt of a
cancelled, failed or completed run. PB-5: a prompt past its answer window (``PLAYBOOKS_PROMPT_TTL_HOURS``,
``domain.prompt_expiry``) is never listed and is settled ``expired`` like a stale approval (its downstream skipped in the
background), only on a run the caller may view; nothing else is settled or resumed. ``prompt_count``
(the answerable listed prompts) is kept apart from the approvals, whose ``message`` and count are unchanged.

RB-28: a row the caller may not view (``can_view_run``: a launcher who lost the run's customer or no longer sees its
alert, a namesake of a deleted launcher, a responder without the alert's tags) is never listed, in either scope, for
approvals and prompts alike; each page's alerts are judged in one read (``run_access.visible_alert_ids``). A page can
therefore list fewer rows than it scanned.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from loguru import logger

from app.auth.models.users import User
from app.middleware.customer_access import scoped_customer_codes
from app.playbooks.domain.block_names import names_by_id
from app.playbooks.domain.block_names import untrusted_sources
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.prompt_expiry import prompt_expiry_view
from app.playbooks.domain.prompt_expiry import prompt_row_is_stale
from app.playbooks.domain.prompt_expiry import prompt_ttl_hours
from app.playbooks.domain.prompt_expiry import prompt_waiting_since
from app.playbooks.domain.taint import compute_output_taint
from app.playbooks.domain.taint import untrusted_input_sources
from app.playbooks.schema.playbooks import ApprovalItemOut
from app.playbooks.schema.playbooks import ApprovalsResponse
from app.playbooks.schema.playbooks import PlaybookGraph
from app.playbooks.schema.playbooks import PromptItemOut
from app.playbooks.services import run_access
from app.playbooks.services import runs
from app.playbooks.services.executor import approval_deadline
from app.playbooks.services.executor import expire_stale_approvals_in
from app.playbooks.services.executor import mode_mismatch
from app.playbooks.services.run_access import can_answer_prompt
from app.playbooks.services.run_access import can_decide_nodes
from app.playbooks.services.run_access import can_view_run
from app.playbooks.services.run_access import change_types_user_may_decide
from app.playbooks.services.run_access import launcher_matches
from app.playbooks.services.run_access import listing_scope
from app.time_utils import now_utc

#: The most approvals one answer lists (newest first); ``truncated`` says when more matched.
MAX_APPROVALS = 200
#: The most candidate rows one answer reads (in pages of ``2 * MAX_APPROVALS``) looking for the ones it lists.
MAX_SCANNED_ROWS = 2000
#: RB-9: the most open prompts one answer lists (newest first); ``prompts_truncated`` says when more matched.
MAX_PROMPTS = 200
SCOPES = ("decidable", "mine")

#: Why a decidable queue is empty because of who the caller is (fixed texts).
NO_ROLE = "Your role can't decide endpoint changes: an admin or a responder decides them."
NO_CUSTOMERS = "You have no customers assigned, so there are no approvals for you to decide."


def _iso_z(dt: Optional[datetime]) -> Optional[str]:
    """A naive UTC time as ISO with milliseconds and a Z (the run routes' format)."""
    if dt is None:
        return None
    if getattr(dt, "tzinfo", None) is not None:
        dt = dt.replace(tzinfo=None)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _dict(value: Any) -> Optional[Dict[str, Any]]:
    return value if isinstance(value, dict) else None


def _pending(node: Any) -> Dict[str, Any]:
    data = node.data if isinstance(getattr(node, "data", None), dict) else {}
    pending = data.get("pending_inputs")
    return pending if isinstance(pending, dict) else {}


def _host(node: Any) -> str:
    """The target host as the approve route reads it from the queued inputs."""
    return str(_pending(node).get("hostname") or "").strip()


def untrusted_provenance(data: Any) -> Optional[Dict[str, Any]]:
    """Each queued input carrying fetched (untrusted) data → where it came from, merged per input from the stored
    provenance: the named origin (``{block_id, block_name, block_type}``, ``untrusted_sources``) when the graph named it,
    else the source block id (``untrusted_inputs``). None when nothing is untrusted. Pure."""
    if not isinstance(data, dict):
        return None
    ids = data.get("untrusted_inputs") if isinstance(data.get("untrusted_inputs"), dict) else {}
    sources = data.get("untrusted_sources") if isinstance(data.get("untrusted_sources"), dict) else {}
    out: Dict[str, Any] = {}
    for key, block_id in ids.items():
        origin = sources.get(key)
        out[str(key)] = dict(origin) if isinstance(origin, dict) else block_id
    for key, origin in sources.items():
        if str(key) not in out and isinstance(origin, dict):
            out[str(key)] = dict(origin)
    return out or None


def _item(
    user: User,
    run: Any,
    node: Any,
    now_naive: datetime,
    names: Dict[str, str],
    playbook_name: Optional[str],
    can_decide: bool,
    can_withdraw: bool,
    mode_changed: Optional[str],
) -> ApprovalItemOut:
    """One queue entry from a block's row and its run's row. Pure."""
    awaiting = getattr(node, "awaiting_since", None) or getattr(run, "created_at", None)
    deadline = approval_deadline(getattr(node, "awaiting_since", None), getattr(run, "created_at", None))
    expires_in = max(0, int((deadline - now_naive).total_seconds())) if deadline is not None else None
    data = node.data if isinstance(getattr(node, "data", None), dict) else {}
    return ApprovalItemOut(
        run_id=run.run_uuid,
        node_id=node.node_id,
        node_type=node.node_type,
        node_name=names.get(node.node_id),
        playbook_name=playbook_name,
        alert_id=run.alert_id,
        customer_code=run.customer_code,
        requested_by=run.created_by,
        self_requested=launcher_matches(user, run),
        simulated=bool(getattr(run, "simulated", False)),
        awaiting_since=_iso_z(awaiting) or "",
        expires_in_seconds=expires_in,
        approval_expires_at=_iso_z(deadline),
        pending_inputs=_dict(data.get("pending_inputs")),
        untrusted_inputs=untrusted_provenance(data),
        target_snapshot=_dict(getattr(node, "target_snapshot", None)),
        can_decide=can_decide,
        can_withdraw=can_withdraw,
        mode_changed=mode_changed,
    )


async def list_approvals(user: User, session: Any, scope: str = "decidable") -> ApprovalsResponse:
    """The approvals queue for ``user`` (see the module docstring): the change actions (``approvals``) and, apart, the
    open prompts (``prompts``, RB-9). ``session`` is the request's, used for the customer-access and host reads; the
    candidate queries and the expiry open their own sessions."""
    if scope not in SCOPES:
        scope = "decidable"
    res = await _list_changes(user, session, scope)
    prompts, more = await _list_prompts(user, session, scope)
    res.prompts = prompts
    res.prompt_count = sum(1 for p in prompts if p.can_answer)
    res.prompts_truncated = more
    return res


async def _list_changes(user: User, session: Any, scope: str) -> ApprovalsResponse:
    """The change actions of the queue (R22), exactly as before RB-9: the role and customer gates, the expiry, the
    frozen and terminal checks, the decision batch, the message and the truncation."""
    if scope == "decidable":
        types = change_types_user_may_decide(user)
        if not types:
            return ApprovalsResponse(message="No approvals", empty_reason=NO_ROLE)
        codes = await scoped_customer_codes(user, None, session)
        if codes == []:
            return ApprovalsResponse(message="No approvals", empty_reason=NO_CUSTOMERS)
        # A finished or interrupted run is never decidable: left out in SQL, so it never takes a candidate's place.
        filters: Dict[str, Any] = {"customer_codes": codes, "node_types": types, "exclude_run_statuses": runs.FROZEN_RUN_STATUSES}
    else:
        filters = {"created_by": user.username, "exclude_run_statuses": runs.TERMINAL_RUN_STATUSES}

    cap = MAX_APPROVALS
    page_rows = max(1, 2 * cap)
    now_naive = now_utc().replace(tzinfo=None)
    minutes = runs.stale_run_minutes()
    viewable: Dict[Tuple[bool, Optional[str], Optional[int]], bool] = {}
    items: List[ApprovalItemOut] = []
    stale_runs: Set[str] = set()
    scanned = 0
    before = None
    more = False
    while True:
        limit = min(page_rows, MAX_SCANNED_ROWS - scanned)
        if limit <= 0:
            break
        # One row past the page says whether another page exists (so truncated is never claimed for nothing).
        rows = await runs.list_awaiting_approvals(**filters, limit=limit + 1, before=before)
        more = len(rows) > limit
        rows = rows[:limit]
        scanned += len(rows)
        if rows:
            before = runs.awaiting_key(*rows[-1])
        await _prime_alerts(user, session, rows)
        items.extend(await _page(user, session, scope, rows, now_naive, minutes, viewable, stale_runs))
        if len(items) > cap or not more:
            break
    if stale_runs:
        # R15: approvals past their TTL settle 'expired' now (their downstream in the background). They are never
        # listed, even when another reader's guarded expiry won the race.
        await expire_stale_approvals_in(sorted(stale_runs))
    truncated = len(items) > cap or more
    items = items[:cap]
    message = f"{len(items)} approval(s)" if items else "No approvals"
    return ApprovalsResponse(message=message, approvals=items, truncated=truncated)


async def _page(
    user: User,
    session: Any,
    scope: str,
    rows: List[Tuple[Any, Any]],
    now_naive: datetime,
    minutes: int,
    viewable: Dict[Tuple[bool, Optional[str], Optional[int]], bool],
    stale_runs: Set[str],
) -> List[ApprovalItemOut]:
    """The queue entries of one page of candidate rows, in order: the rows the caller may not view dropped first (RB-28,
    in both scopes, never expired by this read), the stale ones set aside for expiry (never listed), the rest judged
    together (one batched decision for the whole page). ``viewable`` memoizes ``can_view_run`` per (is the launcher, customer, alert)."""
    fresh: List[Tuple[Any, Any, bool]] = []
    for node, run in rows:
        # RB-28: a row the caller may not view is never listed, whatever the scope (a frozen one included), and judged
        # before the expiry below, so a caller's read never settles a run they may not view (its viewers and the reaper do).
        view_key = (launcher_matches(user, run), run.customer_code, run.alert_id)
        if view_key not in viewable:
            try:
                viewable[view_key] = bool(await can_view_run(user, run, session))
            except Exception:
                viewable[view_key] = False
        if not viewable[view_key]:
            continue
        deadline = approval_deadline(getattr(node, "awaiting_since", None), getattr(run, "created_at", None))
        if deadline is not None and now_naive > deadline:
            stale_runs.add(run.run_uuid)
            continue
        # R18: an interrupted run, or a running one a restart left behind, can't be decided until a person resumes it.
        # RB-5: a cancelled, failed or finished run is never decidable (the SQL filter leaves them out already).
        eligible = not runs.run_is_frozen(run, now_naive, minutes) and run.status not in runs.TERMINAL_RUN_STATUSES
        fresh.append((node, run, eligible))
    judged = [(run, REGISTRY.get(node.node_type), _host(node)) for node, run, eligible in fresh if eligible]
    verdicts: List[bool] = []
    if judged:
        try:
            verdicts = await can_decide_nodes(user, judged, session)
        except Exception:
            verdicts = [False] * len(judged)
    verdict_iter = iter(verdicts)

    names_cache: Dict[str, Dict[str, str]] = {}
    playbook_cache: Dict[str, Optional[str]] = {}
    items: List[ApprovalItemOut] = []
    for node, run, eligible in fresh:
        can_decide = bool(next(verdict_iter, False)) if eligible else False
        if scope == "decidable" and not can_decide:
            continue
        if run.run_uuid not in names_cache:
            try:
                names_cache[run.run_uuid] = runs.snapshot_block_names(run)
            except Exception:
                names_cache[run.run_uuid] = {}
            try:
                playbook_cache[run.run_uuid] = runs.snapshot_playbook_name(run)
            except Exception:
                playbook_cache[run.run_uuid] = None
        try:
            changed = mode_mismatch(run)
        except Exception:
            changed = None
        can_withdraw = launcher_matches(user, run) and run.status not in runs.TERMINAL_RUN_STATUSES
        try:
            items.append(
                _item(
                    user,
                    run,
                    node,
                    now_naive,
                    names_cache[run.run_uuid],
                    playbook_cache[run.run_uuid],
                    can_decide,
                    can_withdraw,
                    changed,
                ),
            )
        except Exception as exc:  # one unreadable row never blanks the queue
            logger.warning(f"approvals queue: a row could not be listed ({type(exc).__name__})")
    return items


async def _prime_alerts(user: User, session: Any, rows: List[Tuple[Any, Any]]) -> None:
    """RB-28: judge a page's alerts in one read (``run_access.visible_alert_ids``, memoized in the session) before its
    rows are checked one by one. Best effort: a failure here only means each row is judged on its own."""
    ids = {run.alert_id for _node, run in rows if getattr(run, "alert_id", None) is not None}
    if not ids:
        return
    try:
        await run_access.visible_alert_ids(user, sorted(ids), session)
    except Exception:
        pass


# --- RB-9: open prompts -------------------------------------------------------------------------------------------


async def _prompt_filters(user: User, session: Any, scope: str) -> Dict[str, Any]:
    """The candidate narrowing for ``scope``. mine: the caller's own runs, never a terminal one. decidable: what
    ``can_answer_prompt`` could say yes to (``listing_scope``: every run for an admin; a responder's own runs or their
    customers' runs; anyone else's own runs), never a frozen run. A prefilter only: each row is judged afterwards."""
    if scope == "mine":
        return {"created_by": user.username, "exclude_run_statuses": runs.TERMINAL_RUN_STATUSES}
    filters: Dict[str, Any] = {"exclude_run_statuses": runs.FROZEN_RUN_STATUSES}
    kind = listing_scope(user)
    if kind == "all":
        return filters
    if kind == "customers":
        codes = await scoped_customer_codes(user, None, session)
        if codes is None:  # deployment-wide: no narrowing
            return filters
        # [] (no customer assigned) narrows to the caller's own runs: an empty filter never widens a read.
        filters["created_by"] = user.username
        filters["or_customer_codes"] = list(codes)
        return filters
    filters["created_by"] = user.username
    return filters


async def _list_prompts(user: User, session: Any, scope: str) -> Tuple[List[PromptItemOut], bool]:
    """The open prompts for ``user`` (see the module docstring), newest first, at most ``MAX_PROMPTS``, and whether more
    may exist. Keyset-paged like the approvals. PB-5: a prompt past its answer window is never listed; it is settled
    ``expired`` (``expire_stale_approvals_in``, its downstream in the background) once the page is read, only when the
    caller may view its run."""
    filters = await _prompt_filters(user, session, scope)
    cap = MAX_PROMPTS
    page_rows = max(1, 2 * cap)
    now_naive = now_utc().replace(tzinfo=None)
    minutes = runs.stale_run_minutes()
    hours = prompt_ttl_hours()
    answerable: Dict[Tuple[bool, Optional[str], Optional[int]], bool] = {}
    caches: Dict[str, Dict[str, Any]] = {}
    stale_runs: Set[str] = set()
    items: List[PromptItemOut] = []
    scanned = 0
    before = None
    more = False
    while True:
        limit = min(page_rows, MAX_SCANNED_ROWS - scanned)
        if limit <= 0:
            break
        # One row past the page says whether another page exists.
        rows = await runs.list_awaiting_prompts(**filters, limit=limit + 1, before=before)
        more = len(rows) > limit
        rows = rows[:limit]
        scanned += len(rows)
        if rows:
            before = runs.prompt_key(*rows[-1])
        await _prime_alerts(user, session, rows)
        # One item past the cap says it is truncated; rows past it are never projected.
        budget = cap + 1 - len(items)
        items.extend(await _prompt_page(user, session, scope, rows, now_naive, minutes, answerable, caches, budget, hours, stale_runs))
        if len(items) > cap or not more:
            break
    if stale_runs:
        # PB-5: prompts past their answer window settle 'expired' now, as stale approvals do (their downstream skipped in
        # the background). They are never listed, even when another reader's guarded expiry won the race.
        await expire_stale_approvals_in(sorted(stale_runs))
    truncated = len(items) > cap or more
    return items[:cap], truncated


def _provenance_context(run: Any) -> Optional[Dict[str, Any]]:
    """The run's graph snapshot read once for every prompt of the run: the parsed graph, its output taint, the blocks
    by id and their names. None when the snapshot can't be read (every prompt of the run then fails closed)."""
    try:
        graph = PlaybookGraph.model_validate(runs.snapshot_graph(run))
        taint = compute_output_taint(graph)
    except Exception as exc:
        logger.warning(f"approvals queue: a run's graph could not be read for prompt provenance ({type(exc).__name__})")
        return None
    by_id = {n.id: n for n in graph.nodes}
    try:
        names = names_by_id(graph.nodes)
    except Exception:
        names = {}
    return {"graph": graph, "taint": taint, "by_id": by_id, "names": names}


def _question_provenance(context: Optional[Dict[str, Any]], node_id: str) -> Optional[Dict[str, Any]]:
    """Whether the prompt's question carries fetched (untrusted) data, from the run's parsed graph
    (``_provenance_context``, computed once per run): ``{"question": {block_id, block_name, block_type}}`` (else the
    origin block id), or None. Fails closed: a graph that couldn't be read, or a lookup that fails, flags the question
    as untrusted, naming the prompt block itself."""
    if context is None:
        return {"question": node_id}
    try:
        provenance = untrusted_input_sources(context["graph"], node_id, context["taint"], input_names=("question",))
        if not provenance:
            return None
        out: Dict[str, Any] = dict(provenance)
        try:
            out.update(untrusted_sources(provenance, context["by_id"], context["names"]))
        except Exception:  # the origin's id is enough
            pass
        return out
    except Exception as exc:
        logger.warning(f"approvals queue: a prompt's question provenance could not be read ({type(exc).__name__})")
        return {"question": node_id}


def question_provenance_for(run: Any, node_ids: Iterable[str]) -> Dict[str, Optional[Dict[str, Any]]]:
    """RB-39: the run page's prompt card says what the queue says. For each prompt block id, the queue's own
    ``_question_provenance`` over one ``_provenance_context`` (the run's graph read once), so the two never disagree and
    fail closed alike. ``{}`` with no ids (no graph read). Never raises."""
    ids = list(node_ids)
    if not ids:
        return {}
    context = _provenance_context(run)
    return {nid: _question_provenance(context, nid) for nid in ids}


def _options(data: Dict[str, Any]) -> List[str]:
    """The prompt's options as stored (the list the respond route checks an answer against), as text."""
    raw = data.get("options")
    if not isinstance(raw, list):
        return []
    return [str(o) for o in raw if isinstance(o, (str, int, float)) and not isinstance(o, bool)]


def _prompt_item(
    user: User,
    run: Any,
    node: Any,
    names: Dict[str, str],
    playbook_name: Optional[str],
    untrusted: Optional[Dict[str, Any]],
    can_answer: bool,
    needs_resume: bool,
    mode_changed: Optional[str],
    now_naive: Optional[datetime] = None,
    hours: Optional[int] = None,
) -> PromptItemOut:
    """One prompt entry from a block's row and its run's row. PB-5: its deadline by the server's clock (``now_naive``,
    ``hours``: now and ``prompt_ttl_hours()`` when not given) and whether it is past it (an interrupted run's). Pure but
    for those two defaults."""
    data = node.data if isinstance(getattr(node, "data", None), dict) else {}
    waited = prompt_waiting_since(
        getattr(node, "awaiting_since", None),
        getattr(node, "started_at", None),
        getattr(run, "created_at", None),
    )
    deadline, left, past = prompt_expiry_view(
        node,
        run,
        now_naive if now_naive is not None else now_utc().replace(tzinfo=None),
        prompt_ttl_hours() if hours is None else hours,
    )
    return PromptItemOut(
        run_id=run.run_uuid,
        node_id=node.node_id,
        node_type=node.node_type,
        node_name=names.get(node.node_id),
        playbook_name=playbook_name,
        alert_id=run.alert_id,
        customer_code=run.customer_code,
        requested_by=run.created_by,
        self_requested=launcher_matches(user, run),
        simulated=bool(getattr(run, "simulated", False)),
        awaiting_since=_iso_z(waited) or "",
        expires_at=_iso_z(deadline),
        expires_in_seconds=left,
        past_window=past,
        question=str(data.get("question") or ""),
        options=_options(data),
        untrusted_inputs=untrusted,
        can_answer=can_answer,
        needs_resume=needs_resume,
        mode_changed=mode_changed,
    )


async def _prompt_page(
    user: User,
    session: Any,
    scope: str,
    rows: List[Tuple[Any, Any]],
    now_naive: datetime,
    minutes: int,
    answerable: Dict[Tuple[bool, Optional[str], Optional[int]], bool],
    caches: Dict[str, Dict[str, Any]],
    budget: int,
    hours: Optional[int] = None,
    stale_runs: Optional[Set[str]] = None,
) -> List[PromptItemOut]:
    """The prompt entries of one page of candidate rows, in order, at most ``budget`` of them (the rows past it are
    never projected). ``answerable`` memoizes ``can_answer_prompt`` per (is the launcher, customer, alert); a row it
    refuses is never listed (RB-28, in both scopes), and a frozen one is listed unanswerable; ``caches`` keeps
    each run's names, playbook name, parsed graph (once per run, however many prompts it holds) and question
    provenance."""
    items: List[PromptItemOut] = []
    for node, run in rows:
        if len(items) >= budget:
            break
        if run.status in runs.TERMINAL_RUN_STATUSES:  # RB-5: never a prompt of a finished run (left out in SQL too)
            continue
        frozen = runs.run_is_frozen(run, now_naive, minutes)
        key = (launcher_matches(user, run), run.customer_code, run.alert_id)
        if key not in answerable:
            try:
                answerable[key] = bool(await can_answer_prompt(user, run, session))
            except Exception:
                answerable[key] = False
        if not answerable[key]:  # RB-28: a prompt of a run the caller may not view is never listed
            continue
        # PB-5: a prompt past its answer window is never listed; set aside to be settled 'expired' after the page (only
        # here, past the view check, so a caller's read never settles a run they may not view). An interrupted run's prompt
        # is listed as before (it needs a resume first): nothing on a frozen run expires.
        stale_now = run.status not in runs.FROZEN_RUN_STATUSES and prompt_row_is_stale(
            node,
            run,
            now_naive,
            prompt_ttl_hours() if hours is None else hours,
        )
        if stale_now:
            if stale_runs is not None:
                stale_runs.add(run.run_uuid)
            continue
        can_answer = not frozen
        if scope == "decidable" and not can_answer:
            continue
        try:
            cache = caches.get(run.run_uuid)
            if cache is None:
                cache = {"untrusted": {}}
                try:
                    cache["names"] = runs.snapshot_block_names(run)
                except Exception:
                    cache["names"] = {}
                try:
                    cache["playbook"] = runs.snapshot_playbook_name(run)
                except Exception:
                    cache["playbook"] = None
                caches[run.run_uuid] = cache
            if node.node_id not in cache["untrusted"]:
                if "provenance" not in cache:
                    cache["provenance"] = _provenance_context(run)
                cache["untrusted"][node.node_id] = _question_provenance(cache["provenance"], node.node_id)
            try:
                changed = mode_mismatch(run)
            except Exception:
                changed = None
            items.append(
                _prompt_item(
                    user,
                    run,
                    node,
                    cache["names"],
                    cache["playbook"],
                    cache["untrusted"][node.node_id],
                    can_answer,
                    run.status == "interrupted" or frozen,
                    changed,
                    now_naive,
                    prompt_ttl_hours() if hours is None else hours,
                ),
            )
        except Exception as exc:  # one unreadable row never blanks the list
            logger.warning(f"approvals queue: a prompt could not be listed ({type(exc).__name__})")
    return items
