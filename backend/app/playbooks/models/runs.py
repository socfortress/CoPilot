"""Persistence for a response-playbook run — the async flow engine's durable state.

A *run* is one launch of a graph. It is executed in the background (``POST /run`` returns a run id
straight away) and the builder polls ``GET /runs/{run_uuid}`` for live per-node status. The graph and
entities are snapshotted on the run so the record stands on its own (for a reload, and for the
history/replay phase). A dry run records what *would* execute without calling any service.

New-file rule (CLAUDE.md): these models are imported in ``backend/alembic/env.py`` so autogenerate and
the hand-written migration ``a1316a0b1c2d`` see them.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from typing import Dict
from typing import Optional

from sqlalchemy import JSON
from sqlalchemy import Column
from sqlalchemy import Index
from sqlalchemy import Text
from sqlalchemy import UniqueConstraint
from sqlmodel import Field
from sqlmodel import SQLModel

from app.time_utils import now_utc


class ResponsePlaybookRun(SQLModel, table=True):
    __tablename__ = "response_playbook_run"

    id: Optional[int] = Field(default=None, primary_key=True)
    #: Public id used for polling; a UUID so it is unguessable and worker-independent.
    run_uuid: str = Field(max_length=64, index=True, unique=True)
    #: The customer the run was scoped to (customer-scoped nodes like event search need it).
    customer_code: Optional[str] = Field(default=None, max_length=50)
    #: running | completed | failed | awaiting_approval.
    status: str = Field(default="running", max_length=20)
    dry_run: bool = Field(default=False)
    #: The alert the run was launched from — write-back and response nodes act on it, and the
    #: approval step (executed in a later request) reads it from here.
    alert_id: Optional[int] = Field(default=None)
    created_by: str = Field(max_length=255)
    created_at: datetime = Field(default_factory=now_utc)
    completed_at: Optional[datetime] = Field(default=None)
    node_count: int = Field(default=0)
    ok_count: int = Field(default=0)
    #: How the run executed: 'live' or 'simulated' (the ``PLAYBOOKS_SIMULATE_ENDPOINTS`` switch).
    mode: str = Field(default="live", max_length=10)
    #: True when a change action was actually faked (simulate on *and* the graph had a change node), so a
    #: simulated containment never reads as a real one (Roadmap 1.6). ``mode`` tracks the switch; this the effect.
    simulated: bool = Field(default=False)
    #: Groundwork for a later liveness item (R18): when the worker last touched this run.
    heartbeat_at: Optional[datetime] = Field(default=None)
    #: Which saved playbook the run was launched from (for suggestions/metrics); the name is display-only.
    playbook_id: Optional[str] = Field(default=None, max_length=80, index=True)
    playbook_name: Optional[str] = Field(default=None, max_length=255)
    #: Groundwork for later evidence/undo items — not read this tick.
    evidence_sha256: Optional[str] = Field(default=None, max_length=64)
    undo_of: Optional[str] = Field(default=None, max_length=64)
    #: The graph that ran and the entities it read, snapshotted so the run record is self-contained.
    graph_snapshot: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    entities_snapshot: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))


class ResponsePlaybookNodeRun(SQLModel, table=True):
    __tablename__ = "response_playbook_node_run"

    id: Optional[int] = Field(default=None, primary_key=True)
    run_uuid: str = Field(max_length=64, index=True)
    node_id: str = Field(max_length=64)
    node_type: str = Field(max_length=100)
    #: pending | running | ok | empty | error | awaiting_approval | denied.
    status: str = Field(default="pending", max_length=20)
    summary: str = Field(default="", sa_column=Column(Text, nullable=False))
    data: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    error: Optional[str] = Field(default=None, sa_column=Column(Text))
    started_at: Optional[datetime] = Field(default=None)
    finished_at: Optional[datetime] = Field(default=None)
    #: For a change node that needed approval: who approved/denied it, and when.
    decided_by: Optional[str] = Field(default=None, max_length=255)
    decided_at: Optional[datetime] = Field(default=None)
    #: When the node began awaiting a human decision (R11): the approval TTL is measured from here, not the
    #: run's launch, so a change queued late in a run still has its full window.
    awaiting_since: Optional[datetime] = Field(default=None)
    #: Groundwork (R11) for later retry/provenance/undo items — written and read by those items, not this tick.
    resolved_inputs: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    input_sources: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    target_snapshot: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    attempt: int = Field(default=0)

    __table_args__ = (Index("ix_response_playbook_node_run_run_uuid_node_id", "run_uuid", "node_id", unique=True),)


class ResponsePlaybookHostLock(SQLModel, table=True):
    """Groundwork (R11) for per-host serialisation of endpoint actions: one lock row per (customer, host).

    No R11 code acquires or reads a lock — a later safety item does. It lives in this file so
    ``backend/alembic/env.py``'s existing import of this module registers it for autogenerate.
    """

    __tablename__ = "response_playbook_host_lock"

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = Field(max_length=50)
    hostname_key: str = Field(max_length=255)
    run_uuid: str = Field(max_length=64)
    node_id: str = Field(max_length=64)
    acquired_by: str = Field(max_length=255)
    acquired_at: datetime = Field(default_factory=now_utc)
    expires_at: datetime

    __table_args__ = (UniqueConstraint("customer_code", "hostname_key", name="uq_response_playbook_host_lock_customer_hostname"),)
