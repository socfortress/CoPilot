"""The verdict context beside the agreement gate's score (``GET /api/talon/v2/automation/{customer_code}/verdicts``;
talon-analyst plan AP-2b, SPEC D104 b, its §5.9 FR-API-47): Talon's severity against people's
``TRUE_POSITIVE`` / ``FALSE_POSITIVE`` verdicts on a customer's alerts, leaving out the reports that
suspected testing. Shown on the customer's AI Automation section; it never earns or demotes a level.

talon-analyst counts it: a report's ``testing_suspected`` never reaches CoPilot (talon-analyst's §7.4),
so CoPilot can't leave those reports out itself, and only counts cross. It is asked with the
connector's API key alone, as the Knowledge panel is (``services/talon_knowledge.py``), whose rules
apply:

- **Who:** an admin, by token and ``role_id``, never the Talon service account (the policy's rule,
  ``talon_automation._refuse_non_admin``). Behind "Talon v2".
- **Tenancy before Talon is asked** (``customer_problem``): talon-analyst's grammar, the caller's
  access, then an exact-case ``customers`` row. **The request's database session is closed first.**
- **The answer must name its owner** (``customer_code`` exactly the one asked) and is copied field by
  field: every count a non-negative integer, the severities exactly CoPilot's five (one missing reads
  0, one unknown makes the answer unusable), ``verdicts`` one of talon-analyst's four, ``days`` the one
  asked. Anything else is a wrong-shape 502, never shown.
- **What agrees is decided here** (``AGREEING``, ``NEUTRAL``), not by talon-analyst, so the rule lives
  in one place: a true positive Talon rated High or Critical agrees, and so does a false positive it
  rated Low or Informational. Medium counts neither way (``neutral``): it is in neither ``agreed`` nor
  ``compared``, as a true positive or a false positive.
- **Errors** are ``{"detail", "code"}`` fixed texts, and Talon's own text is never relayed: any 404 is
  ``unsupported`` (a talon-analyst before FR-API-47, or its v2 API off); its 503 (no CoPilot database
  reads configured) and its 502 (a failed read) are ``unavailable``; a 401 is CoPilot's key, a 502 (a
  401 would log the user out); no answer within the client's 8 s is a 504.
"""
from typing import Any
from typing import Dict
from typing import Optional
from typing import Union

from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.connectors.talon.schema.talon_automation import TalonAutomationVerdicts
from app.connectors.talon.services.talon_automation import _refuse_non_admin
from app.connectors.talon.services.talon_knowledge import _moment
from app.connectors.talon.services.talon_memory import FAILED
from app.connectors.talon.services.talon_memory import KEY_REFUSED
from app.connectors.talon.services.talon_memory import WRONG_SHAPE
from app.connectors.talon.services.talon_memory import Talon
from app.connectors.talon.services.talon_memory import _connector_then_release
from app.connectors.talon.services.talon_memory import _count
from app.connectors.talon.services.talon_memory import _parsed
from app.connectors.talon.services.talon_memory import customer_problem
from app.connectors.talon.services.talon_memory import problem
from app.connectors.talon.utils import memory_client
from app.connectors.talon.utils.memory_client import MemoryAnswer

PREFIX = "/v2/automation/verdicts"
DAYS_DEFAULT = 90  # the gate's window (D104 c)
DAYS_MAX = 365
SEVERITIES = ("Critical", "High", "Medium", "Low", "Informational")
READABLE = ("read", "verdict_only", "missing", "denied")
#: What CoPilot calls agreeing (D104 b shows it; it decides nothing): per verdict, the severities that agree with it.
AGREEING: Dict[str, tuple] = {
    "true_positive": ("Critical", "High"),
    "false_positive": ("Low", "Informational"),
}
#: The severities that count neither way, whatever the verdict: never agreeing, never disagreeing, never compared.
NEUTRAL = ("Medium",)

# ── fixed texts ───────────────────────────────────────────────────────────────

OLD_TALON = "This Talon can't count verdicts yet: upgrade talon-analyst, and check that its v2 API (TALON_V2_API) is on"
REFUSED_CODE = "Talon refused this customer code"
NO_READS = "Talon can't read CoPilot's database, so it has no verdicts to count (TALON_COPILOT_DB_URL)"
READ_FAILED = "Talon couldn't count the verdicts; try again shortly"
NO_ANSWER = "Talon didn't answer in time; try again shortly"
UNREACHABLE = "Talon could not be reached"


def _refusal(answer: MemoryAnswer, talon: Optional[Talon] = None) -> Optional[JSONResponse]:
    """The answer as CoPilot's refusal, or None for a usable 2xx. Nothing of Talon's is relayed."""
    status = answer.status
    if status is None:
        return problem(504, NO_ANSWER, "unavailable") if answer.timed_out else problem(502, UNREACHABLE, "unavailable")
    if 200 <= status < 300:
        return problem(502, WRONG_SHAPE, "bad_answer") if answer.error else None
    if status == 404:
        return problem(404, OLD_TALON, "unsupported")
    if status in (400, 422):
        return problem(400, REFUSED_CODE, "invalid")
    if status == 401:
        logger.error("Talon verdicts: talon-analyst refused CoPilot's API key (401)")
        return problem(502, KEY_REFUSED, "unavailable")
    if status == 503:
        return problem(503, NO_READS, "unavailable")
    if status == 502:
        return problem(502, READ_FAILED, "unavailable")
    logger.error(f"Talon verdicts: talon-analyst answered {status}")
    return problem(502, FAILED, "unavailable")


def _row(raw: Any) -> Optional[Dict[str, int]]:
    """One verdict's counts by severity: exactly CoPilot's five, a missing one 0; None if unusable."""
    if not isinstance(raw, dict) or any(key not in SEVERITIES for key in raw):
        return None
    counts = {severity: _count(raw.get(severity, 0)) for severity in SEVERITIES}
    if any(value is None for value in counts.values()):
        return None
    return counts


def parse_verdicts(raw: Any, customer_code: str, days: int) -> Optional[TalonAutomationVerdicts]:
    """The answer, or None: not an object, not this customer's, not the window asked, or a field that
    isn't what FR-API-47 says."""
    if not isinstance(raw, dict):
        return None
    if raw.get("customer_code") != customer_code:
        logger.warning("Talon verdicts: an answer that isn't the customer's asked for was not shown")
        return None
    if raw.get("days") != days or raw.get("verdicts") not in READABLE or not isinstance(raw.get("capped"), bool):
        return None
    counts = {name: _count(raw.get(name)) for name in ("reports", "testing_left_out", "undecided", "unrated")}
    true_positive, false_positive = _row(raw.get("true_positive")), _row(raw.get("false_positive"))
    if any(value is None for value in counts.values()) or true_positive is None or false_positive is None:
        return None
    rows = {"true_positive": true_positive, "false_positive": false_positive}
    return TalonAutomationVerdicts(
        customer_code=customer_code,
        days=days,
        since=_moment(raw.get("since")),
        true_positive=true_positive,
        false_positive=false_positive,
        verdicts=raw["verdicts"],
        capped=raw["capped"],
        agreed=sum(rows[name][severity] for name, severities in AGREEING.items() for severity in severities),
        compared=sum(count for row in rows.values() for severity, count in row.items() if severity not in NEUTRAL),
        neutral=sum(row[severity] for row in rows.values() for severity in NEUTRAL),
        **counts,
    )


async def verdict_context(
    user: User,
    session: AsyncSession,
    customer_code: str,
    days: int = DAYS_DEFAULT,
) -> Union[TalonAutomationVerdicts, JSONResponse]:
    await _refuse_non_admin(user, session)
    refused = await customer_problem(user, session, customer_code)
    if refused is not None:
        await session.close()
        return refused
    talon = await _connector_then_release(session)
    if isinstance(talon, JSONResponse):
        return talon
    answer = await memory_client.request(
        "GET",
        talon.url,
        [customer_code],
        api_key=talon.api_key,
        params={"days": days},
        prefix=PREFIX,
    )
    return _parsed(answer, lambda raw: parse_verdicts(raw, customer_code, days), talon, refusal=_refusal)
