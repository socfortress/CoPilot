"""Demo / simulation seeding for the correlation engine.

A dev utility behind ``POST /api/correlation/{cc}/simulate`` (admin only): it fabricates a small,
realistic multi-alert incident on one host, runs the REAL engine over it (``correlate`` →
``run_followups``) and persists a run through the normal store, so the UI has something to show
without waiting for the live pipeline. It is the engine writing, exactly as a scheduler tick
would — only the input alerts are synthetic. No production data is touched.

The three synthetic alerts form one incident spanning the kill chain:
  1. Credential Access — an LSASS memory dump (process A)
  2. Lateral Movement   — PsExec spawned by process A (a strong process-lineage link to #1)
  3. Collection         — 7-Zip archiving the dump (co-occurrence on the same host)
"""
from __future__ import annotations

from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from loguru import logger

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.followup import CorpusRule
from app.correlation.services.followup import build_corpus  # noqa: F401 (kept for symmetry/tests)
from app.correlation.services.followup import run_followups
from app.correlation.services.persistence import CorrelationStore

DEMO_HOST = "WIN-DEMO-01"
DEMO_USER = "CORP\\jdoe"
# Valid-hex Sysmon process GUIDs (the extractor's _GUID regex is strict hex; a demo GUID with a
# non-hex char is silently dropped and the process-lineage link never forms).
GUID_DUMP = "{dec0de01-0000-0000-0000-000000000001}"
GUID_PSEXEC = "{dec0de02-0000-0000-0000-000000000002}"
GUID_7ZIP = "{dec0de03-0000-0000-0000-000000000003}"


def _pick(corpus: Dict[str, CorpusRule], tactic: str) -> Optional[CorpusRule]:
    """First corpus rule carrying ``tactic`` (canonical title-case), so its real enrichment
    block runs in the hunt. ``None`` when the corpus has none (then a synthetic id is used)."""
    for rule in corpus.values():
        if tactic in rule.tactics:
            return rule
    return None


def _sysmon_eid1(**ov: Any) -> Dict[str, Any]:
    event = {
        "agent_id": "777",
        "agent_name": DEMO_HOST,
        "agent_ip": "10.20.0.11",
        "rule_level": "12",
        "data_win_system_eventID": "1",
        "data_win_system_channel": "Microsoft-Windows-Sysmon/Operational",
        "data_win_system_computer": f"{DEMO_HOST}.corp.example",
        "data_win_eventdata_user": DEMO_USER,
    }
    event.update(ov)
    return event


def build_demo_facts(customer_code: str, corpus: Dict[str, CorpusRule], now: Optional[datetime] = None) -> Tuple[List[AlertFacts], Dict[str, CorpusRule]]:
    """Three synthetic alerts on one host forming a cred-access -> lateral -> collection incident.

    Returns the facts and a corpus augmented with any synthetic seed rules (so ``run_followups``
    can resolve a seed even when the live corpus lacks a matching tactic)."""
    base = (now or datetime.now(timezone.utc)).replace(microsecond=0, tzinfo=None) - timedelta(minutes=8)
    corpus = dict(corpus)

    def seed(tactic: str, name: str, technique: str) -> str:
        rule = _pick(corpus, tactic)
        if rule is not None:
            return rule.id
        synthetic_id = f"demo-{tactic.lower().replace(' ', '-')}"
        corpus[synthetic_id] = CorpusRule(
            id=synthetic_id, name=name, graylog_query="*", analytic_story=(), tactics=frozenset({tactic}),
            data_source=("Sysmon",), product=("Wazuh",), correlation=None, expensive=False,
        )
        return synthetic_id

    cred_id = seed("Credential Access", "LSASS Memory Dump", "T1003.001")
    lateral_id = seed("Lateral Movement", "PsExec Service Execution", "T1021.002")
    collection_id = seed("Collection", "7-Zip Archiving Dump Files", "T1560.001")

    f_dump = AlertFacts(
        alert_id=90001, customer_code=customer_code, title="LSASS Memory Dump via comsvcs.dll",
        seen_at=base, event=_sysmon_eid1(
            rule_id="92100", rule_mitre_tactic="Credential Access", rule_mitre_id="T1003.001",
            rule_description="Credential dumping: LSASS memory dumped via comsvcs.dll MiniDump",
            data_win_eventdata_image="C:\\Windows\\System32\\rundll32.exe",
            data_win_eventdata_commandLine="rundll32 C:\\windows\\system32\\comsvcs.dll, MiniDump 648 C:\\temp\\lsass.dmp full",
            data_win_eventdata_processGuid=GUID_DUMP, data_win_eventdata_parentImage="C:\\Windows\\System32\\cmd.exe",
            data_win_eventdata_hashes="SHA256=DE96A6E69944335375DC1AC238336066889D9FFC7D73628EF4FE1B1B160AB32C"),
        asset_name=DEMO_HOST, severity="high", search_id=cred_id, copilot_alert_id=90001)

    f_lateral = AlertFacts(
        alert_id=90002, customer_code=customer_code, title="PsExec Service Execution to DC01",
        seen_at=base + timedelta(minutes=3), event=_sysmon_eid1(
            rule_id="92200", rule_mitre_tactic="Lateral Movement", rule_mitre_id="T1021.002",
            rule_description="Lateral movement via PsExec service execution",
            data_win_eventdata_image="C:\\tools\\PsExec.exe",
            data_win_eventdata_commandLine="PsExec.exe \\\\DC01 -s -accepteula cmd.exe",
            data_win_eventdata_processGuid=GUID_PSEXEC,
            data_win_eventdata_parentProcessGuid=GUID_DUMP,  # spawned by the dumping process -> lineage link
            data_win_eventdata_parentImage="C:\\Windows\\System32\\rundll32.exe"),
        asset_name=DEMO_HOST, severity="high", search_id=lateral_id, copilot_alert_id=90002)

    f_collect = AlertFacts(
        alert_id=90003, customer_code=customer_code, title="7-Zip Compressing Dump Files",
        seen_at=base + timedelta(minutes=5), event=_sysmon_eid1(
            rule_id="92300", rule_mitre_tactic="Collection", rule_mitre_id="T1560.001",
            rule_description="Collection: 7-Zip archiving a .dmp for exfiltration staging",
            data_win_eventdata_image="C:\\Program Files\\7-Zip\\7z.exe",
            data_win_eventdata_commandLine="7z.exe a -tzip C:\\temp\\out.zip C:\\temp\\lsass.dmp",
            data_win_eventdata_processGuid=GUID_7ZIP, data_win_eventdata_parentImage="C:\\Windows\\System32\\cmd.exe"),
        asset_name=DEMO_HOST, severity="medium", search_id=collection_id, copilot_alert_id=90003)

    return [f_dump, f_lateral, f_collect], corpus


async def simulate_incident(
    customer_code: str,
    store: CorrelationStore,
    corpus: Dict[str, CorpusRule],
    es=None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Fabricate one incident, run the real engine + hunt, persist a run. Returns a small summary."""
    facts, corpus = build_demo_facts(customer_code, corpus, now)
    correlation = correlate(facts, {})

    followups: Dict[int, Any] = {}
    if es is not None:
        from app.correlation.services.followup import seed_rules
        for incident in correlation.incidents:
            if not seed_rules(incident, corpus):
                continue
            try:
                followups[incident.id] = await run_followups(es, incident, corpus, sample_size=5, per_pivot_timeout=8)
            except Exception as exc:  # the hunt is best-effort; an incident still persists without it
                logger.warning(f"demo simulate: follow-up hunt failed for incident {incident.id}: {exc}")

    run_id = await store.save_run(correlation, followups=followups, now=now)
    incident_ids = sorted(i.id for i in correlation.incidents)
    logger.info(f"correlation demo: simulated run {run_id} for {customer_code} ({len(incident_ids)} incident(s))")
    return {
        "run_id": run_id,
        "customer_code": customer_code,
        "incident_count": len(incident_ids),
        "incident_ids": incident_ids,
        "followup_hunts": len(followups),
    }
