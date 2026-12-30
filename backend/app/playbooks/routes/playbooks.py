"""Response-playbook builder API: ``/api/playbooks``.

``GET /node-types`` — the vetted node library, so the canvas palette and per-node forms render from
one source of truth, with the apps the nodes belong to and whether each is configured (no network
call; ``services.apps``). ``POST /run`` — launch a graph (as the signed-in analyst) and return a run id;
``GET /runs/{id}`` returns each node's result, the graph and entities it ran with, its block names and (R19) the
canvas positions it was launched from.
All admin/analyst; the run resolves the ``User`` so the executor and the nodes can re-apply the scope +
customer checks. Runs are persisted (``services.runs``) and saved playbooks live in the library.
``GET /pickers`` gives one customer's pick lists for typed inputs (``services.pickers``).
R18: a run a backend restart left ``running`` reads ``interrupted`` (settled on read, never executed from a read);
``POST /runs/{id}/resume`` and ``POST /runs/{id}/nodes/{node}/settle`` let a person recover it. SB-3: ``POST
/runs/{id}/nodes/{node}/shuffle_outcome`` settles a Shuffle block that may have run from Shuffle's own record of its run
(``services.shuffle_outcome``; a read, never a re-run).
R22: ``GET /approvals?scope=decidable|mine`` is the approvals queue (``services.approvals``): the change actions awaiting
approval the caller may decide within their customers, or those of runs they launched, and (RB-9) apart from them the
open prompts the caller may answer (``prompts``, ``kind`` 'prompt', by the respond route's own rule), or those of runs
they launched. RB-18: ``GET /runs`` is keyset-paged, newest first: ``before=<next_cursor>`` reads the next page, a
malformed cursor is a 400 with a fixed text. No endpoint action runs from a
read: stale approvals expire and their downstream settles in the background, where (CF-8) a block reading an expired
change through an optional binding runs with its default, as the launcher (a Format or an alert comment).
R20: the library's writes are the creator's or an admin's, sharing (and any write to a shared playbook) is admin-only,
a playbook used as a sub-playbook can't be deleted or moved away from its parents (409 ``PlaybookInUseOut``), a row the
caller can't see is a 404, ``/validate`` makes Save's sub-playbook reference check, and every library item carries
``used_by`` (``services.library``).
"""
from __future__ import annotations

import asyncio
import math
import re
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Response
from fastapi import Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import AsyncSessionLocal
from app.db.db_session import get_db
from app.playbooks.domain import shuffle as S
from app.playbooks.domain.block_names import DUPLICATE_BLOCK_NAMES
from app.playbooks.domain.block_names import has_duplicate_names
from app.playbooks.domain.collect_policy import launch_collect_refusal
from app.playbooks.domain.graph_limits import LOCATED_BOUND_CODES
from app.playbooks.domain.graph_limits import graph_bound_location
from app.playbooks.domain.node_io import dict_or_none
from app.playbooks.domain.node_io import duration_precision
from app.playbooks.domain.node_io import node_duration
from app.playbooks.domain.nodes import APPS
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.nodes import App
from app.playbooks.domain.nodes import NodeType
from app.playbooks.domain.nodes import action_type_of
from app.playbooks.domain.nodes import effective_taint
from app.playbooks.domain.outputs import BLOCK_OUTPUTS
from app.playbooks.domain.outputs import BLOCK_STATUS_VALUES
from app.playbooks.domain.outputs import BLOCK_TRUSTED_PATHS
from app.playbooks.domain.outputs import CANNOT_FAIL_TYPES
from app.playbooks.domain.outputs import FOREACH_OUTPUTS
from app.playbooks.domain.outputs import OUTPUT_SCHEMA
from app.playbooks.domain.outputs import OutputField
from app.playbooks.domain.outputs import input_accepts_type
from app.playbooks.domain.outputs import input_contains
from app.playbooks.domain.prompt_expiry import prompt_expiry_view
from app.playbooks.domain.prompt_expiry import prompt_ttl_hours
from app.playbooks.domain.prompt_expiry import prompt_waiting_since
from app.playbooks.domain.result_bounds import read_views
from app.playbooks.domain.run_cursor import decode_run_cursor
from app.playbooks.domain.run_cursor import encode_run_cursor
from app.playbooks.domain.run_cursor import run_cursor_key
from app.playbooks.domain.run_layout import clean_layout
from app.playbooks.domain.shuffle import CREDENTIALS_RATE_LIMITED
from app.playbooks.domain.shuffle import CREDENTIALS_RECHECK_CACHED
from app.playbooks.domain.shuffle import CREDENTIALS_RECHECKED
from app.playbooks.domain.shuffle import ORG_FAMILY_UNKNOWN
from app.playbooks.domain.shuffle import RUNS_BLOCKED as SHUFFLE_RUNS_BLOCKED
from app.playbooks.domain.shuffle import SHARED_ORG
from app.playbooks.domain.shuffle import SHARED_ORG_ALLOWED
from app.playbooks.domain.shuffle import SHARED_ORG_CODE
from app.playbooks.domain.shuffle import SHARED_ORG_SUBORGS
from app.playbooks.domain.shuffle import SHARED_ORG_SUBORGS_ALLOWED
from app.playbooks.domain.shuffle import SHARED_ORG_UNCONFIRMED_ALLOWED
from app.playbooks.domain.shuffle import SHARED_ORG_WORKFLOWS
from app.playbooks.domain.shuffle import SHUFFLE_ANY_TYPES
from app.playbooks.domain.shuffle import block_type_for
from app.playbooks.domain.shuffle import destination_input_names
from app.playbooks.domain.taint import judges_destination_args
from app.playbooks.domain.taint import refused_untrusted_kind
from app.playbooks.domain.taint import refused_untrusted_prefix
from app.playbooks.domain.validate import FIXED_MESSAGES
from app.playbooks.domain.validate import MAX_NODES
from app.playbooks.domain.validate import GraphValidationError
from app.playbooks.domain.validate import Issue
from app.playbooks.domain.validate import _issue
from app.playbooks.domain.validate import format_fill_issues
from app.playbooks.domain.validate import issue_as_dict
from app.playbooks.domain.validate import optional_binding_allowed
from app.playbooks.domain.validate import unavailable_block_issues
from app.playbooks.domain.validate import untrusted_command_issues
from app.playbooks.domain.validate import validate_graph
from app.playbooks.schema.playbooks import AlertContextResponse
from app.playbooks.schema.playbooks import AppOut
from app.playbooks.schema.playbooks import ApprovalRefusalOut
from app.playbooks.schema.playbooks import ApprovalsResponse
from app.playbooks.schema.playbooks import ArtifactCatalogResponse
from app.playbooks.schema.playbooks import CopilotActionCatalogResponse
from app.playbooks.schema.playbooks import DenyRequest
from app.playbooks.schema.playbooks import IssueOut
from app.playbooks.schema.playbooks import NodeInputDef
from app.playbooks.schema.playbooks import NodeRunOut
from app.playbooks.schema.playbooks import NodeTypeOut
from app.playbooks.schema.playbooks import NodeTypesResponse
from app.playbooks.schema.playbooks import OutputFieldOut
from app.playbooks.schema.playbooks import PickersResponse
from app.playbooks.schema.playbooks import PlaybookDetailResponse
from app.playbooks.schema.playbooks import PlaybookGraph
from app.playbooks.schema.playbooks import PlaybookInUseOut
from app.playbooks.schema.playbooks import PlaybookListResponse
from app.playbooks.schema.playbooks import PlaybookSaveRequest
from app.playbooks.schema.playbooks import RespondRequest
from app.playbooks.schema.playbooks import RunHistoryItem
from app.playbooks.schema.playbooks import RunHistoryResponse
from app.playbooks.schema.playbooks import RunRequest
from app.playbooks.schema.playbooks import RunResponse
from app.playbooks.schema.playbooks import RunStatusResponse
from app.playbooks.schema.playbooks import SettleRequest
from app.playbooks.schema.playbooks import ShuffleAction
from app.playbooks.schema.playbooks import ShuffleApp
from app.playbooks.schema.playbooks import ShuffleCatalogueResponse
from app.playbooks.schema.playbooks import ShuffleCategory
from app.playbooks.schema.playbooks import ShuffleCategoryLabel
from app.playbooks.schema.playbooks import ShuffleCredential
from app.playbooks.schema.playbooks import ShuffleCredentialApp
from app.playbooks.schema.playbooks import ShuffleCredentialCheck
from app.playbooks.schema.playbooks import ShuffleCredentialRecheckResponse
from app.playbooks.schema.playbooks import ShuffleDatastoreCategoriesResponse
from app.playbooks.schema.playbooks import ShuffleDatastoreCategoryOut
from app.playbooks.schema.playbooks import ShuffleDatastoreKeyOut
from app.playbooks.schema.playbooks import ShuffleDatastoreKeysResponse
from app.playbooks.schema.playbooks import ShuffleEnvironment
from app.playbooks.schema.playbooks import ShuffleEnvironmentsResponse
from app.playbooks.schema.playbooks import ShuffleFileOut
from app.playbooks.schema.playbooks import ShuffleFilesResponse
from app.playbooks.schema.playbooks import ShuffleHints
from app.playbooks.schema.playbooks import ShuffleLibraryAction
from app.playbooks.schema.playbooks import ShuffleLibraryApp
from app.playbooks.schema.playbooks import ShuffleLibraryAppDetail
from app.playbooks.schema.playbooks import ShuffleLibraryChangeResponse
from app.playbooks.schema.playbooks import ShuffleLibraryFacets
from app.playbooks.schema.playbooks import ShuffleLibraryPreviewResponse
from app.playbooks.schema.playbooks import ShuffleLibraryResponse
from app.playbooks.schema.playbooks import ShuffleNotificationOut
from app.playbooks.schema.playbooks import ShuffleNotificationsResponse
from app.playbooks.schema.playbooks import ShuffleStatusResponse
from app.playbooks.schema.playbooks import ShuffleUsecaseNotOfferedOut
from app.playbooks.schema.playbooks import ShuffleUsecasesResponse
from app.playbooks.schema.playbooks import ShuffleUsecaseTemplateOut
from app.playbooks.schema.playbooks import ShuffleWorkflow
from app.playbooks.schema.playbooks import ShuffleWorkflowsResponse
from app.playbooks.schema.playbooks import ShuffleWorkflowStep
from app.playbooks.schema.playbooks import ShuffleWorkflowStepKey
from app.playbooks.schema.playbooks import SummaryRefusalOut
from app.playbooks.schema.playbooks import TemplateExportChangeOut
from app.playbooks.schema.playbooks import TemplateExportRequest
from app.playbooks.schema.playbooks import TemplateExportResponse
from app.playbooks.schema.playbooks import TemplateRepoRequest
from app.playbooks.schema.playbooks import TemplateRepoTestRequest
from app.playbooks.schema.playbooks import ValidateRequest
from app.playbooks.schema.playbooks import ValidateResponse
from app.playbooks.schema.playbooks import WithdrawRequest
from app.playbooks.services import run_access
from app.playbooks.services import shuffle_library as shuffle_lib
from app.playbooks.services.alert_context import build_alert_context
from app.playbooks.services.alert_context import check_launch_targets
from app.playbooks.services.alert_context import resolve_launch_customer
from app.playbooks.services.approvals import SCOPES as APPROVAL_SCOPES
from app.playbooks.services.approvals import list_approvals
from app.playbooks.services.approvals import question_provenance_for
from app.playbooks.services.apps import AppStatusReport
from app.playbooks.services.apps import Check
from app.playbooks.services.apps import app_statuses
from app.playbooks.services.apps import requirements_of
from app.playbooks.services.copilot_action_catalog import load_copilot_action_catalog
from app.playbooks.services.executor import MAX_COMMENT_WRITES_PER_RUN
from app.playbooks.services.executor import ApprovalRefused
from app.playbooks.services.executor import SummaryRefused
from app.playbooks.services.executor import approval_deadline
from app.playbooks.services.executor import count_comment_nodes
from app.playbooks.services.executor import decidable_runs_page
from app.playbooks.services.executor import decide_approve
from app.playbooks.services.executor import decide_cancel
from app.playbooks.services.executor import decide_deny
from app.playbooks.services.executor import decide_respond
from app.playbooks.services.executor import decide_resume
from app.playbooks.services.executor import decide_withdraw
from app.playbooks.services.executor import expire_stale_approvals
from app.playbooks.services.executor import expire_stale_approvals_in
from app.playbooks.services.executor import launch_run
from app.playbooks.services.executor import mode_mismatch
from app.playbooks.services.executor import node_is_busy
from app.playbooks.services.executor import post_run_summary
from app.playbooks.services.executor import queued_blocks
from app.playbooks.services.executor import recovery_holds
from app.playbooks.services.executor import resume_blocked
from app.playbooks.services.executor import resume_outlook
from app.playbooks.services.executor import settle_cancelled_run_on_read
from app.playbooks.services.executor import settle_failed_run_on_read
from app.playbooks.services.executor import settle_interrupted_block
from app.playbooks.services.executor import settle_message
from app.playbooks.services.executor import user_scopes
from app.playbooks.services.expand import RUN_CUSTOMER_CODE
from app.playbooks.services.expand import join_result_reads
from app.playbooks.services.launch import expand_for_checks
from app.playbooks.services.launch import prepare_launch
from app.playbooks.services.library import ANY_SCOPE
from app.playbooks.services.library import STARTER_TEMPLATES
from app.playbooks.services.library import PlaybookInUse
from app.playbooks.services.library import delete_playbook
from app.playbooks.services.library import get_library_detail
from app.playbooks.services.library import list_library_page
from app.playbooks.services.library import save_playbook
from app.playbooks.services.library import save_scope_context
from app.playbooks.services.library import subplaybook_reference_issues
from app.playbooks.services.library import update_playbook
from app.playbooks.services.pickers import customer_code_ok
from app.playbooks.services.pickers import load_pickers
from app.playbooks.services.pickers import require_visible_customer
from app.playbooks.services.run_access import can_decide_node
from app.playbooks.services.run_access import can_view_run
from app.playbooks.services.run_access import cancel_basis
from app.playbooks.services.run_access import launcher_matches
from app.playbooks.services.run_access import recovery_basis
from app.playbooks.services.runs import FROZEN_RUN_STATUSES
from app.playbooks.services.runs import TERMINAL_RUN_STATUSES
from app.playbooks.services.runs import interrupted_cause
from app.playbooks.services.runs import list_runs
from app.playbooks.services.runs import load_run
from app.playbooks.services.runs import reap_listed_runs
from app.playbooks.services.runs import reap_loaded
from app.playbooks.services.runs import settle_outcomes
from app.playbooks.services.runs import shuffle_outcome_checkable
from app.playbooks.services.runs import snapshot_block_names
from app.playbooks.services.runs import snapshot_entities
from app.playbooks.services.runs import snapshot_graph
from app.playbooks.services.runs import snapshot_layout
from app.playbooks.services.runs import snapshot_playbook_name
from app.playbooks.services.runs import snapshot_summary_posted
from app.playbooks.services.shuffle_catalogue import CREDENTIAL_RECHECK_SECONDS
from app.playbooks.services.shuffle_catalogue import category_listing
from app.playbooks.services.shuffle_catalogue import load_catalogue
from app.playbooks.services.shuffle_catalogue import load_environments
from app.playbooks.services.shuffle_catalogue import load_framework
from app.playbooks.services.shuffle_catalogue import load_org_apps
from app.playbooks.services.shuffle_catalogue import load_workflows
from app.playbooks.services.shuffle_catalogue import recheck_credentials
from app.playbooks.services.shuffle_catalogue import recheck_listing
from app.playbooks.services.shuffle_catalogue import recheck_seconds_left
from app.playbooks.services.shuffle_catalogue import shuffle_launch_graph
from app.playbooks.services.shuffle_catalogue import unavailable
from app.playbooks.services.shuffle_catalogue import usage_blocked
from app.playbooks.services.shuffle_client import SETUP_KINDS
from app.playbooks.services.shuffle_client import SHARED_KINDS
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import check_org_family
from app.playbooks.services.shuffle_client import forget_org_family
from app.playbooks.services.shuffle_client import resolve_target
from app.playbooks.services.shuffle_client import runs_blocked_noted
from app.playbooks.services.shuffle_client import shared_kind
from app.playbooks.services.shuffle_datastore_browse import BrowseRefusal
from app.playbooks.services.shuffle_datastore_browse import browse_categories
from app.playbooks.services.shuffle_datastore_browse import browse_keys
from app.playbooks.services.shuffle_files import read_files
from app.playbooks.services.shuffle_notifications import read_notifications
from app.playbooks.services.shuffle_outcome import check_shuffle_outcome
from app.playbooks.services.shuffle_usecases import read_usecases
from app.playbooks.services.template_files import export_for_deployment
from app.playbooks.services.template_repos import BRANCH_RE
from app.playbooks.services.template_repos import REPO_RE
from app.playbooks.services.template_repos import FetchProblem
from app.playbooks.services.template_repos import canonical_repo
from app.playbooks.services.template_repos import delete_pointer
from app.playbooks.services.template_repos import fetch_repo_templates
from app.playbooks.services.template_repos import get_pointer
from app.playbooks.services.template_repos import list_pointers
from app.playbooks.services.template_repos import redact_pointer
from app.playbooks.services.template_repos import save_pointer
from app.playbooks.services.template_repos import template_repo_cache
from app.playbooks.services.velociraptor_catalog import list_collect_artifacts
from app.time_utils import now_utc

playbooks_router = APIRouter()

_scope = AuthHandler().require_any_scope("admin", "analyst")
#: SH7a: routes only an admin's token may call (the handler checks the database role too).
_admin_scope = AuthHandler().require_any_scope("admin")

# The Talon service account reads playbooks, never runs, decides or changes them: every route below that does
# carries refuse_talon_service_account_dependency, as CLAUDE.md asks of routes that start endpoint work
# (tests/test_playbooks_talon_service_account.py). talon-analyst acts through its own proposals instead.


def _graph_invalid_response(exc: GraphValidationError) -> JSONResponse:
    """A graph-validation failure as a 400 (a 422 for a malformed block id, R47) that keeps CoPilot's
    ``{success, message}`` body and adds the full ``issues`` list (fixed texts, located by block id — no bound value
    is echoed)."""
    return JSONResponse(
        status_code=exc.http_status,
        content={"success": False, "message": exc.message, "issues": [issue_as_dict(i) for i in exc.issues]},
    )


def _in_use_response(exc: PlaybookInUse) -> JSONResponse:
    """R20's 409 (a delete, or a move to another customer, while saved playbooks use the row as a sub-playbook)."""
    body = PlaybookInUseOut(message=str(exc.detail), code=exc.code, parents=exc.parents, hidden_parents=exc.hidden_parents)
    return JSONResponse(status_code=409, content=body.model_dump())


def _option_labels(node_input) -> Optional[dict]:
    """The readable labels of a select's real options only (display; the option value is what runs)."""
    labels = getattr(node_input, "option_labels", None) or {}
    out = {o: labels[o] for o in (node_input.options or []) if o in labels}
    return out or None


def _output_out(o: OutputField) -> OutputFieldOut:
    return OutputFieldOut(
        path=o.path,
        type=o.type,
        contains=list(o.contains),
        description=o.description,
        item_fields=list(o.item_fields),
        optional=o.optional,
    )


def _node_type_out(node_type: NodeType, report: Optional[AppStatusReport] = None) -> NodeTypeOut:
    check = report.node(node_type) if report is not None else None
    return NodeTypeOut(
        app=node_type.app,
        # The engine's own class (a value outside the three fails closed by category for both), so the builder and
        # the gate agree.
        taint=effective_taint(node_type),
        trusted_paths=list(node_type.trusted_paths),
        can_fail=node_type.type not in CANNOT_FAIL_TYPES,
        egress=node_type.egress,
        egress_to=list(node_type.egress_to),
        action_type=action_type_of(node_type),
        available=check.available if check is not None else None,
        unavailable_reason=None if (check is None or check.available is True) else check.reason,
        # RB-17: what the run refuses fetched data in, from domain/taint.py's own tables (never a copy).
        refuses_untrusted_prefix=refused_untrusted_prefix(node_type.type),
        refuses_untrusted_destinations=judges_destination_args(node_type.type),
        type=node_type.type,
        label=node_type.label,
        category=node_type.category,
        description=node_type.description,
        icon=node_type.icon,
        output_kind=node_type.output_kind,
        required_scopes=list(node_type.required_scopes),
        risk=node_type.risk,
        output_fields=list(node_type.output_fields),
        # A block registered at runtime (a test's) has no table: it offers the whole output, like before.
        outputs=[_output_out(o) for o in OUTPUT_SCHEMA.get(node_type.type, ())],
        inputs=[
            NodeInputDef(
                name=i.name,
                label=i.label,
                kind=i.kind,
                entity_type=i.entity_type,
                required=i.required,
                options=i.options,
                placeholder=i.placeholder,
                help=i.help,
                option_labels=_option_labels(i),
                contains=list(input_contains(node_type.type, i.name, i.entity_type)),
                accepts_type=input_accepts_type(node_type.type, i.name),
                picker=getattr(i, "picker", None),
                optional_allowed=optional_binding_allowed(node_type, i),
                # RB-17: only a command surface reads true (the builder's command warning); the kind names every refusal.
                refuses_untrusted=refused_untrusted_kind(node_type.type, i.name) == "command",
                refuses_untrusted_kind=refused_untrusted_kind(node_type.type, i.name),
            )
            for i in node_type.inputs
        ],
    )


def _app_out(app: App, check: Check) -> AppOut:
    return AppOut(
        id=app.id,
        label=app.label,
        icon=app.icon,
        description=app.description,
        status=check.status,
        available=check.available,
        reason=None if check.status == "ready" else check.reason,
    )


@playbooks_router.get(
    "/node-types",
    response_model=NodeTypesResponse,
    description=(
        "The vetted library of response-playbook node types (for the builder palette), the apps they belong to, "
        "and whether each app and block is configured (configuration only; no service is contacted)."
    ),
    dependencies=[Security(_scope)],
)
async def list_node_types(session: AsyncSession = Depends(get_db)) -> NodeTypesResponse:
    report = await app_statuses(session)
    return NodeTypesResponse(
        node_types=[_node_type_out(nt, report) for nt in REGISTRY.values()],
        simulate_endpoints=report.simulate,
        apps=[_app_out(a, report.app(a.id)) for a in APPS.values()],
        foreach_outputs=[_output_out(o) for o in FOREACH_OUTPUTS],
        block_outputs=[_output_out(o) for o in BLOCK_OUTPUTS],
        block_status_values=list(BLOCK_STATUS_VALUES),
        block_trusted_paths=list(BLOCK_TRUSTED_PATHS),
    )


@playbooks_router.post(
    "/run",
    response_model=RunResponse,
    description="Launch a response-playbook graph as the signed-in analyst; returns a run id to poll.",
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def run_graph(
    body: RunRequest,
    dry_run: bool = Query(False, description="Resolve and record what would run, without calling any service."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> RunResponse:
    # Block names are display handles, unique per graph ignoring case (a fixed text, no name echoed).
    if has_duplicate_names(n.name for n in body.graph.nodes):
        raise HTTPException(status_code=400, detail=DUPLICATE_BLOCK_NAMES)

    # The one pre-launch gate (empty graph, tenant from the alert/body, structural validation, sub-playbook
    # expansion, change cap, entity provenance), with no side effects. Shared by every launch path so none can
    # skip these checks. A structural failure is a 400 that keeps {success, message} and adds the issue list.
    try:
        prepared = await prepare_launch(body, current_user, session, dry_run=dry_run)
    except GraphValidationError as exc:
        return _graph_invalid_response(exc)
    graph = prepared.graph

    # The read-only collect block runs with no approval: a run naming an artifact that changes an endpoint
    # or its agent never starts (an artifact bound to upstream data is refused when its block runs).
    collect_refusal = launch_collect_refusal(graph)
    if collect_refusal:
        raise HTTPException(status_code=400, detail=collect_refusal)

    # Customer-visible comments: a run may post only a few (for-each posts are capped while it runs).
    comment_nodes = count_comment_nodes(graph)
    if comment_nodes > MAX_COMMENT_WRITES_PER_RUN:
        raise HTTPException(
            status_code=400,
            detail=(
                f"This playbook has {comment_nodes} comment blocks, over the limit of {MAX_COMMENT_WRITES_PER_RUN} "
                f"per run (comments are visible to the customer). Combine them with a Format block."
            ),
        )

    # The hosts the change actions name must be ones the launcher may see (approval re-pins them to the run's customer).
    await check_launch_targets(graph, body.entities, current_user, session, prepared.customer_code)
    # Which saved playbook this run came from — robust whether the builder sends it as a RunRequest field
    # (D26) or in the graph's meta (both are already length-validated).
    meta = body.graph.meta or {}
    # R19: the canvas positions, for the authored blocks the run kept. A sub-playbook block is replaced by the
    # blocks it inlines (``sp/x``), which were never on this canvas, so none of them has a position.
    authored_ids = {n.id for n in body.graph.nodes}
    layout = clean_layout(body.positions, [n.id for n in graph.nodes if n.id in authored_ids])
    run_uuid = await launch_run(
        graph,
        body.entities,
        current_user,
        prepared.customer_code,
        dry_run=dry_run,
        alert_id=prepared.alert_id,
        audit_extra=prepared.notes,
        playbook_id=body.playbook_id or meta.get("playbook_id"),
        playbook_name=body.playbook_name or meta.get("playbook_name"),
        layout=layout,
    )
    return RunResponse(
        success=True,
        message="Dry run started" if dry_run else "Run started",
        run_id=run_uuid,
        status="running",
        node_count=len(graph.nodes),
        dry_run=dry_run,
        warnings=[IssueOut(**issue_as_dict(i)) for i in prepared.warnings],
    )


def _bound_issue_response(code: str, node_id: Optional[str] = None, input_name: Optional[str] = None) -> ValidateResponse:
    """RB-27: /validate's answer for a graph past a size bound: that one issue, located on its block and input when it is
    inside one (the caller's own ids, capped as every located issue is), and nothing else checked."""
    issue = Issue(code, FIXED_MESSAGES[code], "error", node_id[:128] if node_id else None, input_name[:64] if input_name else None)
    return ValidateResponse(valid=False, issues=[IssueOut(**issue_as_dict(issue))], message="The graph has errors")


def _parsed_validate_graph(raw) -> PlaybookGraph:
    """RB-27: parse /validate's raw graph as ``RunRequest`` would, raising the same 422 (``RequestValidationError`` at
    ``body.graph``) for anything that doesn't parse, past ``NODES_PARSE_MAX`` blocks included."""
    try:
        return PlaybookGraph.model_validate(raw)
    except ValidationError as exc:
        errors = [{**e, "loc": ("body", "graph", *e.get("loc", ()))} for e in exc.errors(include_url=False)]
        raise RequestValidationError(errors) from None


@playbooks_router.post(
    "/validate",
    response_model=ValidateResponse,
    description=(
        "Structurally validate a playbook graph (the authored graph, not expanded) and return every issue — "
        "duplicate ids, dangling edges, unknown/unbound inputs, a choice input bound to another block's output, "
        "a NodeRef-bound change target, a data cycle, and so on — plus (R20) a sub-playbook block naming a playbook "
        "the caller can't use, exactly as Save refuses it, and (CF-B2) a command input bound to fetched data, which the run "
        "would refuse, and (RB-12) a block whose app isn't configured on this deployment (`block_unavailable`, a warning: "
        "the block may not run: the check is configuration, stricter than some runners, so the run decides as before). Read-only: creates no run and no audit row. SB-24: the Shuffle check may reuse "
        "Shuffle reads made "
        "under 20 s ago for the same organization (a catalogue refresh or a credential re-check drops them); a launch, an "
        "approval and a run always read Shuffle now. RB-27: a size bound broken inside a block or a link (a typed value, a "
        "reference, an input's name or count, an id, a type, a branch label), or too many links, is answered at once as one "
        "issue located on its block (a launch refuses the same graph with a 422); a graph over 2 MB, past 1,000 blocks or "
        "that doesn't parse is a 422. A sub-playbook the launch couldn't inline (recursion, nesting, a size or work bound) "
        "is `subplaybook_not_expandable`, carrying the launch's own refusal text; so is (RB-35) a block reading the result of a "
        "sub-playbook that can end in more than one block, located on that block. RB-35: a sub-playbook kept for a customer "
        "that isn't the launch context's is `subplaybook_run_customer` (an error, located on the sub-playbook block); with no "
        "customer in the context, a sub-playbook kept for one is `subplaybook_needs_customer` (a warning: the launch would "
        "refuse it); a block reading the result of a sub-playbook that ends in a Join is `subplaybook_result_empty` (a "
        "warning). `playbook_customer_code`, when sent, is the scope the graph will be saved under: the sub-playbook blocks "
        "are then checked exactly as Save checks them (`subplaybook_other_customer`)."
    ),
    dependencies=[Security(_scope)],
)
async def validate_graph_route(
    body: ValidateRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ValidateResponse:
    # RB-27: a bound broken inside one block or link, and the link count, are one located issue in a 200, as the issues
    # panel shows every other problem (a launch refuses the same graph with a 422). Past ``NODES_PARSE_MAX`` blocks, or a
    # graph that doesn't parse, is the 422 ``RunRequest`` gives.
    located = graph_bound_location(body.graph)
    if located is not None and (located.code in LOCATED_BOUND_CODES or located.code == "too_many_edges"):
        return _bound_issue_response(located.code, located.node_id, located.input)
    body.graph = _parsed_validate_graph(body.graph)
    issues = list(validate_graph(body.graph))
    # RB-27: an oversized graph is reported alone, at once: never expanded, resolved, availability- or Shuffle-checked.
    if any(i.code in ("too_many_nodes", "too_many_edges") for i in issues):
        return ValidateResponse(valid=False, issues=[IssueOut(**issue_as_dict(i)) for i in issues], message="The graph has errors")
    # R20: the same reference check Save makes (a read of the referenced rows' customers only, and only when a block
    # names one). RB-35: with the Save dialog's customer (``playbook_customer_code``, sent) it is exactly Save's check,
    # ``subplaybook_other_customer`` included, so the issues panel never says "valid" for a graph Save will refuse;
    # without it the scope Save will use is unknown, and only visibility is checked.
    if "playbook_customer_code" in body.model_fields_set:
        save_scope, self_id = save_scope_context(getattr(body, "playbook_customer_code", None), body.playbook_id)
        issues += await subplaybook_reference_issues(body.graph.model_dump(), current_user, session, scope=save_scope, self_id=self_id)
    else:
        issues += await subplaybook_reference_issues(body.graph.model_dump(), current_user, session)
    # SH1: the Shuffle blocks against the customer's Shuffle (their risk recomputed from Shuffle's hints), on the graph
    # as a launch expands it, so a Shuffle block a sub-playbook brings in is checked too. No customer, a customer the
    # caller can't use, or a Shuffle that can't be checked is a warning here (each its own): /validate never refuses
    # for them, the launch does.
    # RB-35: the launch context is resolved once (``resolve_launch_customer``, an alert read at most) and shared by the
    # sub-playbook expansion (another customer's sub-playbook is refused with the launch's text) and the Shuffle check.
    # A context the launch would refuse, or can't read, is the launch's own refusal, and a graph checked with no customer
    # (an author's draft) has none to judge by: /validate then checks visibility only, as Save's own check does.
    launch_context: Dict[str, Any] = {}

    async def _launch_customer() -> Tuple[str, Optional[str]]:
        if "value" not in launch_context:
            try:
                code, _alert = await resolve_launch_customer(body.alert_id, body.customer_code, current_user, session)
            except HTTPException:
                launch_context["value"] = ("refused", None)
            except Exception:
                launch_context["value"] = ("error", None)
            else:
                launch_context["value"] = ("ok", code)
        return launch_context["value"]

    run_customer: Any = ANY_SCOPE
    no_customer = False
    if any(n.type == "subplaybook" for n in body.graph.nodes):
        outcome, code = await _launch_customer()
        if outcome == "ok" and code:
            run_customer = code
        no_customer = outcome == "ok" and not code
    checked, not_expandable = await expand_for_checks(body.graph, current_user, session, run_customer=run_customer)
    # RB-27: a sub-playbook the launch couldn't inline (recursion, depth, a size or work bound) is an error here too, with
    # the launch's own refusal text, unless a check above already reported a sub-playbook block's problem.
    # RB-35: another customer's sub-playbook is its own code (``subplaybook_run_customer``: it depends on the launch
    # context, so the builder can re-judge it when the context changes), located on the top-level sub-playbook block; a
    # block reading an ambiguous result is located on that block.
    if not_expandable:
        sub_ids = {n.id for n in body.graph.nodes if n.type == "subplaybook"}
        if not any(i.severity == "error" and (i.code == "subplaybook_unavailable" or i.node_id in sub_ids) for i in issues):
            located = not_expandable.code is not None and not_expandable.node_id is not None
            issues.append(
                Issue(
                    RUN_CUSTOMER_CODE if not_expandable.code == RUN_CUSTOMER_CODE else "subplaybook_not_expandable",
                    not_expandable.message,
                    "error",
                    not_expandable.node_id[:128] if located else None,
                    not_expandable.input[:64] if located and not_expandable.input else None,
                ),
            )
    elif checked is not None and no_customer:
        # RB-35: a context with no customer (an author's draft) is checked for visibility above; the launch with that same
        # context refuses every customer's sub-playbook, so say so as a warning (``valid`` unchanged, as Shuffle's
        # ``shuffle_needs_customer``), located on the block.
        _strict, refusal = await expand_for_checks(body.graph, current_user, session, run_customer=None)
        if refusal is not None and refusal.code == RUN_CUSTOMER_CODE:
            issues.append(
                _issue(
                    "subplaybook_needs_customer",
                    node_id=refusal.node_id[:128] if refusal.node_id else None,
                    input=refusal.input[:64] if refusal.node_id and refusal.input else None,
                    severity="warning",
                ),
            )
    # RB-35: a block reading the result of a sub-playbook that ends in a Join reads nothing (a Join has no result).
    if checked is not None:
        for reader_id, reader_input in join_result_reads(body.graph.model_dump(), checked.model_dump()):
            issues.append(_issue("subplaybook_result_empty", node_id=reader_id[:128], input=reader_input, severity="warning"))
    # SH5: a JSON-mode Format value left to fill, as the launch refuses it (on the graph the launch would run).
    issues += format_fill_issues(checked if checked is not None else body.graph)
    # RB-12: which of the graph's (expanded) block types /node-types reports unavailable on this deployment: the same
    # source (``app_statuses``), checking only the requirements those types name (a logic-only graph reads nothing).
    # Before the Shuffle step, which may release the connection (SB-14/RB-8); nothing loaded before this is used after a
    # failed check's rollback (``checked`` is a parsed graph, the user comes from its own session).
    avail_graph = checked if checked is not None else body.graph
    avail_types = {n.type for n in avail_graph.nodes[:MAX_NODES] if isinstance(n.type, str)}
    unavailable = (await app_statuses(session, only=requirements_of(avail_types))).unavailable(avail_types) if avail_types else {}
    # CF-B2: a free-text command input bound to fetched data, which the run refuses: the same computation as the
    # executor's refusal (``untrusted_command_issues``), on the same expanded graph. Needs no customer. Computed once the
    # Shuffle blocks are resolved below (SH7b: a category block's ``arg._value`` becomes the vendor's real input, maybe a
    # destination), on the graph the run would hold, and listed here, in its place.
    taint_at = len(issues)
    taint_graph = checked if checked is not None else body.graph
    if checked is None:
        # A sub-playbook that can't be inlined is reported by its own check (R20) and refused by the launch.
        if any(n.type in SHUFFLE_ANY_TYPES for n in body.graph.nodes):
            issues.append(_issue("shuffle_unchecked", severity="warning"))
    elif any(n.type in SHUFFLE_ANY_TYPES for n in checked.nodes):
        outcome, customer_code = await _launch_customer()
        if outcome == "refused":
            issues.append(_issue("shuffle_customer_refused", severity="warning"))
        elif outcome == "error":
            issues.append(_issue("shuffle_unchecked", severity="warning"))
        else:
            if not customer_code:
                issues.append(_issue("shuffle_needs_customer", severity="warning"))
            else:
                try:
                    # SB-24: /validate only may reuse the fresh reads made moments ago for this org; a launch never does.
                    resolved, shuffle_issues = await shuffle_launch_graph(checked, customer_code, session, network=True, reuse_fresh=True)
                except Exception:
                    issues.append(_issue("shuffle_unchecked", severity="warning"))
                else:
                    issues += shuffle_issues
                    taint_graph = resolved
    issues[taint_at:taint_at] = untrusted_command_issues(taint_graph)
    # RB-12: warnings only (``valid`` unchanged). A Shuffle block already reported by ``shuffle_unavailable`` isn't again.
    skip = SHUFFLE_ANY_TYPES if any(i.code == "shuffle_unavailable" for i in issues) else ()
    issues += unavailable_block_issues(avail_graph, unavailable, skip_types=skip)
    return ValidateResponse(
        valid=not any(i.severity == "error" for i in issues),
        issues=[IssueOut(**issue_as_dict(i)) for i in issues],
        message="The graph is valid" if not any(i.severity == "error" for i in issues) else "The graph has errors",
    )


@playbooks_router.get(
    "/runs/{run_uuid}",
    response_model=RunStatusResponse,
    description="A run's live status and per-node results — the builder polls this after launching.",
    dependencies=[Security(_scope)],
)
async def run_status(
    run_uuid: str,
    current_user: User = Depends(AuthHandler().get_current_user),
) -> RunStatusResponse:
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run = loaded["run"]

    def _iso(dt) -> Optional[str]:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z" if dt else None

    # R13: this route self-opens its own session (so the three decision routes' internal calls keep the
    # ``(run_uuid, current_user)`` signature) for the view check and the per-caller can_decide/can_withdraw
    # flags. Visibility is launcher / admin / in-tenant responder; 404 — not 403 — so a run id reveals
    # nothing to someone who should not see it. Checked first, so an unauthorised read changes nothing.
    async with AsyncSessionLocal() as session:
        if not await can_view_run(current_user, run, session):
            raise HTTPException(status_code=404, detail="Run not found")
    # R18: a run a restart left 'running' is settled 'interrupted' (a few guarded UPDATEs, never an execution).
    loaded = await reap_loaded(loaded)
    run = loaded["run"]
    # RB-5b: a failed run still holding open blocks (its crash settle never ran) has them settled as RB-5 would have
    # (closed, never re-run); best effort, and never a run this process still holds.
    if await settle_failed_run_on_read(loaded):
        loaded = await load_run(run_uuid, reap=False) or loaded
        run = loaded["run"]
    # PB-12: a cancelled run whose in-flight block lost its owner to a restart has it settled as the cancel would have.
    if await settle_cancelled_run_on_read(loaded):
        loaded = await load_run(run_uuid, reap=False) or loaded
        run = loaded["run"]
    # R15: an approval past its TTL settles 'expired' on read (its downstream skipped), without a click. CF-8: a block
    # reading it through an optional binding runs with its default, as the launcher (never an endpoint action). RB-34:
    # the expiries are committed in this read; their downstream (a CF-8 default write included) settles in the
    # background, and this read waits for it at most ``EXPIRY_READ_WAIT_SECONDS``. A client disconnect never cancels it.
    if await expire_stale_approvals(run_uuid, loaded=loaded):
        loaded = await load_run(run_uuid) or loaded
        run = loaded["run"]
    # Run data, behind the same visibility check as the results: the graph and entities it ran with.
    names = snapshot_block_names(run)
    now_naive = now_utc().replace(tzinfo=None)
    prompt_hours = prompt_ttl_hours()  # PB-5: one window for every prompt row of this read
    # R17: nothing on a cancelled run can be decided or withdrawn any more. RB-5: nor on a failed or finished one (a row
    # an engine crash left open before RB-5 included).
    finished = run.status in TERMINAL_RUN_STATUSES
    # R18: nothing on an interrupted run can be decided until a person resumes it (a withdraw still can be).
    blocked = run.status in FROZEN_RUN_STATUSES
    # R47: the run's recorded endpoint mode no longer matches the switch, so an approval or a resume would be refused
    # ('mode_changed'): said up front, while can_decide stays (Deny and Withdraw still close the action).
    mode_changed = mode_mismatch(run)

    # SB-3: the Shuffle blocks that may have run and recorded their run, which may be checked in Shuffle.
    checkable = {n.node_id for n in loaded["nodes"] if shuffle_outcome_checkable(run, n)}
    # RB-39: whether an open prompt's question carries fetched data, by the approvals queue's own function (the graph read
    # once, and only when a prompt is open; fails closed as the queue does).
    prompt_untrusted = question_provenance_for(run, [n.node_id for n in loaded["nodes"] if n.status == "awaiting_prompt"])
    # RB-36: what this poll serializes of the blocks' results and recorded inputs, at most ``RUN_READ_BYTES`` in all
    # (a decision waiting on a person, or an approved change running, first), measured off the event loop. The flags
    # below read the stored values.
    view_items = [
        (n.node_id, n.data, getattr(n, "resolved_inputs", None), n.status in ("awaiting_approval", "awaiting_prompt", "running"))
        for n in loaded["nodes"]
    ]
    views = await asyncio.to_thread(read_views, view_items)

    async with AsyncSessionLocal() as session:
        # R18: who may resume the run or settle its interrupted blocks (only read when there is something to recover).
        # SB-3: the same rule says who may check a Shuffle block in Shuffle.
        recover = None
        if run.status == "interrupted" or any(n.status == "interrupted" for n in loaded["nodes"]) or checkable:
            try:
                recover = await recovery_basis(current_user, run, loaded["nodes"], session)
            except Exception:
                recover = None
        # R18: what still holds the interrupted blocks (a live host lock, a background finish) and what a resume would do,
        # so neither Re-run nor Resume is offered when the route would refuse it.
        held: dict = {}
        outlook = None
        if recover is not None and run.status not in TERMINAL_RUN_STATUSES:
            busy, held = await recovery_holds(run, loaded["nodes"])
            if run.status == "interrupted":
                outlook = resume_outlook(run, loaded["nodes"], busy, set(held))

        async def _node_out(n) -> NodeRunOut:
            # can_withdraw: the launcher may cancel an own change still awaiting approval. can_decide: only
            # an awaiting change action, computed against the current caller; guarded so a missing agents
            # row (an awaiting node whose host can't be resolved) is False, never a 500.
            can_withdraw = launcher_matches(current_user, run) and n.status == "awaiting_approval" and not finished
            can_decide = False
            if n.status == "awaiting_approval" and not blocked:
                data = n.data if isinstance(n.data, dict) else {}
                pending = data.get("pending_inputs") if isinstance(data.get("pending_inputs"), dict) else {}
                host = str((pending or {}).get("hostname") or "").strip()
                try:
                    can_decide = await can_decide_node(current_user, run, REGISTRY.get(n.node_type), host, session)
                except Exception:
                    can_decide = False
            # R15 (D29's approval card): the expiry, by the server's clock, only while the node awaits approval.
            expires_at = expires_in = None
            if n.status == "awaiting_approval":
                deadline = approval_deadline(getattr(n, "awaiting_since", None), run.created_at)
                if deadline is not None:
                    expires_at = _iso(deadline)
                    expires_in = max(0, int((deadline - now_naive).total_seconds()))
            # PB-5: an open prompt's own deadline, and whether it is past it (only on an interrupted run: see the schema).
            prompt_deadline_at, prompt_expires_in, prompt_past_window = prompt_expiry_view(n, run, now_naive, prompt_hours)
            snapshot = getattr(n, "target_snapshot", None)
            busy_now = n.status == "interrupted" and node_is_busy(run_uuid, n.node_id)
            outcomes = settle_outcomes(run, n) if recover is not None and not busy_now else []
            if n.node_id in held:  # R18: its host lock from the interrupted attempt still lives: Skip only, for now
                outcomes = [o for o in outcomes if o != "rerun"]
            recorded = getattr(n, "resolved_inputs", None)
            ran_ms = node_duration(n.status, getattr(n, "started_at", None), getattr(n, "finished_at", None), recorded)
            return NodeRunOut(
                node_id=n.node_id,
                node_type=n.node_type,
                status=n.status,
                summary=n.summary,
                data=views[n.node_id][0],
                error=n.error,
                decided_by=n.decided_by,
                started_at=_iso(n.started_at),
                finished_at=_iso(n.finished_at),
                name=names.get(n.node_id),
                can_decide=can_decide,
                can_withdraw=can_withdraw,
                # PB-5: an open prompt always says when it began waiting (a row from before PB-5 has no awaiting_since:
                # when it was claimed, else the run's launch), the reference its answer window is measured from.
                awaiting_since=_iso(
                    prompt_waiting_since(getattr(n, "awaiting_since", None), getattr(n, "started_at", None), run.created_at)
                    if n.status == "awaiting_prompt"
                    else getattr(n, "awaiting_since", None),
                ),
                approval_expires_at=expires_at,
                approval_expires_in_seconds=expires_in,
                prompt_expires_at=_iso(prompt_deadline_at),
                prompt_expires_in_seconds=prompt_expires_in,
                prompt_past_window=prompt_past_window,
                target_snapshot=snapshot if isinstance(snapshot, dict) else None,
                attempt=int(getattr(n, "attempt", 0) or 0),
                can_settle=bool(outcomes),
                settle_outcomes=outcomes,
                lock_held_until=_iso(held.get(n.node_id)),
                still_finishing=busy_now,
                can_check_shuffle=(
                    recover is not None and n.node_id in checkable and not node_is_busy(run_uuid, n.node_id) and not mode_changed
                ),
                resolved_inputs=dict_or_none(views[n.node_id][1]),
                input_sources=dict_or_none(getattr(n, "input_sources", None)),
                duration_ms=ran_ms,
                duration_precision=duration_precision(n.started_at, n.finished_at) if ran_ms is not None else None,
                untrusted_inputs=prompt_untrusted.get(n.node_id) if n.status == "awaiting_prompt" else None,
            )

        node_outs = [await _node_out(n) for n in loaded["nodes"]]
        # RB-8: a queued block is a 'pending' row; only those are reported as waiting for a slot.
        pending_ids = {n.node_id for n in loaded["nodes"] if n.status == "pending"}
        # R17: whether this caller may cancel the run (the same rule the cancel route applies), for D33's button.
        try:
            can_cancel = (
                run.status not in TERMINAL_RUN_STATUSES and (await cancel_basis(current_user, run, loaded["nodes"], session)) is not None
            )
        except Exception:
            can_cancel = False

    return RunStatusResponse(
        run_id=run.run_uuid,
        status=run.status,
        mode=getattr(run, "mode", "live"),
        simulated=getattr(run, "simulated", False),
        dry_run=run.dry_run,
        customer_code=run.customer_code,
        alert_id=run.alert_id,
        created_by=run.created_by,
        created_at=_iso(run.created_at),
        completed_at=_iso(run.completed_at),
        node_count=run.node_count,
        ok_count=run.ok_count,
        nodes=node_outs,
        can_cancel=can_cancel,
        in_flight=sum(1 for n in loaded["nodes"] if n.status == "running"),
        queued_blocks={nid: why for nid, why in queued_blocks(run_uuid).items() if nid in pending_ids},
        can_resume=(
            run.status == "interrupted" and recover is not None and outlook is not None and not resume_blocked(outlook) and not mode_changed
        ),
        mode_changed=mode_changed,
        interrupted_by=interrupted_cause(run, loaded["nodes"]),
        needs_settle=list(outlook["needs_settle"]) if outlook is not None else [],
        waiting_for_lock={nid: _iso(held.get(nid)) for nid in outlook["waiting_for_lock"]} if outlook is not None else {},
        still_finishing=list(outlook["still_finishing"]) if outlook is not None else [],
        heartbeat_at=_iso(getattr(run, "heartbeat_at", None)),
        playbook_name=snapshot_playbook_name(run),
        graph=snapshot_graph(run),
        entities=snapshot_entities(run),
        layout=snapshot_layout(run),
        summary_posted=snapshot_summary_posted(run),
    )


#: RB-18: the fixed refusal of a history cursor that is malformed or was issued for another scope (never echoes it).
BAD_RUNS_CURSOR = "The run history can't continue from this point. Load it again from the start."


@playbooks_router.get(
    "/runs",
    response_model=RunHistoryResponse,
    description=(
        "Recent playbook runs — your own (an admin sees all) — for the history view, newest first by launch time. Paged: "
        "pass next_cursor as before (with the same scope) to read older runs; has_more says older runs may exist. A "
        "decidable page can be short, even empty, while has_more is true: keep paging. So can any page of a non-admin: a "
        "run you may no longer view (its customer or its alert's tags taken from you) is left out. A malformed cursor, or one from "
        "another scope, is a 400 asking you to load the history again from the start."
    ),
    dependencies=[Security(_scope)],
)
async def run_history(
    limit: int = Query(30, ge=1, le=100),
    scope: Optional[str] = Query(
        None,
        pattern="^(mine|decidable)$",
        description="mine (runs you launched) | decidable (runs with a change action you may decide). Omit for the default view.",
    ),
    before: Optional[str] = Query(None, description="next_cursor of the previous page (opaque); omit for the newest runs."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> RunHistoryResponse:
    # A direct call (tests) leaves the Query defaults in place: they are not values.
    raw = before if isinstance(before, str) else None
    scope_v = scope if isinstance(scope, str) else None
    key_name = scope_v or "default"
    key = None
    if raw is not None:
        # RB-18: validated before any query; the refusal is a fixed text, never the cursor.
        decoded = decode_run_cursor(raw)
        if decoded is None or decoded[2] != key_name:
            raise HTTPException(status_code=400, detail=BAD_RUNS_CURSOR)
        key = (decoded[0], decoded[1])

    # R13: 'decidable' lists runs with a node this caller may approve (in-tenant responders/admins); 'mine'
    # is always the caller's own; the default is the caller's own, or every run for an admin.
    async def _list():
        if scope_v == "decidable":
            return await decidable_runs_page(current_user, session, limit=limit, before=key)
        admin = "admin" in user_scopes(current_user)
        all_runs = scope_v != "mine" and admin

        async def _page(reap: bool):
            rows = await list_runs(current_user.username, limit=limit + 1, all_runs=all_runs, before=key, reap=reap)
            more = len(rows) > limit
            rows = rows[:limit]
            return rows, (run_cursor_key(rows[-1]) if more and rows else None)

        if admin:
            return await _page(True)

        async def _viewable(rows):
            # RB-28: a non-admin's own runs are listed only while they may still view them (the run's customer, its
            # alert's tags, the launcher by id). The cursor follows the unfiltered page, so nothing is skipped or read twice.
            ids = sorted({r.alert_id for r in rows if r.alert_id is not None})
            if ids:
                try:
                    await run_access.visible_alert_ids(current_user, ids, session)
                except Exception:
                    pass
            kept = []
            for r in rows:
                try:
                    if await can_view_run(current_user, r, session):
                        kept.append(r)
                except Exception:
                    continue
            return kept

        # RB-28 (R18's rule): read without settling, keep what the caller may view, and settle only those, so a read
        # never changes a run its reader may not view; read again when the settle changed one.
        rows, next_key = await _page(False)
        kept = await _viewable(rows)
        if kept and await reap_listed_runs(kept):
            rows, next_key = await _page(False)
            kept = await _viewable(rows)
        return kept, next_key

    runs, next_key = await _list()
    # R15: listed runs whose approvals passed their TTL settle 'expired' (the decidable list does it itself).
    if scope_v != "decidable":
        open_runs = [r.run_uuid for r in runs if r.status in ("awaiting_approval", "running")]
        if open_runs and await expire_stale_approvals_in(open_runs):
            runs, next_key = await _list()

    def _iso(dt) -> Optional[str]:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z" if dt else None

    return RunHistoryResponse(
        runs=[
            RunHistoryItem(
                run_id=r.run_uuid,
                status=r.status,
                dry_run=r.dry_run,
                alert_id=r.alert_id,
                customer_code=r.customer_code,
                node_count=r.node_count,
                ok_count=r.ok_count,
                created_by=r.created_by,
                created_at=_iso(r.created_at),
                completed_at=_iso(r.completed_at),
                playbook_name=snapshot_playbook_name(r),
                mode=getattr(r, "mode", "live"),
                simulated=getattr(r, "simulated", False),
                needs_resume=r.status == "interrupted",
            )
            for r in runs
        ],
        next_cursor=encode_run_cursor(next_key[0], next_key[1], key_name) if next_key else None,
        has_more=next_key is not None,
    )


#: R22: the fixed refusal of an unknown approvals scope.
BAD_APPROVALS_SCOPE = "scope must be decidable or mine"


@playbooks_router.get(
    "/approvals",
    response_model=ApprovalsResponse,
    description=(
        "The approvals queue. scope=decidable (the default): every change action awaiting approval that you may approve "
        "or deny now, in your customers, whoever launched it (empty_reason says why the list is empty when your role "
        "decides no endpoint change or you have no customers). scope=mine: the change actions awaiting approval on runs "
        "you launched, each with whether you may decide it. Newest first, at most 200 (truncated says when more matched). "
        "Apart from them, prompts (kind 'prompt') lists open prompts: decidable, those you may answer (your own runs', any "
        "for an admin, your customers' for a responder); mine, your runs' open prompts. Never a cancelled, failed or "
        "completed run's. can_answer follows the respond route, prompt_count (the answerable ones) is kept apart from the "
        "approvals, prompts_truncated says when more matched, and prompts never expire. "
        "No endpoint action runs from this read: approvals past their 60-minute window expire and their downstream "
        "settles in the background, where a block that reads an expired change through an optional binding runs with "
        "its default, as the run's launcher (a Format or an alert comment, never an endpoint action)."
    ),
    dependencies=[Security(_scope)],
)
async def playbook_approvals(
    response: Response,
    scope: str = Query("decidable", description="decidable (approvals you may decide) | mine (your runs)."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ApprovalsResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        # Refused here, not by a Query pattern: the app's validation handler answers {message, details} without
        # 'success', and the queue's refusals are {success: false, message} like every other.
        if scope not in APPROVAL_SCOPES:
            raise HTTPException(status_code=422, detail=BAD_APPROVALS_SCOPE)
        return await list_approvals(current_user, session, scope)
    finally:
        await session.close()  # the queue is plain values by now


@playbooks_router.post(
    "/runs/{run_uuid}/post-summary",
    description=(
        "Post a collated summary of the run's node results as a comment on the alert it was launched from. Posted once, "
        "for a final run only: refused with {success, message, code} 409 summary_not_final (running, awaiting a decision, "
        "interrupted, or a block still finishing) or 409 summary_already_posted (with summary_posted: {by, at})."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
    responses={409: {"model": SummaryRefusalOut}},
)
async def post_run_summary_route(
    run_uuid: str,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    try:
        result = await post_run_summary(run_uuid, current_user)
    except SummaryRefused as exc:
        body = SummaryRefusalOut(message=str(exc.detail), code=exc.code, summary_posted=exc.posted)
        content = body.model_dump()
        if content.get("summary_posted") is None:
            content.pop("summary_posted", None)
        return JSONResponse(status_code=409, content=content)
    message = f"Summary posted to alert #{result['alert_id']}"
    if result.get("redactions"):
        message += f" — {result['redactions']} secret-looking value(s) redacted"
    if result.get("truncated"):
        message += " (some results left out for length)"
    return {"success": True, "message": message, **result}


# Every node-scoped route declares ``{node_id:path}``: a sub-playbook's inner nodes are slash-namespaced
# (``sub/q``), and the default single-segment converter would 404 before the handler ran. ``run_uuid`` stays
# a single segment (UUIDs carry no slash). Any future node-scoped route (withdraw/settle/undo/rerun) must
# use ``{node_id:path}`` for the same reason.
@playbooks_router.post(
    "/runs/{run_uuid}/nodes/{node_id:path}/approve",
    response_model=RunStatusResponse,
    description=(
        "Approve a pending change action and run it as you (admin/responder). Returns the updated run. An approval-time "
        "guard refuses with {success, message, code, ...}: target_changed / already_in_state / drift (409), host_locked "
        "(409), lock_unavailable (503, the lock store didn't answer), rate_limited (429 with Retry-After), mode_changed (409: "
        "the run was launched with another endpoint mode than the current switch; nothing ran), shuffle_check_failed / "
        "shuffle_org_shared / shuffle_runs_blocked (409, a Shuffle change block: retryable, the block keeps waiting)."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
    responses={409: {"model": ApprovalRefusalOut}, 429: {"model": ApprovalRefusalOut}, 503: {"model": ApprovalRefusalOut}},
)
async def approve_run_node(
    run_uuid: str,
    node_id: str,
    self_approve: bool = Query(False, description="Confirm approving a change action you launched yourself (recorded as a self-approval)."),
    confirm_hostname: Optional[str] = Query(None, description="Re-typed hostname confirming a change action on a critical asset."),
    acknowledge_drift: bool = Query(
        False,
        description="Approve although the target host changed since the action was queued (the 'drift' refusal's diff).",
    ),
    drift_fingerprint: Optional[str] = Query(
        None,
        pattern="^[0-9a-f]{16}$",
        description="The 'drift' refusal's drift_fingerprint, so the acknowledgement names the diff you reviewed.",
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    try:
        await decide_approve(
            run_uuid,
            node_id,
            current_user,
            allow_self=self_approve,
            confirm_hostname=confirm_hostname,
            # ``is True`` / isinstance: a direct call leaves the Query defaults, which are truthy objects.
            acknowledge_drift=acknowledge_drift is True,
            drift_fingerprint=drift_fingerprint if isinstance(drift_fingerprint, str) else None,
        )
    except ApprovalRefused as exc:
        body = ApprovalRefusalOut(
            message=str(exc.detail),
            code=exc.code,
            diff=exc.diff or None,
            drift_fingerprint=exc.fingerprint,
            holder_run_id=exc.holder_run_id,
            retry_after_seconds=exc.retry_after,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump(exclude_none=True), headers=exc.headers)
    return await run_status(run_uuid, current_user)


@playbooks_router.post(
    "/runs/{run_uuid}/nodes/{node_id:path}/deny",
    response_model=RunStatusResponse,
    description=(
        "Deny a pending change action so it never runs. Returns the updated run. RB-10: An optional `reason`, at most 500 characters after trimming, with no control or invisible characters and no line or paragraph separators (tabs and new lines are fine): a 422 with a fixed message that never repeats it. Stored as the block's reason and audited."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def deny_run_node_route(
    run_uuid: str,
    node_id: str,
    body: DenyRequest = DenyRequest(),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> RunStatusResponse:
    # RB-10: the schema already cleaned the reason (trimmed, CRLF folded, bounded); ``decide_deny`` checks it again.
    await decide_deny(run_uuid, node_id, current_user, body.reason or "")
    return await run_status(run_uuid, current_user)


@playbooks_router.post(
    "/runs/{run_uuid}/nodes/{node_id:path}/respond",
    response_model=RunStatusResponse,
    description=(
        "Answer a Prompt block with one of its options; the deferred downstream then runs. Returns the updated run. "
        "mode_changed (409, {success, message, code}): the run was launched with another endpoint mode than the current "
        "switch, so nothing is answered and nothing runs (cancel the run to close the prompt)."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
    responses={409: {"model": ApprovalRefusalOut}},
)
async def respond_run_node(
    run_uuid: str,
    node_id: str,
    body: RespondRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    try:
        await decide_respond(run_uuid, node_id, current_user, (body.option or "").strip())
    except ApprovalRefused as exc:
        # RB-6: a coded refusal (mode_changed) answers like the approve route's, so the card can read its code.
        refusal = ApprovalRefusalOut(message=str(exc.detail), code=exc.code)
        return JSONResponse(status_code=exc.status_code, content=refusal.model_dump(exclude_none=True), headers=exc.headers)
    return await run_status(run_uuid, current_user)


@playbooks_router.post(
    "/runs/{run_uuid}/nodes/{node_id:path}/withdraw",
    response_model=RunStatusResponse,
    description=(
        "Withdraw a pending change action you launched so it never runs. Returns the updated run. RB-10: An optional `reason`, at most 500 characters after trimming, with no control or invisible characters and no line or paragraph separators (tabs and new lines are fine): a 422 with a fixed message that never repeats it. Stored as the block's reason and audited. "
        "The body is optional."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def withdraw_run_node_route(
    run_uuid: str,
    node_id: str,
    body: WithdrawRequest = WithdrawRequest(),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> RunStatusResponse:
    # Launcher-only (R13): ``decide_withdraw`` 404s anyone who did not launch the run.
    await decide_withdraw(run_uuid, node_id, current_user, reason=body.reason or "")
    return await run_status(run_uuid, current_user)


@playbooks_router.post(
    "/runs/{run_uuid}/cancel",
    response_model=RunStatusResponse,
    description=(
        "Cancel a run: later waves never start, in-flight read blocks are stopped, and pending, awaiting-approval and "
        "awaiting-prompt blocks are cancelled. A write or change block already running finishes and records its result. "
        "The launcher, an admin, or someone who may decide one of its open blocks; anyone who can see the run gets a 409 "
        "once it is finished or already cancelled, anyone else a 404. Returns the updated run; keep polling while its "
        "in_flight is above 0."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def cancel_run_route(
    run_uuid: str,
    current_user: User = Depends(AuthHandler().get_current_user),
) -> RunStatusResponse:
    # Who may cancel is ``run_access.cancel_basis`` (R17), applied in ``decide_cancel``; unauthorised is a 404.
    await decide_cancel(run_uuid, current_user)
    return await run_status(run_uuid, current_user)


@playbooks_router.post(
    "/runs/{run_uuid}/resume",
    response_model=RunStatusResponse,
    description=(
        "Resume a run a backend restart interrupted, as its launcher: interrupted read blocks and pending blocks run "
        "again, an interrupted change action is re-queued for a fresh approval (never run by a resume), and an "
        "interrupted write waits for POST /runs/{id}/nodes/{node}/settle. A dry run re-runs everything. The launcher, an "
        "admin or a decider of one of its blocks; anyone who can see the run gets a 409 when it is not interrupted (or "
        "cancelled), when it was launched under another endpoint mode than the current one, or when a resume would move "
        "nothing (every block left needs Re-run/Skip, its host lock or its background finish: the 409 names them), anyone "
        "else a 404. Nothing is ever executed from a read: a GET only marks a run interrupted. Returns the updated run; "
        "keep polling."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def resume_run_route(
    run_uuid: str,
    current_user: User = Depends(AuthHandler().get_current_user),
) -> RunStatusResponse:
    # Who may resume is ``run_access.recovery_basis`` (R18), applied in ``decide_resume``; unauthorised is a 404.
    await decide_resume(run_uuid, current_user)
    out = await run_status(run_uuid, current_user)
    out.message = "Run resumed"
    return out


@playbooks_router.post(
    "/runs/{run_uuid}/nodes/{node_id:path}/settle",
    response_model=RunStatusResponse,
    description=(
        "Settle a block a backend restart (or a timeout) interrupted, which may have run: 'rerun' runs it once more (a "
        "change action is re-queued for a fresh approval instead, never run here; a for-each write can only be "
        "skipped) or 'skip' leaves it not re-run and skips what reads it. The run then resumes as its launcher. The "
        "launcher, an admin or a decider; anyone else a 404. A block that isn't interrupted, a finished or cancelled "
        "run, a run launched under another endpoint mode than the current one, or a change whose host lock from the "
        "interrupted attempt is still held is a 409. Settling a block of an interrupted run resumes the rest of it too, "
        "and the answer's message says so. Returns the updated run."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def settle_run_node_route(
    run_uuid: str,
    node_id: str,
    body: SettleRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
) -> RunStatusResponse:
    _task, prepared = await settle_interrupted_block(run_uuid, node_id, current_user, body.outcome)
    out = await run_status(run_uuid, current_user)
    # R18: settling a block of an interrupted run resumes the rest of it too; the person is told so.
    out.message = settle_message(prepared)
    return out


@playbooks_router.post(
    "/runs/{run_uuid}/nodes/{node_id:path}/shuffle_outcome",
    response_model=RunStatusResponse,
    description=(
        "SB-3: check a Shuffle block that may have run (interrupted, or an error that may have run) in Shuffle, from "
        "Shuffle's own record of the run it recorded as it started (one read; nothing is ever re-run, approved or "
        "stopped). FINISHED with every step a success or skipped and no app refusal: the block becomes ok with the "
        "recorded (scrubbed) result and its normal path runs. ABORTED or FAILED with no step a success: an error that "
        "did not run, and its failure path runs. Any other final run (a failed or refused step, a failed run with a step "
        "done): nothing changes, the block is noted as one Shuffle's record can't settle and is no longer offered. "
        "Anything else (still executing, not found, unreadable): nothing changes and the message says Shuffle can't tell "
        "yet; try again later (one check of a block per 30 s). After a change the run's remaining blocks are judged "
        "again as its launcher (a completed run is reopened for that). The launcher, an admin or a decider, with access "
        "to the run's customer; anyone else a 404. 409 (fixed texts): not a Shuffle block, no run recorded, already "
        "settled, final and only partly done, still finishing, a check of it already under way or moments ago, another "
        "block's check reading Shuffle right now, a cancelled or failed run, another endpoint mode, a "
        "launcher whose account is gone, the customer's Shuffle not set up or mapped to another organization since the "
        "run, or shared with another customer (code shuffle_org_shared). Returns the updated run with shuffle_outcome "
        "ok | failed | unchanged."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def shuffle_outcome_route(
    run_uuid: str,
    node_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    try:
        decision, message = await check_shuffle_outcome(run_uuid, node_id, current_user)
    except ShuffleError as exc:
        if exc.kind in SHARED_KINDS:
            return _library_conflict(str(exc), SHARED_ORG_CODE)
        raise HTTPException(status_code=409, detail=str(exc)) from None
    out = await run_status(run_uuid, current_user)
    out.message = message
    out.shuffle_outcome = decision
    return out


# --- the saved-playbook library ---------------------------------------------------------------


@playbooks_router.get(
    "/library",
    response_model=PlaybookListResponse,
    description="Saved playbooks the caller can see, plus the built-in starter templates.",
    dependencies=[Security(_scope)],
)
async def list_playbook_library(
    alert_id: Optional[int] = Query(None, description="Flag + float playbooks relevant to this alert's entities."),
    customer_code: Optional[str] = Query(
        None,
        max_length=50,
        description="Say which Shuffle apps a Shuffle template needs that this customer lacks.",
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PlaybookListResponse:
    page = await list_library_page(current_user, session, alert_id=alert_id, customer_code=customer_code)
    return PlaybookListResponse(
        playbooks=page.saved,
        templates=page.templates,
        message=f"{len(page.saved)} saved, {len(page.templates)} templates"
        + (" (only the newest saved playbooks are listed; older ones are not shown)" if page.truncated else ""),
        truncated=page.truncated,
    )


@playbooks_router.get(
    "/library/{item_id}",
    response_model=PlaybookDetailResponse,
    description=(
        "One saved playbook or starter template, with its graph and ``used_by``: how many saved playbooks use it as a "
        "sub-playbook (counted, never named)."
    ),
    dependencies=[Security(_scope)],
)
async def get_playbook_library_item(
    item_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PlaybookDetailResponse:
    return PlaybookDetailResponse(playbook=await get_library_detail(item_id, current_user, session))


@playbooks_router.post(
    "/library",
    response_model=PlaybookDetailResponse,
    description=(
        "Save the current graph as a reusable playbook. Sharing it with every customer (customer_code null or blank) is "
        "admin-only (403). A sub-playbook block must name a playbook the caller can use (400, issue "
        "subplaybook_unavailable) and (RB-35) one this playbook's scope covers: shared, or this playbook's own customer's; "
        "a shared playbook may use only shared ones (400, issue subplaybook_other_customer)."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def create_playbook(
    body: PlaybookSaveRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        saved = await save_playbook(body, current_user, session)
    except GraphValidationError as exc:
        return _graph_invalid_response(exc)
    return PlaybookDetailResponse(playbook=saved, message="Playbook saved")


@playbooks_router.put(
    "/library/{item_id}",
    response_model=PlaybookDetailResponse,
    description=(
        "Update a saved playbook (its creator or an admin, else 403; one the caller can't see, or a template id, is a "
        "404). Making it shared, or changing a shared playbook at all, is admin-only (403). Moving it to a customer "
        "while saved playbooks outside that customer use it as a sub-playbook is a 409 like the delete's. A sub-playbook "
        "block must name a playbook the caller can use (400, issue subplaybook_unavailable) and (RB-35) one the updated "
        "playbook's scope covers (400, issue subplaybook_other_customer)."
    ),
    responses={409: {"model": PlaybookInUseOut}},
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def update_playbook_route(
    item_id: str,
    body: PlaybookSaveRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        updated = await update_playbook(item_id, body, current_user, session)
    except GraphValidationError as exc:
        return _graph_invalid_response(exc)
    except PlaybookInUse as exc:
        return _in_use_response(exc)
    return PlaybookDetailResponse(playbook=updated, message="Playbook updated")


@playbooks_router.delete(
    "/library/{item_id}",
    description=(
        "Delete a saved playbook (its creator or an admin, else 403; one the caller can't see, or a template id, is a "
        "404). While saved playbooks use it as a sub-playbook it is a 409 {success:false, message, code:'in_use', "
        "parents, hidden_parents}: the parents the caller can see by name, creator and can_edit, the others only counted."
    ),
    responses={409: {"model": PlaybookInUseOut}},
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def delete_playbook_route(
    item_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        await delete_playbook(item_id, current_user, session)
    except PlaybookInUse as exc:
        return _in_use_response(exc)
    return {"success": True, "message": "Playbook deleted"}


# --- #1473: export a playbook as a template file, and the template repos ---------------------------------------------

_CUSTOMER_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,50}$")


def _require_admin_role(user: User) -> None:
    """Admin by the database role too, not only the token's scope (a demoted admin's old token is refused)."""
    if getattr(user, "role_id", None) != RoleEnum.admin.value:
        raise HTTPException(status_code=403, detail="Only an admin can change the template repos")


@playbooks_router.post(
    "/export",
    response_model=TemplateExportResponse,
    description=(
        "Export a playbook as a template file (#1473): the save's checks (400 graph_invalid otherwise), then everything "
        "that belongs to this deployment or a customer removed: the canvas meta, people, Shuffle ids, saved playbooks, a "
        "host typed in place of the alert's, secret-looking values, and any customer code or agent host name written "
        "into a value, a note, a tag or a name (those of the customers the caller can see). 503 when those can't be read. "
        "Answers the file and what was changed (never a value)."
    ),
    dependencies=[Security(_scope), Depends(refuse_talon_service_account_dependency)],
)
async def export_playbook_template(
    body: TemplateExportRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        template, changes = await export_for_deployment(session, current_user, body.name, body.description, body.tags, body.graph)
    except GraphValidationError as exc:
        return _graph_invalid_response(exc)
    return TemplateExportResponse(
        template=template,
        changes=[TemplateExportChangeOut(node_id=c.node_id, input=c.input, reason=c.reason) for c in changes],
        message="Template exported",
    )


@playbooks_router.get(
    "/template-sources",
    description=(
        "The template repos and what each gave at its last read (#1473): SOCFortress's, and the customer repos of the "
        "customers the caller can see; per repo its templates count, the files skipped (path and reason) and any error. "
        "Never a token. Starts a refresh in the background when the repos are stale."
    ),
    dependencies=[Security(_scope)],
)
async def template_sources(
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    cache = template_repo_cache
    await cache.ensure_fresh_nonblocking()
    out = []
    for status in cache.statuses():
        code = status.get("customer_code")
        if code is None or await _library_can_see(current_user, code, session):
            out.append(status)
    canon = canonical_repo()
    return {
        "success": True,
        "message": "Template sources",
        "sources": out,
        "loading": cache.is_loading,
        "socfortress_repo": canon["repo"] if canon else None,
        "builtin_count": len(STARTER_TEMPLATES),
    }


@playbooks_router.post(
    "/template-sources/refresh",
    description="Read every template repo again now (#1473; admin): waits for the read, at most 60 seconds.",
    dependencies=[Security(_admin_scope), Depends(refuse_talon_service_account_dependency)],
)
async def refresh_template_sources(current_user: User = Depends(AuthHandler().get_current_user)):
    _require_admin_role(current_user)
    try:
        await asyncio.wait_for(template_repo_cache.refresh(), timeout=60)
    except asyncio.TimeoutError:
        return {"success": True, "message": "Still reading the repos: check again in a minute", "sources": template_repo_cache.statuses()}
    return {"success": True, "message": "Template repos read", "sources": template_repo_cache.statuses()}


@playbooks_router.get(
    "/template-repos",
    description="Every customer's template repo (#1473; admin): repo, branch, enabled and whether a token is set, never the token.",
    dependencies=[Security(_admin_scope)],
)
async def list_template_repos(current_user: User = Depends(AuthHandler().get_current_user)):
    _require_admin_role(current_user)
    return {"success": True, "message": "Template repos", "repos": [redact_pointer(p) for p in await list_pointers()]}


@playbooks_router.post(
    "/template-repos/test",
    description=(
        "Try a template repo before saving it (#1473; admin): can it be read, how many templates it holds and which files "
        "would be skipped. Without a token, the stored token of customer_code's repo is used, if any."
    ),
    dependencies=[Security(_admin_scope), Depends(refuse_talon_service_account_dependency)],
)
async def test_template_repo(body: TemplateRepoTestRequest, current_user: User = Depends(AuthHandler().get_current_user)):
    _require_admin_role(current_user)
    token = (body.token or "").strip() or None
    if token is None and body.customer_code:
        stored = await get_pointer(body.customer_code)
        token = stored.get("token") if stored else None
    try:
        got = await fetch_repo_templates(body.repo.strip(), (body.branch or "main").strip(), token)
    except FetchProblem as exc:
        return {"success": False, "message": str(exc), "template_count": 0, "skipped": []}
    return {
        "success": True,
        "message": f"Read {len(got['templates'])} template(s)",
        "template_count": len(got["templates"]),
        "templates": [{"slug": t["slug"], "name": t["name"], "path": t["path"]} for t in got["templates"]],
        "skipped": got["skipped"],
        "truncated": got["truncated"],
    }


@playbooks_router.put(
    "/template-repos/{customer_code}",
    description=(
        "Set a customer's template repo (#1473; admin). Its templates are offered only to people who can see the "
        "customer. The token is write-only: left out or empty, the stored one is kept. The repos are read again at once."
    ),
    dependencies=[Security(_admin_scope), Depends(refuse_talon_service_account_dependency)],
)
async def set_template_repo(
    customer_code: str,
    body: TemplateRepoRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    _require_admin_role(current_user)
    if not _CUSTOMER_CODE_RE.match(customer_code) or not await _customer_exists(session, customer_code):
        raise HTTPException(status_code=404, detail="Customer not found")
    repo, branch = body.repo.strip(), (body.branch or "main").strip()
    if not REPO_RE.match(repo) or not BRANCH_RE.match(branch):
        raise HTTPException(status_code=400, detail="Give the repo as owner/name, and a branch name")
    token = (body.token or "").strip() or None
    if token is None:
        stored = await get_pointer(customer_code)
        token = stored.get("token") if stored else None
    record = await save_pointer(customer_code, {"repo": repo, "branch": branch, "token": token, "enabled": body.enabled})
    template_repo_cache.schedule_background_refresh()
    return {"success": True, "message": "Template repo saved", "repo": redact_pointer(record)}


@playbooks_router.delete(
    "/template-repos/{customer_code}",
    description="Remove a customer's template repo (#1473; admin). Its templates leave the Library; the GitHub repo is untouched.",
    dependencies=[Security(_admin_scope), Depends(refuse_talon_service_account_dependency)],
)
async def delete_template_repo(customer_code: str, current_user: User = Depends(AuthHandler().get_current_user)):
    _require_admin_role(current_user)
    if not _CUSTOMER_CODE_RE.match(customer_code):
        raise HTTPException(status_code=404, detail="Customer not found")
    await delete_pointer(customer_code)
    template_repo_cache.schedule_background_refresh()
    return {"success": True, "message": "Template repo removed"}


async def _customer_exists(session: AsyncSession, customer_code: str) -> bool:
    from sqlalchemy import text as _text

    row = (await session.execute(_text("SELECT 1 FROM customers WHERE customer_code = :c"), {"c": customer_code})).first()
    return row is not None


async def _library_can_see(user: User, customer_code: str, session: AsyncSession) -> bool:
    from app.playbooks.services.library import _can_see

    return await _can_see(user, customer_code, session)


@playbooks_router.get(
    "/alert-context/{alert_id}",
    response_model=AlertContextResponse,
    description="The entities (host/IP/domain/hash/URL, with provenance) and hosts of an alert, to pre-fill the builder.",
    dependencies=[Security(_scope)],
)
async def alert_context(
    alert_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AlertContextResponse:
    context = await build_alert_context(alert_id, current_user, session)
    return AlertContextResponse(success=True, message=f"Context for alert {alert_id}", context=context)


@playbooks_router.get(
    "/pickers",
    response_model=PickersResponse,
    description=(
        "Pick lists for the builder's typed inputs, for one customer: its event sources (name, enabled), the SOC users "
        "who can see it (username, role) and the tags on its alerts you can see. Names only. A malformed code is a 400 "
        "'Invalid customer code'. Assign alert refuses an assignee outside this list; Tag alert writes a tag as listed."
    ),
    dependencies=[Security(_scope)],
)
async def playbook_pickers(
    response: Response,
    customer_code: str = Query(..., description="The run's customer, exactly as CoPilot has it (any malformed code is a 400)."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PickersResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await load_pickers(customer_code, current_user, session)
    finally:
        await session.close()  # every list is plain values by now


@playbooks_router.get(
    "/velociraptor/artifacts",
    response_model=ArtifactCatalogResponse,
    description=(
        "Read-only Velociraptor artifacts an analyst may collect, classified and friendly-named, for the collect node. "
        "`source` says where the list came from (live | allowlist | simulated); `degraded` and a fixed `degraded_reason` "
        "say when the analyst allowlist is shown because the server could not be used."
    ),
    dependencies=[Security(_scope)],
)
async def velociraptor_artifacts(
    os: Optional[str] = Query(None, max_length=32, description="Filter by OS: Windows | Linux | MacOS | Generic."),
    search: Optional[str] = Query(None, max_length=200, description="Filter by name, friendly name or description."),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> ArtifactCatalogResponse:
    # Role-aware: admins/responders see every read-only artifact, an analyst only the allowlist.
    return await list_collect_artifacts(scopes=user_scopes(current_user), os_filter=os, search=search)


@playbooks_router.get(
    "/copilot-actions",
    response_model=CopilotActionCatalogResponse,
    description=(
        "The SOCFortress CoPilot Actions an analyst may run on a host, for the copilot_action node. `status` is ok, "
        "not_configured (no COPILOT_API_KEY) or unavailable, with a fixed `status_reason`. The inventory is cached; "
        "`refresh=true` re-reads it now (admin only)."
    ),
    dependencies=[Security(_scope)],
)
async def copilot_actions(
    technology: Optional[str] = Query(
        None,
        max_length=32,
        description="Filter by technology: Windows | Linux | macOS | Wazuh | Velociraptor | Network | Cloud.",
    ),
    search: Optional[str] = Query(
        None,
        max_length=200,
        description="Free-text filter (every word) by name, description, category, tag or parameter.",
    ),
    refresh: bool = Query(False, description="Re-read the inventory now instead of the cached copy (admin only)."),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> CopilotActionCatalogResponse:
    # By the database role, not the token's scopes: a demoted admin's old token can't force re-reads.
    if refresh and getattr(current_user, "role_id", None) != RoleEnum.admin:
        raise HTTPException(status_code=403, detail="Only an admin can refresh the CoPilot Actions catalogue")
    return await load_copilot_action_catalog(search=search, technology=technology, refresh=refresh)


# --- SH1: the run's customer's Shuffle (catalogue, workflows, availability) -----------------------------------------


def _shuffle_refresh_allowed(user: User, refresh: bool) -> None:
    # By the database role, not the token's scopes: a demoted admin's old token can't force re-reads.
    if refresh and getattr(user, "role_id", None) != RoleEnum.admin:
        raise HTTPException(status_code=403, detail="Only an admin can refresh the Shuffle catalogue")


async def _shuffle_target(customer_code: str, current_user: User, session: AsyncSession, purpose: str = "read", refresh: bool = False):
    """The customer (shape, access, row checked: 400/403/404) and its Shuffle target; the request's session is closed
    before Shuffle is asked. A customer without Shuffle raises ``ShuffleError``.

    SB-14: then whether the org has sub-organizations (``check_org_family`` with ``purpose``; ``refresh``, an admin's,
    expires the verdict so Shuffle is asked again): one with them raises ``shared_family`` (a 409
    ``shuffle_org_shared``) or is ``shared`` under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``; one Shuffle can't tell about
    raises ``family_unknown`` (a 502)."""
    code = await require_visible_customer(customer_code, current_user, session)
    try:
        target = await resolve_target(session, code)
    finally:
        if session is not None:
            await session.close()
    if refresh:
        forget_org_family(target)
    return await check_org_family(target, purpose)


def _shuffle_http_error(exc: ShuffleError) -> HTTPException:
    """409 when the customer has no Shuffle, 502 when Shuffle failed (an upstream 401/403 is never relayed)."""
    failure = unavailable(exc)
    return HTTPException(status_code=failure.http_status, detail=failure.reason)


def _shuffle_refusal(exc: ShuffleError) -> JSONResponse:
    """SB-1: a shared org as a 409 ``{success: false, message, code: "shuffle_org_shared"}`` (the fixed text, nothing
    listed); any other ``ShuffleError`` is raised as ``_shuffle_http_error``."""
    if exc.kind in SHARED_KINDS:
        return _library_conflict(str(exc), SHARED_ORG_CODE)
    raise _shuffle_http_error(exc)


@playbooks_router.get(
    "/shuffle/status",
    response_model=ShuffleStatusResponse,
    description=(
        "Whether Shuffle blocks can be used for this customer: Shuffle configured, one Shuffle organization mapped to the "
        "customer, and its apps readable. `reason` is a fixed text. SB-1: `shared` when the organization is shared with "
        "another customer (another customer's mapping, or the Shuffle connector's own organization): then it is not "
        "available, unless PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG lets CoPilot use its apps (`shared_reason` says how)."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_status(
    response: Response,
    customer_code: str = Query(..., description="The run's customer, exactly as CoPilot has it."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleStatusResponse:
    response.headers["Cache-Control"] = "no-store"
    target = None
    try:
        target = await _shuffle_target(customer_code, current_user, session)
        # The usage probe runs beside the catalogue read (it never fails the status, never waits past its budget).
        probe = asyncio.ensure_future(_usage_probe(target))
        try:
            catalogue = await load_catalogue(target)
        except BaseException:
            probe.cancel()
            raise
        probed = await probe
    except ShuffleError as exc:
        if exc.kind in SHARED_KINDS:
            # SB-1: nothing of a shared org is read (no catalogue, no usage probe). SB-14: an org with sub-organizations
            # carries its own text (the remedy is a sub-organization, not another mapping).
            return ShuffleStatusResponse(
                success=True,
                message="Shuffle is not available for this customer",
                available=False,
                reason=str(exc),
                shared=True,
                shared_reason=str(exc) if exc.kind == "shared_family" else SHARED_ORG,
            )
        blocked = target is not None and runs_blocked_noted(target)
        shared = target is not None and target.shared
        return ShuffleStatusResponse(
            success=True,
            message="Shuffle is not available for this customer",
            available=False,
            reason=str(exc),
            runs_blocked=blocked,
            runs_blocked_reason=SHUFFLE_RUNS_BLOCKED if blocked else None,
            shared=shared,
            shared_reason=_shared_allowed_reason(target) if shared else None,
        )
    blocked = runs_blocked_noted(target) or probed
    return ShuffleStatusResponse(
        success=True,
        message="Shuffle is available",
        available=True,
        apps_count=len(catalogue.apps),
        runs_blocked=blocked,
        runs_blocked_reason=SHUFFLE_RUNS_BLOCKED if blocked else None,
        shared=target.shared,
        shared_reason=_shared_allowed_reason(target) if target.shared else None,
    )


def _shared_allowed_reason(target) -> str:
    """What ``/shuffle/status`` says of a shared org CoPilot uses under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``: SB-1's
    text, SB-14's for an org with sub-organizations, or SB-14's "couldn't confirm" while Shuffle can't say."""
    reason = getattr(target, "shared_reason", "")
    if reason == "suborgs":
        return SHARED_ORG_SUBORGS_ALLOWED
    if reason == "unconfirmed":
        return SHARED_ORG_UNCONFIRMED_ALLOWED
    return SHARED_ORG_ALLOWED


def _shared_note(target) -> str:
    """The library search's note for a shared org CoPilot uses under the opt-in (its apps say nothing about this
    customer): SB-1's text, SB-14's for an org with sub-organizations, or "couldn't confirm"."""
    reason = getattr(target, "shared_reason", "")
    if reason == "suborgs":
        return SHARED_ORG_SUBORGS
    if reason == "unconfirmed":
        return ORG_FAMILY_UNKNOWN
    return SHARED_ORG


#: SH3: the most the status waits for Shuffle's usage figures (seconds); past it, or on any failure, it says not blocked.
USAGE_PROBE_SECONDS = 5.0


async def _usage_probe(target) -> bool:
    """Whether ``GET /getinfo`` says the org's app runs are used up (cached; never raises, never slower than
    ``USAGE_PROBE_SECONDS``)."""
    try:
        return bool(await asyncio.wait_for(usage_blocked(target), USAGE_PROBE_SECONDS))
    except Exception:
        return False


@playbooks_router.get(
    "/shuffle/environments",
    response_model=ShuffleEnvironmentsResponse,
    description=(
        "The runners (environments) of this customer's Shuffle organization, archived ones left out: name, type (cloud or "
        "onprem), online (an on-premises runner that checked in within 5 minutes; null for cloud or no checkin) and default "
        "(Shuffle's org default). A Shuffle action block with no runner set uses the runner the org's workflows use most for "
        "its app, else the default. `refresh=true` re-reads them now (admin only). Every name is Shuffle's (untrusted text). "
        "SB-1: 409 `shuffle_org_shared` when the organization is shared with another customer; under "
        "PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG only its cloud runners are listed (`shared`)."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_environments(
    response: Response,
    customer_code: str = Query(..., description="The run's customer, exactly as CoPilot has it."),
    refresh: bool = Query(False, description="Re-read the runners now instead of the cached copy (admin only)."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleEnvironmentsResponse:
    response.headers["Cache-Control"] = "no-store"
    _shuffle_refresh_allowed(current_user, refresh)
    try:
        target = await _shuffle_target(customer_code, current_user, session)
        environments = await load_environments(target, refresh=refresh)
    except ShuffleError as exc:
        return _shuffle_refusal(exc)
    if target.shared:
        # SB-1: a shared org's on-premises runners may sit in another customer's network: never offered.
        environments = [e for e in environments if e.get("type") == "cloud"]
    out = [ShuffleEnvironment(name=e["name"], type=e["type"], online=e["online"], default=e["default"]) for e in environments]
    return ShuffleEnvironmentsResponse(success=True, message=f"{len(out)} Shuffle runner(s)", environments=out, shared=target.shared)


def _shuffle_action_out(info) -> ShuffleAction:
    """One catalogue action as the browser gets it. RB-17: ``destination_inputs`` is computed with the engine's own
    ``domain.shuffle.is_destination_input`` (``destination_input_names``), on the already-loaded catalogue: no Shuffle
    call. ``_action_bytes`` (SB-25) counts it."""
    return ShuffleAction(
        name=info.name,
        title=info.title,
        description=info.description,
        input_schema=info.input_schema,
        risk=info.risk,
        hints=ShuffleHints(**info.hints),
        block_type=block_type_for("action", info.risk),
        destination_inputs=destination_input_names(info.name, info.params),
    )


@playbooks_router.get(
    "/shuffle/catalogue",
    response_model=ShuffleCatalogueResponse,
    description=(
        "The apps of this customer's Shuffle organization and their actions, each with its risk from Shuffle's own safety "
        "hints (read-only: read, destructive: change, other: write, none: change), and the app's saved credentials (id "
        "and label only). Actions that run code or need a secret input are not offered. Also (SH7b) each tool category "
        "with the app this customer's Shuffle chose for it and the action each of its labels resolves to (`categories`; "
        "`categories_unavailable` when those choices couldn't be read). Cached per organization; "
        "`refresh=true` re-reads it now (admin only). Every string is Shuffle's (untrusted text). SB-1: 409 "
        "`shuffle_org_shared`, with nothing listed, when the organization is shared with another customer (unless "
        "PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG: then `shared`). SB-22: a shared organization's per-category choices are never "
        "read or listed (`categories` empty, `categories_unavailable` true). SB-25: up to 2000 apps are listed "
        "(`truncated` and `apps_left_out` say when more were left out); the actions of at most 500 of them are read "
        "(the starter templates' and per-category apps first, then the newest version of each name), within a budget of "
        "actions and bytes and one deadline, and an app past that is listed with `actions_unread` (counted in "
        "`actions_unread_apps`), its actions empty."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_catalogue(
    response: Response,
    customer_code: str = Query(..., description="The run's customer, exactly as CoPilot has it."),
    refresh: bool = Query(False, description="Re-read the catalogue now instead of the cached copy (admin only)."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleCatalogueResponse:
    response.headers["Cache-Control"] = "no-store"
    _shuffle_refresh_allowed(current_user, refresh)
    try:
        target = await _shuffle_target(customer_code, current_user, session, refresh=refresh)
        catalogue = await load_catalogue(target, refresh=refresh)
    except ShuffleError as exc:
        return _shuffle_refusal(exc)
    apps = [
        ShuffleApp(
            app_id=a.app_id,
            name=a.name,
            version=a.version,
            categories=list(a.categories),
            credential_required=a.credential_required,
            credentials=[ShuffleCredential(id=c["id"], label=c["label"]) for c in a.credentials],
            actions=[_shuffle_action_out(i) for i in a.actions.values()],
            actions_error=a.actions_error,
            actions_unread=a.actions_unread,
            excluded_actions=a.excluded_actions,
            credential_setup_url=shuffle_lib.credential_setup_url(target, a),
        )
        for a in catalogue.apps.values()
    ]
    # SH7b: the "any tool" choices never fail the catalogue: unreadable, they are only marked unavailable.
    categories: List[ShuffleCategory] = []
    categories_unavailable = False
    categories_reason: Optional[str] = None
    if target.shared:
        # SB-22: a shared org's chosen tool per category may be another customer's app: never read, never listed. The
        # reason says it is CoPilot's rule, not a read that failed (only an unconfirmed org is worth retrying).
        categories_unavailable = True
        categories_reason = ORG_FAMILY_UNKNOWN if shared_kind(target) == "family_unknown" else S.SHARED_ORG_CATEGORY
    else:
        try:
            framework = await load_framework(target, refresh=refresh)
        except ShuffleError:
            categories_unavailable = True
        else:
            categories = [
                ShuffleCategory(**{**c, "labels": [ShuffleCategoryLabel(**label) for label in c["labels"]]})
                for c in category_listing(catalogue, framework)
            ]
    message = f"{len(apps)} Shuffle app(s)"
    if catalogue.truncated:
        message += f"; {catalogue.apps_left_out} more not listed"
    if catalogue.actions_unread_apps:
        message += f"; actions not read for {catalogue.actions_unread_apps}"
    return ShuffleCatalogueResponse(
        success=True,
        message=message,
        apps=apps,
        categories=categories,
        categories_unavailable=categories_unavailable,
        categories_reason=categories_reason,
        shared=target.shared,
        truncated=catalogue.truncated,
        apps_left_out=catalogue.apps_left_out,
        actions_unread_apps=catalogue.actions_unread_apps,
    )


@playbooks_router.get(
    "/shuffle/workflows",
    response_model=ShuffleWorkflowsResponse,
    description=(
        "This customer's Shuffle workflows (CoPilot's own helper workflows left out), each with its risk: the riskiest of "
        "its actions' (an unknown action, code, a subflow or an empty workflow: change; so is Shuffle template code in a "
        "step, condition, trigger or variable, or a workflow too large to read, said in `risk_reasons`). `dest_keys` names "
        "the argument keys a step sends to a destination, `whole_argument_to_destination` whether the whole argument or "
        "another step's output reaches one (key names only, never a value). `refresh=true` re-reads them now (admin only). "
        "Every string is Shuffle's (untrusted text), but `risk_reasons`, which are CoPilot's fixed texts. SB-1: 409 "
        "`shuffle_org_shared`, with nothing listed, when the organization is shared with another customer; under "
        "PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG an empty list (`shared`): a shared organization's workflows are never listed."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_workflows(
    response: Response,
    customer_code: str = Query(..., description="The run's customer, exactly as CoPilot has it."),
    refresh: bool = Query(False, description="Re-read the workflows now instead of the cached copy (admin only)."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleWorkflowsResponse:
    response.headers["Cache-Control"] = "no-store"
    _shuffle_refresh_allowed(current_user, refresh)
    try:
        target = await _shuffle_target(customer_code, current_user, session)
    except ShuffleError as exc:
        return _shuffle_refusal(exc)
    if target.shared:
        # SB-1: another customer's workflows may sit in a shared org: none is ever listed (nothing is read).
        return ShuffleWorkflowsResponse(success=True, message=SHARED_ORG_WORKFLOWS, workflows=[], shared=True)
    try:
        listed = await load_workflows(target, refresh=refresh)
    except ShuffleError as exc:
        return _shuffle_refusal(exc)
    workflows = [
        ShuffleWorkflow(
            id=w.id,
            name=w.name,
            description=w.description,
            steps=w.steps,
            apps=list(w.apps),
            triggers=list(w.triggers),
            risk=w.risk,
            risk_unchecked=w.unchecked,
            block_type=block_type_for("workflow", w.risk),
            steps_detail=[ShuffleWorkflowStep(**step) for step in w.steps_detail],
            step_keys=[ShuffleWorkflowStepKey(**k) for k in w.step_keys],
            risk_reasons=list(w.risk_reasons),
            dest_keys=sorted(w.dataflow.dest_keys)[:50],
            whole_argument_to_destination=w.dataflow.any_to_dest,
        )
        for w in listed.workflows.values()
    ]
    return ShuffleWorkflowsResponse(success=True, message=f"{len(workflows)} Shuffle workflow(s)", workflows=workflows)


@playbooks_router.post(
    "/shuffle/credentials/recheck",
    response_model=ShuffleCredentialRecheckResponse,
    description=(
        "SB-8: re-read this customer's Shuffle credentials now, without waiting for the catalogue's cache: only Shuffle's "
        "credential list (GET /apps/authentication) is read, never its apps or actions, and the cached catalogue's "
        "credentials are replaced (inactive ones left out), so a credential an admin just added in Shuffle shows at once "
        "in the catalogue, the launch and /validate checks and the library. Admins and analysts may call it (unlike "
        "`refresh=true`), at most once per 30 seconds per Shuffle organization: a second call inside that window gets the "
        "first answer (`cached`) and Shuffle is not asked; a failed read is remembered for the window the same way. With "
        "`catalogue_updated` true the answer lists every app of the cached catalogue that needs a credential or has one "
        "(an app not listed has none), its credentials (id, label, and `valid` as Shuffle reports it: true, false or "
        "null when not checked) and, while one is needed and none is saved, Shuffle's page to add one; with it false no "
        "catalogue was cached, so only the apps that have credentials are listed (read the catalogue again for the "
        "rest). Never a key or an organization id. SB-1: 409 `shuffle_org_shared` when the organization is shared with "
        "another customer (nothing read). 503 `shuffle_rate_limited` (with Retry-After, and `retry_after_seconds` in the "
        "body) when Shuffle is rate-limiting the organization: nothing was changed."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_credentials_recheck(
    response: Response,
    customer_code: str = Query(..., description="The run's customer, exactly as CoPilot has it."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleCredentialRecheckResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        target = await _shuffle_target(customer_code, current_user, session)
        entry, cached, left = await recheck_credentials(target)
    except ShuffleError as exc:
        if exc.kind == "credentials_rate_limited":
            wait = max(1, math.ceil(recheck_seconds_left(target) or CREDENTIAL_RECHECK_SECONDS))
            return JSONResponse(
                status_code=503,
                content={
                    "success": False,
                    "message": CREDENTIALS_RATE_LIMITED,
                    "code": "shuffle_rate_limited",
                    # In the body too: Retry-After is not CORS-safelisted, so a browser on another origin can't read it.
                    "retry_after_seconds": wait,
                },
                headers={"Retry-After": str(wait), "Cache-Control": "no-store"},
            )
        return _shuffle_refusal(exc)
    apps = [
        ShuffleCredentialApp(**{**app, "credentials": [ShuffleCredentialCheck(**c) for c in app["credentials"]]})
        for app in recheck_listing(target, entry)
    ]
    return ShuffleCredentialRecheckResponse(
        success=True,
        message=CREDENTIALS_RECHECK_CACHED if cached else CREDENTIALS_RECHECKED,
        apps=apps,
        checked_at=entry.checked_at,
        cached=cached,
        next_recheck_in_seconds=max(0, math.ceil(left)),
        catalogue_updated=entry.catalogue_updated,
        shared=target.shared,
    )


# --- SB-17: a read-only browse of the customer's Shuffle datastore ---------------------------------------------------


def _browse_refusal(status: int, message: str, code: str, retry_after: Optional[int] = None) -> JSONResponse:
    """A browse refused by CoPilot itself: ``{success: false, message, code}`` (plus ``retry_after_seconds`` and a
    Retry-After header for a 503: Retry-After is not CORS-safelisted), never cached."""
    content = {"success": False, "message": message, "code": code}
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        content["retry_after_seconds"] = retry_after
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(status_code=status, content=content, headers=headers)


#: The ``code`` of a browse refused because of the customer itself (400/403/404 from ``require_visible_customer``).
BROWSE_CUSTOMER_CODE = "customer_refused"
#: The ``code`` of a browse whose customer has no usable Shuffle (not configured, not mapped, mapped twice).
BROWSE_NO_SHUFFLE_CODE = "no_shuffle"
#: The ``code`` of a browse refused because Shuffle couldn't say whether the org has sub-organizations (SB-14; retryable).
BROWSE_ORG_UNCONFIRMED_CODE = "shuffle_org_unconfirmed"
#: The ``code`` of any other Shuffle failure (unreachable, timed out, a bad or refused answer; retryable).
BROWSE_SHUFFLE_FAILED_CODE = "shuffle_failed"


def _browse_shuffle_refusal(exc: ShuffleError) -> JSONResponse:
    """A browse refused for the customer's Shuffle, never cached and always with a ``code``: SB-1 / SB-14's shared org (409
    ``shuffle_org_shared``, the fixed text), no Shuffle (409 ``no_shuffle``), Shuffle couldn't say whether the org has
    sub-organizations (502 ``shuffle_org_unconfirmed``), else Shuffle failed (502 ``shuffle_failed``; an upstream
    401/403 is never relayed)."""
    if exc.kind in SHARED_KINDS:
        return _browse_refusal(409, str(exc), SHARED_ORG_CODE)
    failure = unavailable(exc)
    if exc.kind in SETUP_KINDS:
        code = BROWSE_NO_SHUFFLE_CODE
    elif exc.kind == "family_unknown":
        code = BROWSE_ORG_UNCONFIRMED_CODE
    else:
        code = BROWSE_SHUFFLE_FAILED_CODE
    return _browse_refusal(failure.http_status, failure.reason, code)


def _browse_customer_refusal(exc: HTTPException) -> JSONResponse:
    """The customer check's own refusal (400/403/404, its fixed text) as a browse answers: never cached, with a ``code``."""
    message = exc.detail if isinstance(exc.detail, str) else "This customer can't be used here"
    return _browse_refusal(exc.status_code, message, BROWSE_CUSTOMER_CODE)


async def _browse_target(customer_code: str, current_user: User, session: AsyncSession):
    """``_shuffle_target`` for the browse routes: ``(target, None)`` or ``(None, refusal)``, every refusal ``no-store``."""
    try:
        return await _shuffle_target(customer_code, current_user, session), None
    except HTTPException as exc:
        return None, _browse_customer_refusal(exc)
    except ShuffleError as exc:
        return None, _browse_shuffle_refusal(exc)


@playbooks_router.get(
    "/shuffle/datastore/categories",
    response_model=ShuffleDatastoreCategoriesResponse,
    description=(
        "SB-17: the datastore categories of this customer's Shuffle organization, read only (one GET list_cache of the "
        "organization's newest 100 keys; never a get, set or delete, never a value). Each category is named as Shuffle "
        "stores it (`default`: keys with no category), with `keys_seen` (how many of those newest keys it holds; null, "
        "never 0, when none was seen: Shuffle gives no counts, and on Cloud Datastore only uncategorised keys are seen), "
        "`writable` (a datastore write or delete block may use it) and `values_hidden` (SB-10: named like a secret). "
        "Shuffle's protected category and its own internal ones are never listed or counted; a name holding something "
        "secret-looking is counted in `hidden_categories`, and a category only a parent organization's distributed "
        "keys carry is not listed. When the page is too large, only the names are read (`counts_available` false). "
        "Every refusal is `{success: false, message, code}`, never cached. Order of refusals: the customer "
        "(400/403/404 `customer_refused`), no Shuffle for it (409 `no_shuffle`), SB-1: a shared organization (409 "
        "`shuffle_org_shared`, before any Shuffle call), SB-14: one with sub-organizations (409 `shuffle_org_shared`) "
        "or one Shuffle can't tell about (502 `shuffle_org_unconfirmed`). 503 `shuffle_rate_limited` (Retry-After, "
        "and `retry_after_seconds` in the body) when Shuffle is rate-limiting the organization: nothing was read. Any "
        "other Shuffle failure is 502 `shuffle_failed`. Never a key, an organization id, an authorization or a value."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_datastore_categories(
    response: Response,
    customer_code: str = Query(..., description="The customer whose Shuffle organization's datastore is listed."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleDatastoreCategoriesResponse:
    response.headers["Cache-Control"] = "no-store"
    target, refusal = await _browse_target(customer_code, current_user, session)
    if refusal is not None:
        return refusal
    try:
        listing = await browse_categories(target)
    except BrowseRefusal as exc:
        return _browse_refusal(exc.status, exc.message, exc.code, exc.retry_after)
    except ShuffleError as exc:
        return _browse_shuffle_refusal(exc)
    categories = [ShuffleDatastoreCategoryOut(**c) for c in listing["categories"]]
    return ShuffleDatastoreCategoriesResponse(
        success=True,
        message=f"{len(categories)} Shuffle datastore category(ies)",
        categories=categories,
        scanned=listing["scanned"],
        scan_full=listing["scan_full"],
        counts_available=listing["counts_available"],
        counts_note=listing["counts_note"],
        truncated=listing["truncated"],
        hidden_categories=listing["hidden_categories"],
        listed_by_shuffle=listing["listed_by_shuffle"],
        default_category=listing["default_category"],
        checked_at=listing["checked_at"],
        shared=listing["shared"],
    )


@playbooks_router.get(
    "/shuffle/datastore/keys",
    response_model=ShuffleDatastoreKeysResponse,
    description=(
        "SB-17: one page (1 to 50 keys, newest first) of a datastore category of this customer's Shuffle organization, "
        "read only (GET list_cache; never a get, set or delete). Each key with when it was edited, its value's size and "
        "kind, and a preview of at most 500 characters (line breaks kept, scrubbed as a datastore read is); a value "
        "under a key or category named like a secret is hidden (SB-10: `value_redacted`, no preview). The whole value is "
        "what a datastore read block is for. `readable` false (with `read_problem`) for a key a read block can't name, "
        "`deletable` false (with `delete_problem`) for one a delete block can't, `key_truncated` for a name longer "
        "than CoPilot shows. `next_cursor` is CoPilot's own opaque token for the next page, valid about 15 minutes for "
        "this customer and category; without a cursor from Shuffle CoPilot pages at most the newest 250 keys, and stops "
        "after 3 pages in a row with no key of the category (`depth_limited`, `depth_note`). No next page from a short "
        "answer is `end_uncertain` (Shuffle's 30-minute list cache can make it short); a page over the size cap is read "
        "with fewer keys (`page_shortened`); `default` says what it lists (`category_note`). Every refusal is "
        "`{success: false, message, code}`, never cached. Order of refusals: the category, checked as a listing checks "
        "it (400 `shuffle_datastore_category_restricted` for Shuffle's protected or internal categories, or one holding "
        "a word of theirs, 400 `shuffle_datastore_category_invalid` otherwise; blank reads `copilot`), a malformed token "
        "(400 `shuffle_datastore_cursor_invalid`), the customer (400/403/404 `customer_refused`), no Shuffle for it "
        "(409 `no_shuffle`), SB-1 / SB-14 as for the categories (409 `shuffle_org_shared` before any Shuffle call, 502 "
        "`shuffle_org_unconfirmed` when Shuffle can't tell), a token for another customer, organization or category, or "
        "expired (400 `shuffle_datastore_cursor_invalid`, nothing read). 503 `shuffle_rate_limited` (Retry-After, "
        "`retry_after_seconds`) when Shuffle is rate-limiting the organization; 502 `shuffle_datastore_too_large` when "
        "even one key is too large to read; 502 `shuffle_failed` for any other Shuffle failure. Never a key of "
        "CoPilot's, an organization id, an authorization or a whole value."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_datastore_keys(
    response: Response,
    customer_code: str = Query(..., description="The customer whose Shuffle organization's datastore is listed."),
    category: str = Query("", max_length=256, description="The category, as a datastore read takes it (blank: copilot)."),
    cursor: Optional[str] = Query(None, max_length=2048, description="The previous page's next_cursor."),
    limit: int = Query(S.DEFAULT_BROWSE_LIMIT, ge=1, le=S.MAX_BROWSE_LIMIT, description="Keys per page (1 to 50)."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleDatastoreKeysResponse:
    response.headers["Cache-Control"] = "no-store"
    cursor = cursor or None
    cat, problem = S.datastore_list_category(category)
    if problem is not None or cat is None:
        text = problem or S.DATASTORE_CATEGORY_INVALID
        restricted = text in (S.DATASTORE_CATEGORY_RESTRICTED, S.DATASTORE_CATEGORY_WORD_RESTRICTED)
        code = S.DATASTORE_CATEGORY_RESTRICTED_CODE if restricted else S.DATASTORE_CATEGORY_INVALID_CODE
        return _browse_refusal(400, text, code)
    if cursor is not None and not S.BROWSE_TOKEN.fullmatch(cursor):
        return _browse_refusal(400, S.DATASTORE_BROWSE_CURSOR_INVALID, S.DATASTORE_BROWSE_CURSOR_CODE)
    target, refusal = await _browse_target(customer_code, current_user, session)
    if refusal is not None:
        return refusal
    try:
        page = await browse_keys(target, customer_code, cat, cursor, limit)
    except BrowseRefusal as exc:
        return _browse_refusal(exc.status, exc.message, exc.code, exc.retry_after)
    except ShuffleError as exc:
        return _browse_shuffle_refusal(exc)
    keys = [ShuffleDatastoreKeyOut(**k) for k in page["keys"]]
    return ShuffleDatastoreKeysResponse(
        success=True,
        message=f"{len(keys)} key(s) in {page['category']}",
        category=page["category"],
        keys=keys,
        count=len(keys),
        skipped=page["skipped"],
        next_cursor=page["next_cursor"],
        more=page["more"],
        depth_limited=page["depth_limited"],
        depth_note=page["depth_note"],
        order_note=page["order_note"],
        category_note=page["category_note"],
        end_uncertain=page["end_uncertain"],
        end_note=page["end_note"],
        page_shortened=page["page_shortened"],
        page_note=page["page_note"],
        shared=page["shared"],
    )


# --- SB-28: the customer org's Shuffle notifications, read only ------------------------------------------------------


@playbooks_router.get(
    "/shuffle/notifications",
    response_model=ShuffleNotificationsResponse,
    description=(
        "SB-28: the newest notifications of this customer's Shuffle organization (failed workflow runs, app errors and "
        "the like), read only: one GET of Shuffle's notifications, never marked read or cleared, never a write. Newest "
        "first (1 to 50, default 20); `listed` how many of the organization's Shuffle listed, `more` when there are more "
        "than shown, `unread_count` its unread ones, `dropped` items that were not this organization's (Shuffle can "
        "answer for another one) or a user's personal ones (`dropped_personal` of them), never shown. Each notification copied field by field: "
        "title, description (at most 1,000 characters), severity, times, read, amount, the workflow, execution, app, "
        "action and step when given (Shuffle's own failure notifications name the workflow, run and step only in their "
        "link, so they are read from it), the failure reason and a link on Shuffle's UI keeping only the run's "
        "`execution_id`, `view=executions` and `node`; `truncated` when a text was cut. Every string is scrubbed of the Shuffle key, the organization id, authorizations, user ids, "
        "e-mail addresses, link queries and `credential=value` pairs. When the whole list is too large only unread ones are read (`unread_only`). "
        "Every refusal is `{success: false, message, code}`, never cached. Order of refusals: the customer "
        "(400/403/404 `customer_refused`), no Shuffle for it (409 `no_shuffle`), SB-1: a shared organization (409 "
        "`shuffle_org_shared`, before any Shuffle call, also under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG), SB-14: one with "
        "sub-organizations (409 `shuffle_org_shared`) or one Shuffle can't tell about (502 `shuffle_org_unconfirmed`). "
        "503 `shuffle_rate_limited` (Retry-After, and `retry_after_seconds` in the body) when Shuffle is rate-limiting "
        "the organization: nothing was read; 502 `shuffle_notifications_too_large` when even the unread ones are too "
        "large; 502 `shuffle_notifications_unsupported` for a Shuffle without a notifications API; 502 `shuffle_failed` "
        "for any other Shuffle failure (an upstream 401/403 is never relayed)."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_notifications(
    response: Response,
    customer_code: str = Query(..., description="The customer whose Shuffle organization's notifications are listed."),
    limit: int = Query(
        S.DEFAULT_NOTIFICATIONS_LIMIT,
        ge=1,
        le=S.MAX_NOTIFICATIONS_LIMIT,
        description="Notifications to show, newest first (1 to 50).",
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleNotificationsResponse:
    response.headers["Cache-Control"] = "no-store"
    target, refusal = await _browse_target(customer_code, current_user, session)
    if refusal is not None:
        return refusal
    try:
        listing = await read_notifications(target, limit)
    except BrowseRefusal as exc:
        return _browse_refusal(exc.status, exc.message, exc.code, exc.retry_after)
    except ShuffleError as exc:
        return _browse_shuffle_refusal(exc)
    notifications = [ShuffleNotificationOut(**n) for n in listing["notifications"]]
    return ShuffleNotificationsResponse(
        success=True,
        message=f"{len(notifications)} Shuffle notification(s)",
        notifications=notifications,
        count=len(notifications),
        limit=listing["limit"],
        listed=listing["listed"],
        more=listing["more"],
        dropped=listing["dropped"],
        dropped_personal=listing["dropped_personal"],
        unread_count=listing["unread_count"],
        unread_only=listing["unread_only"],
        note=listing["note"],
        checked_at=listing["checked_at"],
    )


# --- SB-26: the customer org's Shuffle files, read only --------------------------------------------------------------


@playbooks_router.get(
    "/shuffle/files",
    response_model=ShuffleFilesResponse,
    description=(
        "SB-26: the files of this customer's Shuffle organization (reports and exports its workflows saved), read only: "
        "one GET of Shuffle's files listing, never an upload, edit, delete or share, never a file's content. Newest first "
        "(1 to 50, default 20), optionally only one `namespace`; `listed` how many of the organization's files the "
        "filter kept, `more` when there are more than shown, `namespaces` this organization's own, `dropped` items that "
        "were not this organization's (Shuffle can answer for another one), malformed or repeated, `inactive` its "
        "deleted files, never shown. Each file copied field by field: id, name, namespace, status, content type, size, "
        "times, the workflow that made it (its name from CoPilot's cached list), description, tags, Shuffle's MD5 and "
        "SHA-256, `readable` (active) and `truncated` when a text was cut; every string scrubbed of the Shuffle key, the "
        "organization id, authorizations, user ids, e-mail addresses, link queries and `credential=value` pairs. Never "
        "the organization id, the storage URL or path, or who made it. Every refusal is `{success: false, message, "
        "code}`, never cached. Order of refusals: the namespace's shape (400 `shuffle_files_namespace_invalid`), the "
        "customer (400/403/404 `customer_refused`), no Shuffle for it (409 `no_shuffle`), SB-1: a shared organization "
        "(409 `shuffle_org_shared`, before any Shuffle call, also under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG), SB-14: one "
        "with sub-organizations (409 `shuffle_org_shared`) or one Shuffle can't tell about (502 "
        "`shuffle_org_unconfirmed`). 503 `shuffle_rate_limited` (Retry-After, and `retry_after_seconds` in the body) "
        "when Shuffle is rate-limiting the organization: nothing was read; 502 `shuffle_files_too_large` when the list "
        "is too large; 502 `shuffle_files_unsupported` for a Shuffle without a files API; 502 `shuffle_files_refused` "
        "when Shuffle refuses the listing (the key rejected, or its user not an admin of the organization); 502 "
        "`shuffle_failed` for any other Shuffle failure."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_files(
    response: Response,
    customer_code: str = Query(..., description="The customer whose Shuffle organization's files are listed."),
    namespace: Optional[str] = Query(
        None,
        max_length=128,
        description=(
            "Only the files of this namespace, as the listing's `namespaces` names it (1 to 128 characters, no hidden, "
            "reordering or control characters); default is the unnamed one."
        ),
    ),
    limit: int = Query(
        S.DEFAULT_FILES_LIMIT,
        ge=1,
        le=S.MAX_FILES_LIMIT,
        description="Files to show, newest first (1 to 50).",
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleFilesResponse:
    response.headers["Cache-Control"] = "no-store"
    wanted, problem = S.files_namespace(namespace)
    if problem is not None:
        return _browse_refusal(400, problem, S.FILES_NAMESPACE_CODE)
    target, refusal = await _browse_target(customer_code, current_user, session)
    if refusal is not None:
        return refusal
    try:
        listing = await read_files(target, wanted, limit)
    except BrowseRefusal as exc:
        return _browse_refusal(exc.status, exc.message, exc.code, exc.retry_after)
    except ShuffleError as exc:
        return _browse_shuffle_refusal(exc)
    files = [ShuffleFileOut(**f) for f in listing["files"]]
    return ShuffleFilesResponse(
        success=True,
        message=f"{len(files)} Shuffle file(s)",
        files=files,
        count=len(files),
        limit=listing["limit"],
        namespace=listing["namespace"],
        namespaces=listing["namespaces"],
        listed=listing["listed"],
        more=listing["more"],
        dropped=listing["dropped"],
        inactive=listing["inactive"],
        note=listing["note"],
        checked_at=listing["checked_at"],
    )


# --- SB-27: Shuffle's use-cases offered as starter templates, read only ----------------------------------------------


@playbooks_router.get(
    "/shuffle/usecases",
    response_model=ShuffleUsecasesResponse,
    description=(
        "SB-27: Shuffle's use-cases offered as Response Builder starter templates for this customer: one GET of Shuffle's "
        "use-case list (Shuffle serves the same list to every organization), never a write, never a use-case's own route, "
        "and nothing launched. A use-case is offered only when its structured categories map onto a CoPilot template made "
        "of vetted blocks: SIEM or EDR to Cases (CoPilot opens its own case and adds a neutral comment on the alert), to "
        "Communication (a copy of the starter template Notify on the customer's communication tool) or to Intel (a copy "
        "of Look up the alert's IOCs). One `templates` entry per recipe, listing the use-cases it covers (`usecases`), "
        "with its graph inline, `source: shuffle_usecase`, `based_on` (the starter template copied, which the UI links "
        "rather than offering again, or null) and `shuffle_missing_categories` (from CoPilot's cache only; null when "
        "unknown). Its id (`shuffle-usecase:<recipe>`) is not a /library id and can't be named by a sub-playbook block. "
        "Every other use-case is in `not_offered` with a code, a fixed reason and, for an action CoPilot won't infer on "
        "an EDR, network or identity tool, `suggested_template` (the starter that does it with approval). A use-case's "
        "name, group and description are Shuffle's text (untrusted, scrubbed of the Shuffle key, the organization id, "
        "authorizations, e-mail addresses, link queries and `credential=value` pairs, and bounded: `*_cut` says a field "
        "was cut at its `text_limits` length), only in `usecases` and `not_offered`. Cached 5 minutes per organization "
        "(`cached`); a failed read is remembered per organization (a 429 for its 30-second window, anything else 30 "
        "seconds), so a retry inside it gets the same refusal without asking Shuffle. Every refusal is `{success: false, "
        "message, code}`. Order of refusals: the customer (400/403/404 `customer_refused`), no Shuffle for "
        "it (409 `no_shuffle`), SB-1: a shared organization (409 `shuffle_org_shared`, before any Shuffle call, also "
        "under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG), SB-14: one with sub-organizations (409 `shuffle_org_shared`) or one "
        "Shuffle can't tell about (502 `shuffle_org_unconfirmed`). 503 `shuffle_rate_limited` (Retry-After, and "
        "`retry_after_seconds` in the body) when Shuffle is rate-limiting the organization: nothing was read; 502 "
        "`shuffle_usecases_unsupported` for a Shuffle without a use-case list; 502 `shuffle_usecases_too_large` when the "
        "list is too large; 502 `shuffle_failed` for any other Shuffle failure (an upstream 401/403 is never relayed)."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_usecases(
    response: Response,
    customer_code: str = Query(..., description="The customer whose Shuffle organization the use-cases are offered for."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleUsecasesResponse:
    response.headers["Cache-Control"] = "no-store"
    target, refusal = await _browse_target(customer_code, current_user, session)
    if refusal is not None:
        return refusal
    try:
        listing = await read_usecases(target)
    except BrowseRefusal as exc:
        return _browse_refusal(exc.status, exc.message, exc.code, exc.retry_after)
    except ShuffleError as exc:
        return _browse_shuffle_refusal(exc)
    templates = [ShuffleUsecaseTemplateOut(**t) for t in listing["templates"]]
    not_offered = [ShuffleUsecaseNotOfferedOut(**n) for n in listing["not_offered"]]
    return ShuffleUsecasesResponse(
        success=True,
        message=(
            f"{sum(len(t.usecases) for t in templates)} Shuffle use-case(s) offered as {len(templates)} template(s), "
            f"{len(not_offered)} not offered"
        ),
        templates=templates,
        not_offered=not_offered,
        listed=listing["listed"],
        dropped=listing["dropped"],
        duplicates=listing["duplicates"],
        truncated=listing["truncated"],
        cached=listing["cached"],
        note=listing["note"],
        checked_at=listing["checked_at"],
        text_limits=listing["text_limits"],
    )


# --- SH7a: Shuffle's public app library (search, preview, add / remove an app) ---------------------------------------


def _library_enabled() -> None:
    if not shuffle_lib.library_enabled():
        raise HTTPException(status_code=404, detail=shuffle_lib.DISABLED)


def _library_id(library_id: str) -> str:
    if not shuffle_lib.library_id_ok(library_id):
        raise HTTPException(status_code=400, detail=shuffle_lib.BAD_APP_ID)
    return library_id


@playbooks_router.get(
    "/shuffle/library",
    response_model=ShuffleLibraryResponse,
    description=(
        "Shuffle's whole public app library, searched (24 apps a page), with how many apps carry each category and action "
        "label, and for each app whether this customer's Shuffle organization has it (`installed`, its `app_id` there). "
        "Searched in CoPilot over a copy of Shuffle's public library refreshed about daily: no search term, customer data "
        "or CoPilot key leaves CoPilot. 503 while the library is busy (rate-limited) and no copy is held yet. Every string "
        "is the library's (untrusted text). SB-1: for an organization shared with another customer the library is still "
        "searched, but whether an app is installed is unknown (`installed_note` says why)."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_library_search(
    response: Response,
    customer_code: str = Query(..., description="The customer whose Shuffle organization says which apps are installed."),
    q: str = Query("", max_length=shuffle_lib.Q_MAX, description="Search term (app name, description, category or label)."),
    page: int = Query(0, ge=0, le=shuffle_lib.MAX_PAGE, description="Page, from 0."),
    category: Optional[str] = Query(None, max_length=64, description="Only apps in this category (e.g. Eradication)."),
    label: Optional[str] = Query(None, max_length=64, description="Only apps with this action label (e.g. Isolate host)."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleLibraryResponse:
    response.headers["Cache-Control"] = "no-store"
    _library_enabled()
    if not shuffle_lib.query_ok(q):
        raise HTTPException(status_code=400, detail=shuffle_lib.BAD_QUERY)
    if not shuffle_lib.facet_ok(category) or not shuffle_lib.facet_ok(label):
        raise HTTPException(status_code=400, detail=shuffle_lib.BAD_FILTER)
    target = None
    installed_note = None
    try:
        target = await _shuffle_target(customer_code, current_user, session)
    except ShuffleError as exc:
        if exc.kind == "family_unknown":
            # SB-14: Shuffle couldn't say whether the org has sub-organizations: still browsable, installed unknown.
            installed_note = str(exc)
        elif exc.kind not in SHARED_KINDS:
            raise _shuffle_http_error(exc)
        else:
            installed_note = str(exc) if exc.kind == "shared_family" else SHARED_ORG
    if target is not None and target.shared:
        # SB-1: a shared org's apps say nothing about this customer: never marked installed (in either mode). SB-14: the
        # note says why (sub-organizations, or Shuffle couldn't say).
        target, installed_note = None, _shared_note(target)
    # The library is browsable even when this customer's Shuffle can't list its apps right now: the hits don't depend
    # on the org, only whether each is installed does (then unknown, and said so). No Shuffle for the customer is a 409.
    org = None
    if target is not None:
        try:
            org = await load_org_apps(target)
        except ShuffleError as exc:
            if exc.kind in SETUP_KINDS:
                raise _shuffle_http_error(exc)
            installed_note = str(exc)
    try:
        result = await shuffle_lib.search_library(q, page, category or None, label or None)
    except shuffle_lib.LibraryBusy:
        raise HTTPException(status_code=503, detail=shuffle_lib.BUSY)
    except shuffle_lib.LibraryUnavailable:
        raise HTTPException(status_code=502, detail=shuffle_lib.SEARCH_FAILED)
    apps = shuffle_lib.apply_installed(result["apps"], org)
    return ShuffleLibraryResponse(
        success=True,
        message=f"{len(apps)} app(s)",
        apps=[ShuffleLibraryApp(**a) for a in apps],
        total=result["total"],
        page=result["page"],
        has_more=result["has_more"],
        library_total=result.get("library_total", 0),
        library_partial=bool(result.get("library_partial")),
        facets=ShuffleLibraryFacets(**result["facets"]),
        installed_unknown=org is None,
        installed_note=installed_note,
    )


@playbooks_router.get(
    "/shuffle/library/{library_id}",
    response_model=ShuffleLibraryPreviewResponse,
    description=(
        "One library app's actions and their inputs' names (never values), read through this customer's Shuffle, and whether "
        "the organization has the app. Actions that run code or need a secret input are marked `excluded` (CoPilot never "
        "offers them). An action's risk is `null` until the app is in the organization (it comes from the activated app's "
        "safety hints). Every string is Shuffle's (untrusted text). SB-1: 409 `shuffle_org_shared` when the organization is "
        "shared with another customer."
    ),
    dependencies=[Security(_scope)],
)
async def shuffle_library_preview(
    response: Response,
    library_id: str,
    customer_code: str = Query(..., description="The customer whose Shuffle organization is read."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShuffleLibraryPreviewResponse:
    response.headers["Cache-Control"] = "no-store"
    _library_enabled()
    _library_id(library_id)
    try:
        target = await _shuffle_target(customer_code, current_user, session)
        detail = await shuffle_lib.preview_app(target, library_id)
        org = await load_org_apps(target)
    except shuffle_lib.AppNotFound:
        raise HTTPException(status_code=404, detail=shuffle_lib.APP_UNKNOWN)
    except ShuffleError as exc:
        return _shuffle_refusal(exc)
    found, _n = shuffle_lib.match_org_app(library_id, detail["name"], org)  # by id, else the newest by name
    detail["installed"] = found is not None
    detail["app_id"] = found.app_id if found is not None else None
    actions = [ShuffleLibraryAction(**a) for a in detail.pop("actions")]
    app = ShuffleLibraryAppDetail(**detail, actions=actions)
    return ShuffleLibraryPreviewResponse(success=True, message=f"{len(actions)} action(s)", app=app)


def _library_conflict(message: str, code: str, **extra) -> JSONResponse:
    """A 409 of the library's add / remove routes: CoPilot's ``{success, message}`` plus a ``code`` saying which
    (``already_installed`` with the org's ``app_id``, ``not_installed``, ``name_ambiguous``, ``in_use`` with the
    ``playbooks``, ``no_shuffle``), so the UI never has to read the text."""
    return JSONResponse(status_code=409, content={"success": False, "message": message, "code": code, **extra})


def _library_refusal_result(exc: ShuffleError) -> str:
    """The audit ``result`` of an add / remove refused for the customer's Shuffle org: ``shared_org`` (SB-1 / SB-14),
    ``no_shuffle`` (not configured or mapped), ``org_unconfirmed`` (SB-14: Shuffle couldn't say whether the org has
    sub-organizations; retryable) or ``shuffle_failed`` (any other failure)."""
    if exc.kind in SHARED_KINDS:
        return "shared_org"
    if exc.kind in SETUP_KINDS:
        return "no_shuffle"
    if exc.kind == "family_unknown":
        return "org_unconfirmed"
    return "shuffle_failed"


async def _library_target_refused(exc: ShuffleError, activate: bool, current_user: User, code: str, library_id: str, force: bool):
    """An add / remove refused for the customer's Shuffle org, audited (``_library_refusal_result``): SB-1 / SB-14's
    shared org (409 ``shuffle_org_shared``, SB-14's own text for an org with sub-organizations), no Shuffle (409
    ``no_shuffle``), else Shuffle failed (raised: a 502, SB-14's ``family_unknown`` included)."""
    shared = exc.kind in SHARED_KINDS
    shared_text = str(exc) if exc.kind == "shared_family" else SHARED_ORG
    await shuffle_lib.audit_library_change(
        activate=activate,
        user=current_user,
        customer_code=code,
        library_id=library_id,
        result=_library_refusal_result(exc),
        force=force,
        details=shared_text if shared else str(exc),
    )
    if shared:
        # SB-1: no app is ever added to or removed from an org another customer shares (admins included).
        return _library_conflict(shared_text, SHARED_ORG_CODE)
    if exc.kind in SETUP_KINDS:
        return _library_conflict(str(exc), "no_shuffle")
    raise _shuffle_http_error(exc)


async def _library_change(
    activate: bool,
    library_id: str,
    customer_code: str,
    force: bool,
    current_user: User,
    session: AsyncSession,
):
    # By the database role, not the token's scopes: a demoted admin's old token can't add or remove apps.
    if getattr(current_user, "role_id", None) != RoleEnum.admin:
        await shuffle_lib.audit_library_change(
            activate=activate,
            user=current_user,
            customer_code=customer_code if customer_code_ok(customer_code) else None,
            library_id=library_id if shuffle_lib.library_id_ok(library_id) else None,
            result="not_admin",
            force=force,
            details=shuffle_lib.ADMIN_ONLY,
        )
        raise HTTPException(status_code=403, detail=shuffle_lib.ADMIN_ONLY)
    _library_enabled()
    _library_id(library_id)
    code = await require_visible_customer(customer_code, current_user, session)
    try:
        ref_rows = [] if activate else await shuffle_lib.load_reference_rows(session, code)
        target = await resolve_target(session, code)
        if target.shared:
            raise ShuffleError("shared")  # SB-1: under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG too
    except ShuffleError as exc:
        return await _library_target_refused(exc, activate, current_user, code, library_id, force)
    finally:
        await session.close()
    try:
        # SB-14: an org with sub-organizations is shared (asked once the session is closed; a fresh verdict only).
        target = await check_org_family(target, "strict")
        if target.shared:
            raise ShuffleError(shared_kind(target))  # under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG too (SB-14's own text)
    except ShuffleError as exc:
        return await _library_target_refused(exc, activate, current_user, code, library_id, force)
    try:
        done = await shuffle_lib.set_app_active(target, library_id, activate, current_user, code, force=force, ref_rows=ref_rows)
    except shuffle_lib.AppNotFound:
        raise HTTPException(status_code=404, detail=shuffle_lib.APP_UNKNOWN)
    except shuffle_lib.LibraryConflict as exc:
        extra = {"app_id": exc.app_id} if exc.code == "already_installed" else {}
        return _library_conflict(exc.message, exc.code, **extra)
    except shuffle_lib.LibraryInUse as exc:
        return _library_conflict(shuffle_lib.IN_USE, "in_use", playbooks=exc.names)
    except shuffle_lib.LibraryRefused as exc:
        raise HTTPException(status_code=502, detail=exc.message)
    except ShuffleError as exc:
        raise _shuffle_http_error(exc)
    verb = "added to" if activate else "removed from"
    return ShuffleLibraryChangeResponse(
        success=True,
        message=f"{done['name']} {verb} this customer's Shuffle",
        app_id=done["app_id"],
        name=done["name"],
        library_id=library_id,
        playbooks=done["playbooks"],
    )


@playbooks_router.post(
    "/shuffle/library/{library_id}/activate",
    response_model=ShuffleLibraryChangeResponse,
    description=(
        "Add a library app to this customer's Shuffle organization (admin only, audited). 409 with a `code`: "
        "`already_installed` (with the organization's `app_id`) when it has the app (any version) already, `no_shuffle` "
        "when the customer has no Shuffle organization, `shuffle_org_shared` when it is shared with another customer. The app's credential is then saved in Shuffle (the catalogue's "
        "`credential_setup_url`), never in CoPilot."
    ),
    dependencies=[Security(_admin_scope), Depends(refuse_talon_service_account_dependency)],
)
async def shuffle_library_activate(
    response: Response,
    library_id: str,
    customer_code: str = Query(..., description="The customer whose Shuffle organization gets the app."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return await _library_change(True, library_id, customer_code, False, current_user, session)


@playbooks_router.post(
    "/shuffle/library/{library_id}/deactivate",
    response_model=ShuffleLibraryChangeResponse,
    description=(
        "Remove an app from this customer's Shuffle organization (admin only, audited). 409 with a `code`: `not_installed`, "
        "`name_ambiguous` (several of the organization's apps have its name), `no_shuffle`, `shuffle_org_shared` (the "
        "organization is shared with another customer), or `in_use` (with the "
        "`playbooks`: saved playbooks whose Shuffle action blocks, or workflow blocks on a workflow with a step on the app, "
        "use it) unless `force=true`."
    ),
    dependencies=[Security(_admin_scope), Depends(refuse_talon_service_account_dependency)],
)
async def shuffle_library_deactivate(
    response: Response,
    library_id: str,
    customer_code: str = Query(..., description="The customer whose Shuffle organization loses the app."),
    force: bool = Query(False, description="Remove it even though saved playbooks use it."),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return await _library_change(False, library_id, customer_code, force, current_user, session)
