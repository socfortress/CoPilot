"""Wazuh rules disabled through CoPilot go back to their level once their time is up (#1462).

``POST /wazuh_manager/rule/disable`` lowers a rule to level 1 in its file on the manager and records it in
``disabledrule``, with the level it had and ``length_of_time`` (``utils/disable_period.py``). ``reenable_expired_rules``
(the ``reenable_expired_wazuh_rules`` job) puts every rule whose time is up back at that level, restarts the manager
once for all of them (the whole cluster when there is one), and only then deletes their rows. A rule whose file can't
be read or written, or a restart that fails, keeps its row and is tried again at the next run: putting a level back
twice is the same change. So does a rule the manager lists no more (``rules.RuleNotFoundError``): should it come back (a
rule directory put back in ossec.conf, the API user's rights restored), its row is the only record of its level, and an
admin's ``POST /rule/enable`` drops it. A built-in rule's row is dropped without asking the manager to write anything:
CoPilot refuses to change those (``rules.BuiltInRuleError``), so a row for one holds nothing to put back.

A rule recorded more than once (two disable requests at the same moment can both pass the route's check) goes back to
the level of its oldest row, the one it had before CoPilot first lowered it, and loses every row; ``/rule/enable`` does
the same.
"""

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from typing import Dict
from typing import List
from typing import Optional

from loguru import logger
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.connectors.wazuh_manager.models.rules import DisabledRule
from app.connectors.wazuh_manager.services.rules import BuiltInRuleError
from app.connectors.wazuh_manager.services.rules import RuleNotFoundError
from app.connectors.wazuh_manager.services.rules import convert_to_xml
from app.connectors.wazuh_manager.services.rules import fetch_file_content
from app.connectors.wazuh_manager.services.rules import fetch_rule_location
from app.connectors.wazuh_manager.services.rules import set_rule_level
from app.connectors.wazuh_manager.services.rules import upload_updated_rule
from app.connectors.wazuh_manager.services.ruleset_transaction import RulesetBusy
from app.connectors.wazuh_manager.services.ruleset_transaction import ruleset_lock
from app.connectors.wazuh_manager.utils.disable_period import expiry
from app.connectors.wazuh_manager.utils.universal import restart_wazuh_manager_service
from app.time_utils import now_utc
from app.time_utils import to_naive_utc


@dataclass
class ReenableRun:
    """What one run did. ``failed``: rules due and still disabled; ``restart_failed``: their files were put back, but
    the manager wasn't restarted, so every one of them is tried again; ``built_in``: rows dropped with nothing to put
    back (built-in rules, which CoPilot never changes)."""

    due: List[str] = field(default_factory=list)
    reenabled: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)
    built_in: List[str] = field(default_factory=list)
    restart_failed: bool = False
    busy: bool = False  # another ruleset change held the manager: nothing was done


async def restore_rule_level(rule_id: str, level: str) -> bool:
    """Puts ``rule_id`` back at ``level`` in its file on the manager, without restarting it. False when the file the
    manager names for the rule doesn't hold it: nothing is written then. Raises ``BuiltInRuleError`` for a built-in rule."""
    location = await fetch_rule_location(rule_id)
    content = await fetch_file_content(location)
    found, updated = await set_rule_level(content, rule_id, level)
    if found is None:
        return False
    await upload_updated_rule(location, await convert_to_xml(updated))
    return True


def due_rules(rows: List[DisabledRule], now: datetime) -> Dict[str, List[DisabledRule]]:
    """The rules whose time is up at ``now``, each with all of its rows, oldest first; a rule's oldest row decides."""
    by_rule: Dict[str, List[DisabledRule]] = {}
    for row in sorted(rows, key=lambda r: r.id):
        by_rule.setdefault(row.rule_id, []).append(row)
    due = {}
    for rule_id, rule_rows in by_rule.items():
        until = expiry(rule_rows[0].date_disabled, rule_rows[0].length_of_time)
        if until is not None and until <= now:
            due[rule_id] = rule_rows
    return due


async def reenable_expired_rules(session: AsyncSession, now: Optional[datetime] = None) -> ReenableRun:
    """One run: every rule whose time is up back at its level, one restart, then their rows deleted. While another
    ruleset change holds the manager (a pack deploy), nothing is done and the next run tries again."""
    moment = now or to_naive_utc(now_utc())
    rows = (await session.execute(select(DisabledRule))).scalars().all()
    due = due_rules(list(rows), moment)
    run = ReenableRun(due=list(due))
    if not due:
        return run
    try:
        async with ruleset_lock("expired rules re-enabled"):
            return await _reenable(session, due, run)
    except RulesetBusy as e:
        logger.info(f"Wazuh rule re-enable: {e} The {len(due)} rule(s) due are tried again at the next run.")
        run.busy = True
        run.failed = list(due)
        return run


async def _reenable(session: AsyncSession, due: Dict[str, List[DisabledRule]], run: ReenableRun) -> ReenableRun:
    restored: List[str] = []
    for rule_id, rule_rows in due.items():
        try:
            if await restore_rule_level(rule_id, rule_rows[0].previous_level):
                restored.append(rule_id)
                continue
            logger.warning(f"Wazuh rule re-enable: rule {rule_id} is not in the file the manager names for it; kept disabled")
        except BuiltInRuleError:
            logger.warning(f"Wazuh rule re-enable: rule {rule_id} is a built-in rule, which CoPilot never changed; its row is dropped")
            run.built_in.append(rule_id)
            continue
        except RuleNotFoundError:
            logger.warning(
                f"Wazuh rule re-enable: the Wazuh manager lists no rule {rule_id}; its row is kept in case the rule comes "
                "back, and POST /api/wazuh_manager/rule/enable drops it",
            )
        except Exception as e:  # noqa: BLE001 - this rule is tried again at the next run, the others go on
            logger.error(f"Wazuh rule re-enable: rule {rule_id} could not be put back: {type(e).__name__}: {getattr(e, 'detail', e)}")
        run.failed.append(rule_id)
    done = list(run.built_in)
    if restored:
        restart = await restart_wazuh_manager_service()
        if (restart or {}).get("success"):
            done.extend(restored)
            run.reenabled = restored
        else:
            logger.error(
                f"Wazuh rule re-enable: the manager was not restarted ({(restart or {}).get('message', 'no Wazuh-Manager connector')}); "
                f"rules {restored} keep their rows and are tried again at the next run",
            )
            run.restart_failed = True
            run.failed.extend(restored)
    if done:
        ids = [row.id for rule_id in done for row in due[rule_id]]
        await session.execute(delete(DisabledRule).where(DisabledRule.id.in_(ids)))
        await session.commit()
    return run
