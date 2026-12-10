"""A saved response playbook — a reusable graph an analyst names, loads and relaunches.

Scope is ``customer_code``: NULL means the playbook is shared with every customer, a value scopes it
to one tenant. The graph is stored verbatim (nodes with their canvas positions + bindings, and edges)
so loading it restores the canvas exactly. Built-in starter templates are code-defined and served
alongside saved rows; they are read-only and never live here.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from sqlalchemy import JSON
from sqlalchemy import Column
from sqlalchemy import Text
from sqlmodel import Field
from sqlmodel import SQLModel

from app.time_utils import now_utc


class ResponsePlaybook(SQLModel, table=True):
    __tablename__ = "response_playbook"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(max_length=255, index=True)
    description: str = Field(default="", sa_column=Column(Text, nullable=False))
    #: The canvas graph: ``{"nodes": [{id, type, position, inputs}], "edges": [{source, target}]}``.
    graph: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    tags: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    #: NULL = shared with every customer; a value scopes it to that tenant.
    customer_code: Optional[str] = Field(default=None, max_length=50)
    enabled: bool = Field(default=True)
    created_by: str = Field(max_length=255)
    created_at: datetime = Field(default_factory=now_utc)
    updated_at: datetime = Field(default_factory=now_utc)
