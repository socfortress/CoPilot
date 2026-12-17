"""
A stateful fake Wazuh manager for the ruleset transaction and the rule pack deploy (#1447): the same methods as
``app/connectors/wazuh_manager/services/ruleset_api.py:WazuhRulesetApi``, over files kept in memory.

Every change is recorded in ``calls`` ("write", path, sha256) / ("delete", path) / ("restart",) / ("validate",) /
("logtest",), and failures are injected per test: a file that can't be read or written, a validation that fails, a
restart analysisd never comes back from, logtest messages, warnings in the log after a restart.

``rules()`` lists the stock rules a test gives plus every rule of the files in ``etc/rules``, read with the deploy's
own parser, so a preview sees what a manager holding those files would list.
"""

import hashlib
from contextlib import asynccontextmanager
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from app.connectors.wazuh_manager.services.ruleset_api import RawRead


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


async def no_sleep(_seconds):
    return None


def no_named_lock(monkeypatch):
    """The ruleset lock without MySQL: the in-process lock alone, as on SQLite."""
    from app.db import named_lock

    @asynccontextmanager
    async def always(prefix, label):
        yield True

    monkeypatch.setattr(named_lock, "mysql_named_lock", always)


def stock_rule(rule_id, level=3, filename="0010-stock_rules.xml", groups=("syslog",), if_sid="", if_group="", description="stock"):
    details = {}
    if if_sid:
        details["if_sid"] = if_sid
    if if_group:
        details["if_group"] = if_group
    return {
        "id": rule_id,
        "level": level,
        "filename": filename,
        "relative_dirname": "ruleset/rules",
        "status": "enabled",
        "groups": list(groups),
        "description": description,
        "details": details,
    }


class FakeWazuh:
    def __init__(
        self,
        files: Optional[Dict[str, bytes]] = None,
        *,
        stock: Optional[List[dict]] = None,
        clustered: Optional[bool] = False,
        nodes: Tuple[str, ...] = ("manager",),
        version: str = "4.14.7",
        lists: Tuple[str, ...] = ("etc/lists/audit-keys",),
        ruleset_lists: Optional[Tuple[str, ...]] = None,
    ):
        self.files: Dict[str, bytes] = dict(files or {})  # "etc/rules/name.xml" -> content
        self.stock = list(stock or [])
        self.clustered = clustered
        self.node_names = list(nodes)
        self.api_version = version
        self.lists = list(lists)
        self.ruleset_lists = list(ruleset_lists if ruleset_lists is not None else lists)
        self.calls: List[tuple] = []
        self.restarts = 0
        # Injected behaviour
        self.unreadable: set = set()  # paths whose read is an error
        self.refused: Dict[str, str] = {}  # path -> why the manager refuses to write it
        self.lagging: Dict[str, int] = {}  # path -> reads answered "missing" after it is created
        self.validation: Callable[["FakeWazuh"], Tuple[Optional[bool], str]] = lambda fake: (True, "")
        self.logtest: Callable[["FakeWazuh"], Optional[List[str]]] = lambda fake: ["INFO: (7202): Session initialized with token 'abc'"]
        self.warnings_after_restart: List[str] = []
        self.stuck_after: Optional[int] = None  # analysisd reports no new start time after this many restarts (0: never)
        self.synced = True
        self.restart_ok = True
        self.rules_error = False

    # The recorder; tests may override it to keep another call format
    def record(self, *call):
        self.calls.append(call)

    # -- files -----------------------------------------------------------------------------------------------------
    async def list_files(self, directory: str) -> List[str]:
        return sorted(path.split("/", 2)[2] for path in self.files if path.startswith(directory + "/"))

    async def read(self, directory: str, name: str) -> RawRead:
        path = f"{directory}/{name}"
        if path in self.unreadable:
            return RawRead("error", detail="HTTP 500")
        if self.lagging.get(path, 0) > 0:
            self.lagging[path] -= 1
            return RawRead("missing")
        if path in self.files:
            return RawRead("ok", content=self.files[path])
        return RawRead("missing")

    async def write(self, directory: str, name: str, content: bytes) -> Optional[str]:
        path = f"{directory}/{name}"
        self.record("write", path, sha(content))
        if path in self.refused:
            return self.refused[path]
        self.files[path] = content
        return None

    async def delete(self, directory: str, name: str) -> Optional[str]:
        path = f"{directory}/{name}"
        self.record("delete", path)
        if path not in self.files:
            return "The rules file does not exist"
        del self.files[path]
        return None

    # -- the manager ---------------------------------------------------------------------------------------------------
    async def version(self) -> Optional[str]:
        return self.api_version

    async def cluster_enabled(self) -> Optional[bool]:
        return self.clustered

    async def nodes(self) -> Optional[List[str]]:
        return list(self.node_names) if self.clustered is not None else None

    async def analysisd_starts(self) -> Optional[Dict[str, str]]:
        if self.clustered is None:
            return None
        epoch = self.restarts if self.stuck_after is None else min(self.restarts, self.stuck_after)
        return {node: f"2026-12-14T10:{epoch:02d}:00+00:00" for node in self.node_names}

    async def ruleset_synced(self) -> Optional[bool]:
        return self.synced

    async def validate(self) -> Tuple[Optional[bool], str]:
        self.record("validate")
        return self.validation(self)

    async def restart(self) -> Tuple[bool, str]:
        self.record("restart")
        if not self.restart_ok:
            return False, "refused"
        self.restarts += 1
        return True, "ok"

    async def logtest_load_messages(self) -> Tuple[Optional[List[str]], str]:
        self.record("logtest")
        messages = self.logtest(self)
        return (messages, "") if messages is not None else (None, "logtest is off")

    async def analysisd_warnings_since(self, node: str, since: str, clustered: bool) -> Optional[List[str]]:
        return list(self.warnings_after_restart)

    async def rules(self) -> List[dict]:
        from app.wazuh_rule_packs.domain.rules_xml import parse_rules

        if self.rules_error:
            from app.connectors.wazuh_manager.services.ruleset_api import (
                RulesetApiError,
            )

            raise RulesetApiError("the Wazuh API didn't list its rules")
        listed = list(self.stock)
        for path, content in sorted(self.files.items()):
            if not path.startswith("etc/rules/"):
                continue
            for rule in parse_rules(content):
                details = {}
                if rule.if_sid:
                    details["if_sid"] = ", ".join(str(p) for p in rule.if_sid)
                if rule.if_group:
                    details["if_group"] = "|".join(rule.if_group)
                listed.append(
                    {
                        "id": rule.id,
                        "level": rule.level,
                        "filename": path.split("/", 2)[2],
                        "relative_dirname": "etc/rules",
                        "status": "enabled",
                        "groups": sorted(rule.groups),
                        "description": rule.description,
                        "details": details,
                    },
                )
        return listed

    async def ruleset_config(self) -> Optional[dict]:
        return {
            "rule_dir": ["ruleset/rules", "etc/rules"],
            "decoder_dir": ["ruleset/decoders", "etc/decoders"],
            "rule_exclude": ["0215-policy_rules.xml"],
            "list": list(self.ruleset_lists),
        }

    async def cdb_lists(self) -> Optional[List[str]]:
        return list(self.lists)
