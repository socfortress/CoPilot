"""External attack surface tables (#1468), phase 1's setup: what each customer allows CoPilot to scan.

- ``attack_surface_settings``: one row per customer. No row is scanning switched off.
- ``attack_surface_seed``: the domains, names and ranges declared as the customer's.
- ``attack_surface_exclusion``: what is never scanned, and why.
- ``attack_surface_global``: one row, the kill switch for the whole deployment.

Tenancy: ``customer_code`` is a hard FK to ``customers.customer_code`` with ON DELETE CASCADE, so
deleting a customer deletes its setup. Each unique key starts with it and also serves the FK.

The services check every value before it is stored (``services/``), and JSON columns hold shapes the
schema validates, so a new option needs no migration. Datetimes are naive UTC, like every other table.
"""

from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from sqlalchemy import JSON
from sqlalchemy import Boolean
from sqlalchemy import Column
from sqlalchemy import ForeignKey
from sqlalchemy import Integer
from sqlalchemy import SmallInteger
from sqlalchemy import String
from sqlalchemy import UniqueConstraint
from sqlmodel import Field
from sqlmodel import SQLModel

from app.time_utils import now_utc

# None is SQL NULL, not the JSON value null, so "IS NULL" means "nothing stored".
_NULLABLE_JSON = JSON(none_as_null=True)


def _customer_code() -> Any:
    # CASCADE: customer deletion only deletes the customer row.
    return Field(sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False))


def _switch(default: bool) -> Any:
    return Field(default=default, sa_column=Column(Boolean, nullable=False, server_default="1" if default else "0"))


class AttackSurfaceSettings(SQLModel, table=True):
    """A customer's switch, its approval, and what is scanned when.

    A customer is scanned only while ``enabled`` is true, ``acknowledged_text_version`` is set and the
    deployment's switch is on (``services/settings.py:scan_blocks``). The four ``acknowledged_*``
    columns record who confirmed the end customer's approval, when, and which version of the text
    they were shown; switching scanning off clears them. The user has no FK: the record outlives them.

    ``extra_ports`` are added to the daily profile's must-not-miss ports. ``max_rate`` is in packets a
    second; NULL is the runner's share of its budget. ``windows`` is
    ``{"timezone", "daily": {"start", "hours"}, "weekly": {"weekday", "start", "hours"}}``, its times
    local to the zone and its weekday 0 for Monday. ``version`` goes up with every save.
    """

    __tablename__ = "attack_surface_settings"
    __table_args__ = (UniqueConstraint("customer_code", name="uq_attack_surface_settings_customer"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = _customer_code()
    enabled: bool = _switch(False)
    acknowledged_text_version: Optional[int] = Field(default=None, sa_column=Column(SmallInteger, nullable=True))
    acknowledged_by_user_id: Optional[int] = Field(default=None, nullable=True)
    acknowledged_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    acknowledged_at: Optional[datetime] = Field(default=None, nullable=True)
    daily_enabled: bool = _switch(True)
    weekly_enabled: bool = _switch(True)
    udp_enabled: bool = _switch(False)
    ssl_enum_ciphers: bool = _switch(False)
    extra_ports: List[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    max_rate: Optional[int] = Field(default=None, nullable=True)
    windows: Dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    version: int = Field(default=1, sa_column=Column(Integer, nullable=False, server_default="1"))
    created_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)


class AttackSurfaceSeed(SQLModel, table=True):
    """Something declared as the customer's, and so in scope.

    ``kind`` is ``domain`` (the name and everything under it; discovery runs on it), ``host`` (one
    name, nothing under it) or ``range`` (an address or a CIDR, with its ``family``, 4 or 6).
    ``value`` is canonical: a lower-case IDNA name, or a range as ``ip_network`` writes it.

    ``source`` is ``manual``, ``knowledge`` (a Customer Knowledge fact, its id in ``source_ref``) or
    ``waf`` (a WAF's site, ``<waf id>:<site id>``). ``hints`` holds what outside registries answered
    about the value when they were last asked (``services/hints.py``); NULL until then.
    """

    __tablename__ = "attack_surface_seed"
    __table_args__ = (UniqueConstraint("customer_code", "kind", "value", name="uq_attack_surface_seed_customer_kind_value"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = _customer_code()
    kind: str = Field(max_length=16, nullable=False)
    value: str = Field(max_length=255, nullable=False)
    family: Optional[int] = Field(default=None, sa_column=Column(SmallInteger, nullable=True))
    source: str = Field(max_length=16, nullable=False)
    source_ref: Optional[str] = Field(default=None, max_length=64, nullable=True)
    note: Optional[str] = Field(default=None, max_length=500, nullable=True)
    hints: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(_NULLABLE_JSON, nullable=True))
    hints_checked_at: Optional[datetime] = Field(default=None, nullable=True)
    created_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    created_at: datetime = Field(default_factory=now_utc, nullable=False)


class AttackSurfaceExclusion(SQLModel, table=True):
    """Something never scanned: an address or range (``range``), or a name and everything under it
    (``name``). Past ``expires_at`` it no longer applies, and stays listed as expired."""

    __tablename__ = "attack_surface_exclusion"
    __table_args__ = (UniqueConstraint("customer_code", "kind", "target", name="uq_attack_surface_exclusion_customer_kind_target"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = _customer_code()
    kind: str = Field(max_length=16, nullable=False)
    target: str = Field(max_length=255, nullable=False)
    reason: str = Field(max_length=500, nullable=False)
    expires_at: Optional[datetime] = Field(default=None, nullable=True)
    created_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    created_at: datetime = Field(default_factory=now_utc, nullable=False)


class AttackSurfaceGlobal(SQLModel, table=True):
    """The deployment's kill switch: one row, ``id`` 1, which the migration inserts. A missing row
    reads as off."""

    __tablename__ = "attack_surface_global"

    id: int = Field(default=1, sa_column=Column(Integer, primary_key=True, autoincrement=False))
    scanning_enabled: bool = _switch(True)
    updated_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)
