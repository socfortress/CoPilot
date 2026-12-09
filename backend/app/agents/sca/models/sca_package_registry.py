"""
Registry that maps SCA application categories to the automatic tags (#1434) CoPilot puts on the agents
running that software.

To add support for a new application:
  1. Add a new entry to ``SCA_PACKAGE_REGISTRY`` below.
  2. Set ``sca_application`` to the value used in the CoPilot-SCA index.json
     ``application`` field so the link back to available policies is automatic.
  3. List its tags, each ``(key, value)``. If CoPilot doesn't look for the software yet, add it to
     ``SOFTWARE`` in ``app/agents/asset_context/utils/software.py`` first.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict
from typing import Tuple

from app.agents.asset_context.utils.software import Tag


@dataclass(frozen=True)
class ScaPackageEntry:
    """A single entry in the SCA package registry."""

    # Human-readable label shown in API responses.
    display_name: str

    # The ``application`` value from the CoPilot-SCA index.json so we can
    # cross-reference available policies automatically.
    sca_application: str

    # The automatic tags of agents running it.
    tags: Tuple[Tag, ...]


# ── The registry ────────────────────────────────────────────────────────
# Add new entries here as SCA policies are created for more applications.

SCA_PACKAGE_REGISTRY: Dict[str, ScaPackageEntry] = {
    "apache": ScaPackageEntry("Apache HTTP Server", "apache", (("web-server", "Apache"),)),
    "nginx": ScaPackageEntry("NGINX", "nginx", (("web-server", "NGINX"),)),
    "iis": ScaPackageEntry("Microsoft IIS", "iis", (("web-server", "IIS"),)),
    "mysql": ScaPackageEntry("MySQL / MariaDB", "mysql", (("database", "MySQL"), ("database", "MariaDB"))),
    "postgresql": ScaPackageEntry("PostgreSQL", "postgresql", (("database", "PostgreSQL"),)),
    "sqlserver": ScaPackageEntry("Microsoft SQL Server", "sqlserver", (("database", "SQL Server"),)),
}
