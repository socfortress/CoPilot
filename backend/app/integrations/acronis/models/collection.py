from datetime import datetime
from typing import Optional

from sqlmodel import Field
from sqlmodel import SQLModel


class AcronisCollectionCursor(SQLModel, table=True):
    """Where a customer's next Acronis collection starts.

    `read_until` is when the customer's last successful collection began (naive UTC): the module
    reads Acronis up to its own clock, later than that, so everything updated before it was read.
    `deployed_at` is when the customer was last deployed, and is what a read that can't reach back
    is measured from until a collection succeeds. No row, or no `read_until`, means nothing was
    collected yet, so the next collection reads the last day. No foreign key: a row left by a
    deleted customer is harmless, and Deploy replaces the customer's row.
    """

    __tablename__ = "acronis_collection_cursor"

    customer_code: str = Field(primary_key=True, max_length=50)
    read_until: Optional[datetime] = Field(default=None, nullable=True)
    deployed_at: Optional[datetime] = Field(default=None, nullable=True)
