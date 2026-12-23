"""A scan's warnings in words (#1468): what went wrong, or was left out, without ending the job. The codes are
the runner's (``easm-runner/``) and CoPilot's own (``ingestion.py``)."""

import re
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from app.attack_surface.schema.inventory import Notice
from app.attack_surface.services import ingestion
from app.attack_surface.services.runner_client import JOB_ERRORS

WARNINGS = {
    ingestion.MOST_NAMES_FAILED: (
        "Most of the names didn't resolve, which is more likely a DNS problem on this side. They count as missed from the third night in a row on."
    ),
    ingestion.MOST_PORTS_SILENT: (
        "Most of the open ports didn't answer, so something may be blocking the scanner. They count as missed from the third night in a row on."
    ),
    ingestion.NAMES_LEFT_OUT: "More names were found on the way than one night looks up.",
    ingestion.CANDIDATES_LEFT_OUT: "More names and addresses outside the declared scope were found than CoPilot lists.",
    ingestion.WILDCARD_NAMES_LEFT_OUT: "Names that only a wildcard record answers for aren't all listed: a few of them stand for the rest.",
    "subfinder_failed": "The search for names in public sources failed. The names known so far were still looked up.",
    "names_capped": "The public sources gave more names than one job takes.",
    "wildcard_check_capped": "The names have too many parent domains for each to be checked for a wildcard record.",
    "too_many_open_ports": "A host answered on more than 256 ports, so what answers on them wasn't looked at.",
}
#: A second look at the open ports, for what answers on them, failed.
_PASS_FAILED = re.compile(r"^(services|tls)_pass_failed_([a-z_]+)$")
_PASSES = {"services": "What answers on some open ports couldn't be told.", "tls": "Some servers' encryption couldn't be looked at."}


def in_words(code: str) -> Optional[str]:
    failed = _PASS_FAILED.fullmatch(code)
    if failed and failed[2] in JOB_ERRORS:
        return f"{_PASSES[failed[1]]} {JOB_ERRORS[failed[2]]}"
    return WARNINGS.get(code)


def notices(summary: Optional[Dict[str, Any]]) -> List[Notice]:
    """A job's warnings, from its summary."""
    found = (summary or {}).get("warnings") or []
    return [Notice(code=warning["code"], text=in_words(warning["code"]), count=warning["count"]) for warning in found]
