import datetime
from typing import Optional

from sqlmodel import Field
from sqlmodel import SQLModel

from app.time_utils import now_utc
from app.time_utils import to_naive_utc


def _now() -> datetime.datetime:
    """The time a rule is disabled, as the naive UTC ``DATETIME`` column holds it. A default computed per row: it used to
    be ``datetime.datetime.now()``, computed once when the module was imported, so every rule disabled during one run of
    the backend recorded the backend's start time (#1462)."""
    return to_naive_utc(now_utc())


class DisabledRule(SQLModel, table=True):
    id: Optional[int] = Field(primary_key=True)
    rule_id: str = Field(index=True)
    previous_level: str = Field(max_length=256)
    new_level: str = Field(max_length=256)
    reason_for_disabling: str = Field(max_length=256)
    # utils/disable_period.py: "7d", "indefinite", or (stored before #1462) free text, read as indefinite
    length_of_time: str = Field(max_length=256)
    date_disabled: datetime.datetime = Field(default_factory=_now)
    disabled_by: str = Field(max_length=256)
