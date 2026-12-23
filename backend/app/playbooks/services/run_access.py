"""Who may view and decide a response-playbook run (R13).

The single definition of run visibility and per-node decidability, replacing the copied
``created_by == username or admin`` checks that lived in the decision paths and the run-status route.
Both are read from the caller's **database role** (``role_id`` → ``RoleEnum`` name), never the token's
scopes (a responder's token carries ``["responder", "analyst"]`` — the DB role is what distinguishes a
responder from a plain analyst), and reuse the existing tenancy middleware rather than reimplementing it.

An unauthorised caller always gets a 404 from the route, never a 403, so a run's existence never leaks
across tenants; these predicates only answer the yes/no question, and the route maps a ``False`` to 404.

RB-28, what a non-admin needs on top of being the launcher or a responder:

- **The run's customer, now.** A launcher keeps their run only while they still hold its customer
  (``launcher_keeps_access``; a run with no customer stays theirs): removing an analyst from a customer cuts them off
  that tenant's run results, prompts and decisions too (#1219).
- **The run's alert, now.** A run launched from an alert is visible only to whoever may see that alert by CoPilot's own
  definition, ``alert_visibility_filters_for_user`` (customer scoping **and** tag RBAC, imported, never copied), the
  launcher included (their tags may have narrowed since launch). An alert that was deleted, or that can't be read,
  makes the run admin-only: it fails closed (``visible_alert_ids``). Its awaiting approvals then close by their TTL or
  an admin, who skips the alert check in every predicate here (view, decide, cancel) as the approve route does.
- **The launcher by id.** A run launched since RB-28 carries its launcher's user id beside the graph
  (``runs.snapshot_launcher_id``), and the launcher is that account, never a namesake who took a deleted user's
  username (``launcher_matches``). The documented limit: a run launched before RB-28 has no id and is matched by
  username, so a re-created username still reaches it, but only while that account holds the run's customer and sees
  its alert. Closing that for old runs needs a ``created_by_id`` column, an owner decision (no schema change here).

Admins (by ``role_id``) are unaffected.
"""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from loguru import logger
from sqlalchemy import or_
from sqlalchemy import select

from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import role_scopes
from app.middleware.customer_access import customer_access_handler
from app.playbooks.models.runs import ResponsePlaybookRun
from app.playbooks.services.runs import snapshot_launcher_id

#: RB-28: the key in ``session.info`` of the per-request memo of which alerts a caller may see.
_VISIBLE_ALERTS_KEY = "playbook_visible_alerts"
#: RB-28: a memo entry for an alert the caller may not see (or that doesn't exist).
_HIDDEN = object()
#: How many of a playbook's newest runs ``last_viewable_run`` judges before it gives up.
LAST_RUN_SCAN = 10
#: RB-28: the most alert ids one visibility query names.
_ALERT_CHUNK = 500


def _role_name(user: User) -> str:
    """The user's database role name (``admin``/``analyst``/``responder``/…), or '' if it can't be read."""
    try:
        return RoleEnum(user.role_id).name
    except Exception:
        return ""


def launcher_matches(user: User, run: Any) -> bool:
    """RB-28: whether ``user`` is the account that launched ``run``: the same username and, when the run carries its
    launcher's id (every run launched since RB-28), the same user id, so a username deleted and re-created for someone
    else never claims the old account's runs. A run from before RB-28 has no id and matches by username alone (the
    documented limit; every access check still requires its customer and its alert). Pure, never raises."""
    try:
        if getattr(run, "created_by", None) != getattr(user, "username", None) or getattr(user, "username", None) is None:
            return False
        stamp = snapshot_launcher_id(run)
        return stamp is None or getattr(user, "id", None) == stamp
    except Exception:
        return False


async def visible_alert_ids(user: User, alert_ids: Iterable[Any], session: Any) -> Dict[int, Optional[str]]:
    """RB-28: ``{alert id: its customer}`` for the ids among ``alert_ids`` that ``user`` may see, by CoPilot's one
    definition of alert visibility (``alert_visibility_filters_for_user``: customer scoping and tag RBAC; ``None`` means
    nothing is visible). An id missing from the answer is hidden or doesn't exist. Fails closed: any failure answers
    ``{}`` for what it couldn't judge (logged by class name only, the caller's session never rolled back).

    Memoized per request in ``session.info`` (a request gets one session), per user and role, the misses included, so a
    page of runs costs one query per ``_ALERT_CHUNK`` distinct alerts. A tag or customer change within the same request
    is seen from the next request, as for ``check_customer_access``'s memo."""
    ids: List[int] = []
    for raw in alert_ids or ():
        if isinstance(raw, int) and not isinstance(raw, bool) and raw not in ids:
            ids.append(raw)
    if not ids:
        return {}
    info = getattr(session, "info", None)
    memo: Optional[Dict[int, Any]] = None
    if isinstance(info, dict):
        memo = info.setdefault(_VISIBLE_ALERTS_KEY, {}).setdefault((getattr(user, "id", None), getattr(user, "role_id", None)), {})
    known: Dict[int, Any] = dict(memo) if memo is not None else {}
    todo = [i for i in ids if i not in known]
    if todo:
        try:
            from sqlalchemy import select

            from app.incidents.models import Alert
            from app.incidents.services.db_operations import (
                alert_visibility_filters_for_user,
            )

            filters = await alert_visibility_filters_for_user(user, session)
            found: Dict[int, Any] = {}
            if filters is not None:
                for start in range(0, len(todo), _ALERT_CHUNK):
                    chunk = todo[start : start + _ALERT_CHUNK]
                    rows = (await session.execute(select(Alert.id, Alert.customer_code).where(Alert.id.in_(chunk), *filters))).all()
                    for alert_id, code in rows:
                        found[int(alert_id)] = code
            for i in todo:
                known[i] = found.get(i, _HIDDEN)
            if memo is not None:
                for i in todo:
                    memo[i] = known[i]
        except Exception as exc:
            logger.warning(f"Response Builder: alert visibility could not be read ({type(exc).__name__}); treated as hidden")
            return {i: known[i] for i in ids if i in known and known[i] is not _HIDDEN}
    return {i: known[i] for i in ids if known.get(i, _HIDDEN) is not _HIDDEN}


async def launcher_keeps_access(user: User, run: Any, session: Any) -> bool:
    """RB-28: whether the launcher still holds ``run``'s customer (``check_customer_access``, an admin always); a run with
    no customer stays its launcher's. Fails closed (False) when access can't be read."""
    code = getattr(run, "customer_code", None)
    if code is None:
        return True
    try:
        return bool(await customer_access_handler.check_customer_access(user, code, session))
    except Exception:
        return False


async def _alert_ok(user: User, run: Any, session: Any) -> bool:
    """RB-28: whether ``user`` may see the alert ``run`` was launched from (True for a run with no alert). The alert must
    be visible to them (``visible_alert_ids``), and when both are known it must be the run's customer's, so a run can't
    borrow another tenant's alert. Fails closed."""
    alert_id = getattr(run, "alert_id", None)
    if alert_id is None:
        return True
    try:
        visible = await visible_alert_ids(user, [alert_id], session)
    except Exception:
        return False
    return _alert_matches(run, visible)


def _alert_matches(run: Any, visible: Dict[int, Optional[str]]) -> bool:
    """``_alert_ok``'s verdict from an already-read ``visible_alert_ids`` answer. Pure."""
    alert_id = getattr(run, "alert_id", None)
    if alert_id is None:
        return True
    if alert_id not in visible:
        return False
    alert_code = visible[alert_id]
    run_code = getattr(run, "customer_code", None)
    return alert_code is None or run_code is None or alert_code == run_code


async def can_view_run(user: User, run: Any, session: Any) -> bool:
    """Whether ``user`` may see ``run`` and its node results.

    True for an admin (by ``role_id``, not the token scopes). Otherwise the caller must be the launcher
    (``launcher_matches``: by user id when the run carries one) or a responder, and (RB-28):

    - the run's customer: the launcher while they still hold it (``launcher_keeps_access``; a run with no customer
      stays theirs), a responder with access to it (a responder can't be scoped to "no customer");
    - the run's alert, when it has one: visible to them by tag RBAC and customer (``_alert_ok``), the launcher included.
    """
    role = _role_name(user)
    if role == "admin":
        return True
    launcher = launcher_matches(user, run)
    if launcher:
        if not await launcher_keeps_access(user, run, session):
            return False
    elif role == "responder":
        if run.customer_code is None:
            return False
        if not await customer_access_handler.check_customer_access(user, run.customer_code, session):
            return False
    else:
        return False
    return await _alert_ok(user, run, session)


async def can_answer_prompt(user: User, run: Any, session: Any) -> bool:
    """The one rule for who may answer a run's open prompt (R13): the launcher, an admin (by ``role_id``) or a responder
    with the run's customer, i.e. whoever may view the run (RB-28: its customer and alert now). The respond route (``_answer_prompt``) and the approvals
    queue's prompt items (RB-9) both ask this, so the queue's ``can_answer`` is the route's answer. A frozen run and a
    changed endpoint mode are refused by the callers, not here."""
    return await can_view_run(user, run, session)


def listing_scope(user: User) -> str:
    """The candidate narrowing ``can_view_run`` implies for a listing (RB-9), by database role: ``all`` for an admin,
    ``customers`` for a responder (their own runs plus their customers' runs), ``own`` for everyone else. A SQL prefilter
    only: every listed row is still judged by ``can_view_run``/``can_answer_prompt``, and it must never be narrower than
    ``can_view_run``."""
    role = _role_name(user)
    if role == "admin":
        return "all"
    if role == "responder":
        return "customers"
    return "own"


async def last_viewable_run(user: User, playbook_id: str, session: Any) -> Any:
    """The newest run of the library item ``playbook_id`` that ``user`` may view, dry runs left out, or ``None``. SQL narrows
    the candidates as ``listing_scope`` says and ``can_view_run`` judges each; only the newest ``LAST_RUN_SCAN`` are read."""
    stmt = select(ResponsePlaybookRun).where(ResponsePlaybookRun.playbook_id == playbook_id, ResponsePlaybookRun.dry_run.is_(False))
    scope = listing_scope(user)
    if scope != "all":
        mine = ResponsePlaybookRun.created_by == user.username
        if scope == "customers":
            accessible = await customer_access_handler.get_user_accessible_customers(user, session)
            if "*" not in accessible:
                stmt = stmt.where(or_(mine, ResponsePlaybookRun.customer_code.in_(sorted(accessible))) if accessible else mine)
        else:
            stmt = stmt.where(mine)
    stmt = stmt.order_by(ResponsePlaybookRun.created_at.desc(), ResponsePlaybookRun.id.desc()).limit(LAST_RUN_SCAN)
    for run in (await session.execute(stmt)).scalars().all():
        if await can_view_run(user, run, session):
            return run
    return None


async def can_decide_node(user: User, run: Any, node_type: Any, target_host: Optional[str], session: Any) -> bool:
    """Whether ``user`` may approve/deny the change node of type ``node_type`` on ``run``.

    The user must hold a role the node requires (by ``role_id`` → ``role_scopes``, the same test
    ``_approval_decision`` applies, so a ``True`` here means approval never refuses for a role reason),
    have access to the run's customer, and — when the action names a host — pass the **same** host check
    the approval path runs. That check is run-scoped, not global: ``_approval_decision`` pins the host to
    the run's customer through ``require_host`` (scoped to ``run.customer_code``), not the browser-style
    ``enforce_hostname_access`` that resolves a hostname to whatever customer owns it. Using the global
    resolver here diverged from approval in two reachable multi-tenant shapes — a hostname duplicated
    across the run's customer and another (so the global ``.first()`` could pick the other customer and
    under-flag a decidable run), and a host enrolled only in a *different* tenant the caller can see (so
    the global check passes but approval 409s "not an enrolled host of this run's customer"). Mirroring
    ``require_host`` scoped to the run's customer keeps the acceptance "whenever can_decide is true,
    approve never refuses for a role or tenant reason" true. A run with no customer can't tie a change to
    one of its hosts (approval 409s), so it is never decidable here either. Returns ``False`` rather than
    raising when any gate refuses.
    """
    if not role_may_decide(user, node_type):
        return False
    if not await customer_access_handler.check_customer_access(user, run.customer_code, session):
        return False
    # RB-28: the run's alert too (tag RBAC), so ``can_decide`` true still means approval never refuses for a tenant reason.
    # An admin (by ``role_id``) skips it, as ``can_view_run`` does: a deleted or mismatched alert never hides a decision
    # the approve route would accept from them.
    if _role_name(user) != "admin" and not await _alert_ok(user, run, session):
        return False
    if target_host:
        if run.customer_code is None:
            return False
        # Resolve the host exactly as ``_approval_decision`` → ``_check_change_target`` does: scoped to the
        # run's customer. Any ``NodeResult`` (not enrolled for this customer, ambiguous, or access-uncertain)
        # is not-decidable — a conservative stance that never claims decidable where approval would refuse.
        from app.playbooks.domain.nodes import NodeContext
        from app.playbooks.domain.nodes import NodeResult
        from app.playbooks.domain.nodes import is_collector_agent
        from app.playbooks.domain.nodes import require_host

        resolved = await require_host(NodeContext(user=user, session=session, customer_code=run.customer_code), target_host)
        if isinstance(resolved, NodeResult):
            return False
        if is_collector_agent(getattr(resolved, "agent_id", None)):
            return False  # PB-4: approval always refuses a change on the Wazuh manager (409 wazuh_manager)
    return True


def role_may_decide(user: User, node_type: Any) -> bool:
    """``can_decide_node``'s role test, with no query: the user's database role (``role_id`` → ``role_scopes``) holds one
    of the scopes the block type requires. An unknown type is never decidable."""
    if node_type is None:
        return False
    return bool(set(getattr(node_type, "required_scopes", ()) or ()) & set(role_scopes(_role_name(user))))


async def can_decide_nodes(user: User, entries: Sequence[Tuple[Any, Any, Optional[str]]], session: Any) -> List[bool]:
    """``can_decide_node`` for many ``(run, node_type, target_host)`` entries at once (R22's approvals queue), answer for
    answer the same: the role test (no query), the run's customer (``check_customer_access``, memoized per request),
    and the target host resolved scoped to the run's customer with ``require_host``'s own rules, batched through
    ``resolve_host_pairs`` (one statement per hundred distinct hosts, whatever the number of runs). Never raises for one
    entry: an entry that can't be judged is not decidable."""
    from app.playbooks.domain.nodes import NodeResult
    from app.playbooks.domain.nodes import is_collector_agent
    from app.playbooks.domain.nodes import resolve_host_pairs

    verdicts: List[Optional[bool]] = []
    pairs: List[Tuple[str, str]] = []
    customer_ok: dict = {}
    # RB-28: the runs' alerts judged in one read (tag RBAC); a read that fails hides them all. An admin (by ``role_id``)
    # skips the alert check, as ``can_view_run`` and ``can_decide_node`` do, and costs no read.
    admin = _role_name(user) == "admin"
    alert_ids = [] if admin else [getattr(run, "alert_id", None) for run, node_type, _h in entries if role_may_decide(user, node_type)]
    alert_ids = [a for a in alert_ids if a is not None]
    visible: Dict[int, Optional[str]] = {}
    if alert_ids:
        try:
            visible = await visible_alert_ids(user, alert_ids, session)
        except Exception:
            visible = {}
    for run, node_type, target_host in entries:
        if not role_may_decide(user, node_type):
            verdicts.append(False)
            continue
        code = getattr(run, "customer_code", None)
        if code not in customer_ok:
            try:
                customer_ok[code] = bool(await customer_access_handler.check_customer_access(user, code, session))
            except Exception:
                customer_ok[code] = False
        if not customer_ok[code]:
            verdicts.append(False)
            continue
        if not admin and not _alert_matches(run, visible):
            verdicts.append(False)
            continue
        host = (target_host or "").strip()
        if not host:
            verdicts.append(True)
            continue
        if code is None:
            verdicts.append(False)
            continue
        pairs.append((code, host))
        verdicts.append(None)  # decided by the host lookup below
    resolved: dict = {}
    if pairs:
        try:
            resolved = await resolve_host_pairs(user, session, pairs)
        except Exception:
            resolved = {}
    out: List[bool] = []
    for (run, _node_type, target_host), verdict in zip(entries, verdicts):
        if verdict is not None:
            out.append(verdict)
            continue
        key = (getattr(run, "customer_code", None), (target_host or "").strip())
        result = resolved.get(key)
        decidable = result is not None and not isinstance(result, NodeResult)
        # PB-4: a change on the Wazuh manager (agent 000) is always refused at approval, so it is never decidable.
        out.append(decidable and not is_collector_agent(getattr(result, "agent_id", None)))
    return out


def change_types_user_may_decide(user: User) -> List[str]:
    """The change block types ``user``'s database role may decide (R22), sorted: ``can_decide_node``'s role test, listed
    by type so the approvals queue can narrow its query before any per-node check. It must stay exactly that test
    (``role_scopes`` of the ``role_id`` name intersected with the type's ``required_scopes``), or the queue and the approve
    route would disagree. Read from the registry on each call (a test registers types at runtime)."""
    from app.playbooks.domain.nodes import REGISTRY

    return sorted(name for name, t in REGISTRY.items() if getattr(t, "risk", None) == "change" and role_may_decide(user, t))


async def cancel_basis(
    user: User,
    run: Any,
    nodes: Any,
    session: Any,
    change_statuses: Tuple[str, ...] = ("awaiting_approval",),
) -> Optional[str]:
    """Why ``user`` may cancel ``run`` (R17), the single definition of who may: ``"launcher"``, ``"admin"`` (by
    ``role_id``) or ``"decider"``, each only when they may view the run (RB-28: ``can_view_run`` first) (a caller who may see the run and decide one of its open blocks: a viewer may
    answer an awaiting prompt (R13), and an awaiting change counts when ``can_decide_node`` says so for its
    target host). None for everyone else: the route answers 404, so a run's existence never leaks.
    ``change_statuses`` (R18) are the node states a change counts in; an ``interrupted`` one counts only when it is a
    change block (a person may have to approve it again)."""
    # RB-28: only a viewer has any basis (a launcher who lost the run's customer or alert, or a namesake, has none).
    if not await can_view_run(user, run, session):
        return None
    if launcher_matches(user, run):
        return "launcher"
    if _role_name(user) == "admin":
        return "admin"
    from app.playbooks.domain.nodes import REGISTRY

    for n in nodes or ():
        status = getattr(n, "status", None)
        if status == "awaiting_prompt":
            return "decider"
        if status not in change_statuses:
            continue
        if status == "interrupted" and getattr(REGISTRY.get(n.node_type), "risk", None) != "change":
            continue
        data = n.data if isinstance(getattr(n, "data", None), dict) else {}
        pending = data.get("pending_inputs") if isinstance(data.get("pending_inputs"), dict) else {}
        host = str((pending or {}).get("hostname") or "").strip()
        try:
            if await can_decide_node(user, run, REGISTRY.get(n.node_type), host, session):
                return "decider"
        except Exception:
            continue
    return None


async def recovery_basis(user: User, run: Any, nodes: Any, session: Any) -> Optional[str]:
    """Why ``user`` may resume ``run`` or settle one of its interrupted blocks (R18): the launcher, an admin (by
    ``role_id``) or a decider (``cancel_basis``'s rule, an interrupted change block counted like an awaiting one). None
    for everyone else; the route answers 404."""
    return await cancel_basis(user, run, nodes, session, change_statuses=("awaiting_approval", "interrupted"))
