"""The side-effect-free pre-launch choke point for a response-playbook run.

``prepare_launch`` runs the checks a launch must pass *before* a run row or an audit row exists, in one
place so every caller — the ``/run`` route, and later preflight / backtest / fan-out (``create=False``) —
applies the exact same gate: an empty graph is refused; the tenant named in the body (``customer_code``,
``alert_id``) is enforced against the signed-in user (CLAUDE.md requires a body-named tenant to be checked
in the handler, never trusted); sub-playbooks are inlined; the change-volume cap is applied; and which
entity values came from the alert vs. were typed by the analyst is recorded for the audit trail.

It delegates the tenant decision to ``resolve_launch_customer``, which re-checks customer access on the
*alert's own* customer — ``get_alert_by_id`` only checks tag access, so taking the alert's customer without
re-checking access to it would be a tenant leak. A failed check raises before any side effect, so nothing
is created. ``resolve_launch_customer`` returns the alert it loaded, so provenance (which entity values came
from the alert) is computed from that one read — the alert is never fetched twice on a launch.
"""
from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.playbooks.domain.errors import exception_chain_names
from app.playbooks.domain.shuffle import CATEGORY_REF_INPUT
from app.playbooks.domain.shuffle import SHUFFLE_ACTION_TYPES
from app.playbooks.domain.validate import GraphValidationError
from app.playbooks.domain.validate import Issue
from app.playbooks.domain.validate import format_fill_issues
from app.playbooks.domain.validate import untrusted_command_issues
from app.playbooks.domain.validate import validate_graph
from app.playbooks.schema.playbooks import PlaybookGraph
from app.playbooks.schema.playbooks import RunRequest
from app.playbooks.services.alert_context import alert_context_values
from app.playbooks.services.alert_context import alert_entity_values
from app.playbooks.services.alert_context import resolve_launch_customer
from app.playbooks.services.executor import MAX_CHANGE_NODES_PER_RUN
from app.playbooks.services.executor import count_change_nodes
from app.playbooks.services.expand import RUN_CUSTOMER_CODE
from app.playbooks.services.expand import SubPlaybookError
from app.playbooks.services.expand import expand_graph
from app.playbooks.services.expand import has_subplaybook
from app.playbooks.services.library import SUBPLAYBOOK_OTHER_CUSTOMER
from app.playbooks.services.library import get_library_item
from app.playbooks.services.library import scope_covers
from app.playbooks.services.shuffle_catalogue import shuffle_launch_graph


@dataclass(frozen=True)
class PreparedLaunch:
    """Everything a launch needs once the gate has passed: the expanded graph, the run's resolved customer,
    the alert it was launched from, and audit metadata (which entities came from the alert vs. were typed).
    ``warnings``: the Shuffle checks' non-error issues (fixed texts, e.g. SB-4's ``shuffle_runs_blocked``), which never
    refuse a launch and are returned on its acknowledgement."""

    graph: PlaybookGraph
    customer_code: Optional[str]
    alert_id: Optional[int]
    notes: Dict[str, Any]
    warnings: List[Issue] = field(default_factory=list)


def library_loader(user: User, session: AsyncSession, *, run_customer: Any):
    """The sub-playbook loader a launch expands with: a saved playbook the caller may use, else ``None`` (expand reports
    it as not found, whether it is missing or not the caller's).

    RB-35: ``run_customer`` is the run's customer (None for a run without one; ``library.ANY_SCOPE`` for visibility
    only). A playbook the caller may use but kept for another customer raises ``SubPlaybookError`` with the fixed
    ``SUBPLAYBOOK_OTHER_CUSTOMER`` (no customer, no id), at every nesting level: its blocks would otherwise be stored on
    this run and shown to this customer's responders. Required, so no caller can forget it. A detail without a
    ``customer_code`` reads as shared."""

    async def _loader(playbook_id: str):
        try:
            detail = await get_library_item(playbook_id, user, session)
        except HTTPException:
            return None  # not found, or the caller may not see it — expand reports it as "not found"
        if not scope_covers(getattr(detail, "customer_code", None), run_customer):
            raise SubPlaybookError(SUBPLAYBOOK_OTHER_CUSTOMER, code=RUN_CUSTOMER_CODE)
        return detail.graph if isinstance(detail.graph, dict) else None

    return _loader


#: RB-27: the fixed text ``prepare_launch`` answers when an inlined graph doesn't parse (pydantic's message would echo the
#: library graph's values), and ``expand_for_checks`` reports the same.
SUBPLAYBOOK_GRAPH_INVALID = "A sub-playbook's graph is not valid"


@dataclass(frozen=True)
class ExpansionRefusal:
    """RB-35: why ``expand_for_checks`` couldn't inline a graph: the launch's own refusal text, and, for the refusals
    /validate reports under their own code (``SubPlaybookError.code``), that code and where on the caller's canvas it
    sits (``node_id`` / ``input``, the caller's own ids)."""

    message: str
    code: Optional[str] = None
    node_id: Optional[str] = None
    input: Optional[str] = None


async def expand_for_checks(
    graph: PlaybookGraph,
    user: User,
    session: AsyncSession,
    *,
    run_customer: Any,
) -> Tuple[Optional[PlaybookGraph], Optional[ExpansionRefusal]]:
    """``graph`` with its sub-playbooks inlined exactly as a launch inlines them (SH1: ``/validate`` checks the Shuffle
    blocks a sub-playbook brings in too), and why it couldn't be: ``(expanded, None)``, or ``(None, refusal)`` with the
    text the launch would refuse it with (a ``SubPlaybookError``'s own text, value-free or naming only the caller's own
    playbook and block ids, as the launch's 400 does; or ``SUBPLAYBOOK_GRAPH_INVALID``), or ``(None, None)`` when the
    expansion failed for another reason (logged, never shown). A graph without a sub-playbook comes back as it is.
    Never raises. RB-35: ``run_customer`` as ``library_loader`` takes it (the launch context's customer, or
    ``library.ANY_SCOPE`` when /validate can't tell it), so another customer's sub-playbook is reported with the
    launch's own text; the refusal carries the error's code and location (``ExpansionRefusal``)."""
    if not has_subplaybook(graph.model_dump()):
        return graph, None
    try:
        expanded = await expand_graph(graph.model_dump(), library_loader(user, session, run_customer=run_customer))
        return PlaybookGraph.model_validate(expanded), None
    except SubPlaybookError as exc:
        return None, ExpansionRefusal(str(exc), exc.code, exc.node_id, exc.input)
    except ValidationError:
        return None, ExpansionRefusal(SUBPLAYBOOK_GRAPH_INVALID)
    except Exception as exc:
        logger.warning(f"Response Builder could not expand a graph for checking ({exception_chain_names(exc)})")
        return None, None


async def prepare_launch(
    body: RunRequest,
    user: User,
    session: AsyncSession,
    *,
    create: bool = True,
    dry_run: bool = False,
) -> PreparedLaunch:
    """Run the pre-launch gate (empty-graph, tenant, expansion, change cap, provenance) with no side effects.

    Raises ``HTTPException`` on any failure, so nothing downstream is created. ``create=False`` skips the
    provenance read (an alert-context query), so a preflight / backtest path incurs no extra I/O.

    SH1: a graph with Shuffle blocks is checked against the run's customer's Shuffle (each block's risk recomputed from
    Shuffle's hints, its action, credential and arguments looked up), on the expanded graph. ``dry_run`` reads only what
    is cached (a dry run never calls Shuffle); a real launch reads Shuffle when the cache is cold.

    SH5: a Shuffle block's portable reference (``app_id`` / ``workflow_id`` written ``name:<exact name>``) is resolved
    here, once, to the run customer's own id (a single saved credential filled in), and the returned graph carries the
    real ids: the run stores it, so the queue snapshot, the approval, the runner and the helper all read them. Nothing
    later re-resolves a name (a newer app installed between queue and approval could otherwise be picked); a ``name:``
    that reached a run anyway fails closed."""
    if not body.graph.nodes:
        raise HTTPException(status_code=400, detail="The playbook has no nodes to run")

    # Tenant first: the alert's own customer (access re-checked; an alert the caller can't see is a 404), a
    # mismatched body customer is a 400, and a body customer with no alert is kept only if the user may see
    # it (403 otherwise). The loaded alert comes back so provenance below needs no second read.
    customer_code, alert = await resolve_launch_customer(body.alert_id, body.customer_code, user, session)

    # R07 structural gate: refuse a graph with duplicate ids, dangling edges, unknown/unbound inputs, a
    # select input bound to another block's output, a NodeRef-bound change target, a data cycle, etc. Runs
    # AFTER the tenant decision (an unknown/invisible alert is still a 404, not a validation 400) and before
    # expansion, so a bad authored graph is named here; the expanded graph is validated below.
    authored_errors = [i for i in validate_graph(body.graph) if i.severity == "error"]
    if authored_errors:
        raise GraphValidationError(authored_errors)

    # SOAR sub-playbooks: inline every `subplaybook` block into one flat graph before the run. A graph with
    # no sub-playbook block is left exactly as-is.
    graph = body.graph
    if has_subplaybook(body.graph.model_dump()):
        # RB-35: a sub-playbook kept for another customer than the run's is refused (a 400 with a fixed text).
        _loader = library_loader(user, session, run_customer=customer_code)
        try:
            expanded = await expand_graph(body.graph.model_dump(), _loader)
        except SubPlaybookError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        try:
            graph = PlaybookGraph.model_validate(expanded)
        except ValidationError:
            # A fixed text: pydantic's message would echo the library graph's values back to the client.
            raise HTTPException(status_code=400, detail=SUBPLAYBOOK_GRAPH_INVALID) from None
        if not graph.nodes:
            raise HTTPException(status_code=400, detail="The playbook has no nodes to run after expanding its sub-playbooks")
        # Validate the inlined graph too (slash-namespaced ids allowed): a sub-playbook can carry a bad
        # binding its own save-time validation would have caught, so the flattened run is checked once more.
        expanded_errors = [i for i in validate_graph(graph, expanded=True) if i.severity == "error"]
        if expanded_errors:
            raise GraphValidationError(expanded_errors)

    # §1.2 change-volume cap: refuse a run that would fan out too many endpoint-modifying actions.
    change_nodes = count_change_nodes(graph)
    if change_nodes > MAX_CHANGE_NODES_PER_RUN:
        raise HTTPException(
            status_code=400,
            detail=(
                f"This playbook has {change_nodes} change actions (endpoint-modifying), over the limit of "
                f"{MAX_CHANGE_NODES_PER_RUN} per run. Split it into smaller runs."
            ),
        )

    # SH5: a JSON-mode Format value left to fill (a template's recipient or customer) refuses the run, dry runs included.
    fill_errors = format_fill_issues(graph)
    if fill_errors:
        raise GraphValidationError(fill_errors)

    # SH1: the Shuffle-side checks (none, and no I/O, for a graph without a Shuffle block).
    # SB-14: a real launch needs a fresh sub-organization verdict (``strict``, as its Shuffle blocks will), so an outage
    # refuses it here (``shuffle_org_unconfirmed``) rather than leave a run of errored blocks.
    graph, shuffle_issues = await shuffle_launch_graph(graph, customer_code, session, network=not dry_run, family="strict")
    shuffle_errors = [i for i in shuffle_issues if i.severity == "error"]
    if shuffle_errors:
        raise GraphValidationError(shuffle_errors)
    shuffle_warnings = [i for i in shuffle_issues if i.severity != "error"]
    # SH7b: a category block's ``arg._value`` was just renamed to the vendor's real input, which may be a destination the
    # taint gate guards: refuse here, before a run row exists, what the run would refuse mid-run on the resolved graph.
    category_ids = {n.id for n in graph.nodes if n.type in SHUFFLE_ACTION_TYPES and CATEGORY_REF_INPUT in (n.inputs or {})}
    if category_ids:
        taint_errors = [i for i in untrusted_command_issues(graph) if i.severity == "error" and i.node_id in category_ids]
        if taint_errors:
            raise GraphValidationError(taint_errors)

    # Provenance for the audit trail: which entity values match the alert, and which the analyst typed.
    # Computed from the alert already loaded above (no second read) and best-effort — it is audit metadata,
    # never a launch gate — and skipped entirely when create=False (a preflight / backtest path).
    from_alert: List[str] = []
    typed = sorted(body.entities)
    if create and alert is not None and body.entities:
        try:
            # The alert's hosts and IOCs, plus what its stored event data carries (a user, a hash, a source IP).
            alert_values = alert_entity_values(alert) | await alert_context_values(alert, session)
            from_alert = sorted(k for k, v in body.entities.items() if str(v).strip().lower() in alert_values)
            typed = sorted(k for k in body.entities if k not in set(from_alert))
        except Exception as exc:
            logger.debug(f"playbook launch provenance best-effort failed: {exception_chain_names(exc)}")
            from_alert = []
            typed = sorted(body.entities)

    return PreparedLaunch(
        graph=graph,
        customer_code=customer_code,
        alert_id=body.alert_id,
        notes={"entities_from_alert": from_alert, "entities_typed": typed},
        warnings=shuffle_warnings,
    )
