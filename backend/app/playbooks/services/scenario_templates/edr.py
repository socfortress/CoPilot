"""PB-1: EDR vendor starter templates (CrowdStrike, Microsoft Defender, SentinelOne, Carbon Black, Huntress, Sophos;
PB-9: Bitdefender GravityZone).

CoPilot has no vendor-native EDR blocks: containment goes through the EDR tool chosen in the customer's Shuffle
(category EDR), whatever the vendor, behind a prompt and the approval gate.
"""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List

from app.playbooks.services.scenario_templates.kit import any_tool
from app.playbooks.services.scenario_templates.kit import case
from app.playbooks.services.scenario_templates.kit import case_note
from app.playbooks.services.scenario_templates.kit import check
from app.playbooks.services.scenario_templates.kit import comment
from app.playbooks.services.scenario_templates.kit import edge
from app.playbooks.services.scenario_templates.kit import ent
from app.playbooks.services.scenario_templates.kit import fmt
from app.playbooks.services.scenario_templates.kit import gate
from app.playbooks.services.scenario_templates.kit import host_block
from app.playbooks.services.scenario_templates.kit import intel
from app.playbooks.services.scenario_templates.kit import node
from app.playbooks.services.scenario_templates.kit import octi
from app.playbooks.services.scenario_templates.kit import present
from app.playbooks.services.scenario_templates.kit import ref
from app.playbooks.services.scenario_templates.kit import search
from app.playbooks.services.scenario_templates.kit import tag
from app.playbooks.services.scenario_templates.kit import template
from app.playbooks.services.scenario_templates.kit import vt

MALICIOUS = "last_analysis_stats.malicious"
EDR_TOOL = "Uses the EDR tool chosen in this customer's Shuffle; Validate names any input still to set. The change waits for an approval."


def _source(vendor: str) -> str:
    return f"Change the Search events block's source to this customer's {vendor} event source if it is named differently."


def _crowdstrike_triage() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("iso", "Isolate this host on the EDR?", "Isolate host", "Skip")
    done = "Host isolated on the EDR after a CrowdStrike detection review, via a playbook."
    nodes = [
        node("ad", "alert_details"),
        present("has_hash", "hash"),
        vt("vt_hash", ent("hash")),
        octi("octi_hash", ent("hash")),
        present("has_ip", "ip"),
        vt("vt_ip", ent("ip")),
        present("has_domain", "domain"),
        vt("vt_domain", ent("domain")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        search("events", "CrowdStrike", "", "24h", phrase=ent("host")),
        *gate_nodes,
        any_tool("isolate", "shuffle_action_change", "EDR", "Isolate host", ent("host")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_hash", "vt_hash", "true"),
        edge("has_hash", "octi_hash", "true"),
        edge("has_ip", "vt_ip", "true"),
        edge("has_domain", "vt_domain", "true"),
        edge("has_host", "info", "true"),
        edge("has_host", "events", "true"),
        edge("info", "iso_ask"),
        edge("events", "iso_ask"),
        *gate_edges,
        edge("iso_go", "isolate", "true"),
        edge("isolate", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "crowdstrike-detection-triage",
        "CrowdStrike detection triage",
        "Use it on a CrowdStrike Falcon detection. It checks the detection's file hash, IP and domain in VirusTotal (the "
        "hash in OpenCTI too), reads the host's details, searches the host's last 24 hours of CrowdStrike events, then "
        "asks whether to isolate the host; once approved it also opens a case and documents it. " + EDR_TOOL + " " + _source("CrowdStrike"),
        scenario="edr",
        vendors=["crowdstrike"],
        kinds=["enrichment", "triage", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _crowdstrike_critical() -> Dict[str, Any]:
    # No Decision on the alert's severity: CrowdStrike alerts store none, so it always read as High and never matched.
    gate_nodes, gate_edges = gate("iso", "Isolate this host? Review the CrowdStrike detection on the alert first.", "Isolate host", "Skip")
    nodes = [
        present("has_host", "host"),
        *gate_nodes,
        any_tool("isolate", "shuffle_action_change", "EDR", "Isolate host", ent("host")),
        case("case"),
        case_note("case_note", "case", "Host isolated on the EDR after a CrowdStrike detection review, via a playbook."),
    ]
    edges = [
        edge("has_host", "iso_ask", "true"),
        *gate_edges,
        edge("iso_go", "isolate", "true"),
        edge("isolate", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "crowdstrike-critical-containment",
        "CrowdStrike detection: contain and open a case",
        "Use it for the fast path on a CrowdStrike detection. It asks whether to isolate the host; once isolated it opens "
        "a case and documents it. " + EDR_TOOL,
        scenario="edr",
        vendors=["crowdstrike"],
        kinds=["response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _defender_triage() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("cases", "host_cases"),
        present("has_user", "user"),
        search("events", "Defender", "", "7d", phrase=ent("user")),
        present("has_hash", "hash"),
        vt("vt_hash", ent("hash")),
        fmt(
            "hash_summary",
            "Defender file {{1}} checked via a playbook. VirusTotal engines flagging it as malicious: {{2}}.",
            ent("hash"),
            ref("vt_hash", MALICIOUS),
        ),
        comment("hash_note", ref("hash_summary", "text")),
        fmt(
            "user_summary",
            "User {{1}} reviewed via a playbook. Defender events naming the user in the last 7 days: {{2}}.",
            ent("user"),
            ref("events", "total"),
        ),
        comment("user_note", ref("user_summary", "text")),
        tag("tag", "defender-triaged"),
    ]
    edges = [
        edge("has_host", "info", "true"),
        edge("has_host", "cases", "true"),
        edge("has_user", "events", "true"),
        edge("has_hash", "vt_hash", "true"),
        edge("hash_summary", "hash_note"),
        edge("user_summary", "user_note"),
        edge("ad", "tag"),
    ]
    return template(
        "defender-alert-triage",
        "Microsoft Defender alert triage",
        "Use it on a Microsoft Defender for Endpoint alert. It reads the host's details and earlier cases, searches the "
        "user's last 7 days of Defender events, checks the file hash in VirusTotal, notes the hash and user findings and "
        "tags the alert. It changes nothing on the endpoint or the account; it comments on and tags the alert. The user "
        "search runs only when the alert's event data carries a user; otherwise type the account in the run inputs before "
        "launching. " + _source("Defender"),
        scenario="edr",
        vendors=["defender"],
        kinds=["enrichment", "triage", "identity"],
        nodes=nodes,
        edges=edges,
    )


def _defender_block_hash() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("bh", "Block this file hash on the EDR?", "Block hash", "Skip")
    nodes = [
        present("has_hash", "hash"),
        vt("vt", ent("hash")),
        octi("octi", ent("hash")),
        check("flagged", ref("vt", MALICIOUS), "greater_than", "0"),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "EDR", "Block hash", ent("hash")),
        comment("note", "File hash blocked on the EDR after VirusTotal flagged it, via a playbook."),
    ]
    edges = [
        edge("has_hash", "vt", "true"),
        edge("has_hash", "octi", "true"),
        edge("flagged", "bh_ask", "true"),
        *gate_edges,
        edge("bh_go", "block", "true"),
        edge("block", "note"),
    ]
    return template(
        "defender-block-file-hash",
        "Microsoft Defender: block a malicious file hash",
        "Use it on a Defender malware alert whose file is confirmed bad. It checks the hash in VirusTotal and OpenCTI and, "
        "when at least one VirusTotal engine flags it, asks whether to block the hash on the EDR. " + EDR_TOOL,
        scenario="edr",
        vendors=["defender"],
        kinds=["enrichment", "response", "containment", "prompt"],
        nodes=nodes,
        edges=edges,
    )


def _sentinelone_triage() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        present("has_hash", "hash"),
        vt("vt_hash", ent("hash")),
        octi("octi_hash", ent("hash")),
        intel("intel_hash", ent("hash")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("cases", "host_cases"),
        search("events", "SentinelOne", "", "7d", phrase=ent("host")),
        fmt(
            "summary",
            "SentinelOne threat triaged via a playbook. Threat: {{1}}. Severity: {{2}}. The lookups are in the playbook run.",
            ref("ad", "alert_name"),
            ref("ad", "severity"),
        ),
        comment("note", ref("summary", "text")),
        tag("tag", "sentinelone-triaged"),
    ]
    edges = [
        edge("has_hash", "vt_hash", "true"),
        edge("has_hash", "octi_hash", "true"),
        edge("has_hash", "intel_hash", "true"),
        edge("has_host", "info", "true"),
        edge("has_host", "cases", "true"),
        edge("has_host", "events", "true"),
        edge("summary", "note"),
        edge("note", "tag"),
    ]
    return template(
        "sentinelone-threat-triage",
        "SentinelOne threat triage",
        "Use it on a SentinelOne threat. It checks the threat's file hash in VirusTotal, OpenCTI and SOCFortress threat "
        "intel, reads the host's details and earlier cases, searches the host's last 7 days of SentinelOne events, then "
        "notes and tags the triage. It changes nothing on the endpoint; it comments on and tags the alert. " + _source("SentinelOne"),
        scenario="edr",
        vendors=["sentinelone"],
        kinds=["enrichment", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _sentinelone_isolation() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("iso", "Isolate this host? VirusTotal confirms the threat.", "Isolate host", "Skip")
    nodes = [
        present("has_hash", "hash"),
        vt("vt", ent("hash")),
        check("confirmed", ref("vt", MALICIOUS), "greater_than", "0"),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        *gate_nodes,
        any_tool("isolate", "shuffle_action_change", "EDR", "Isolate host", ent("host")),
        case("case"),
        case_note("case_note", "case", "Host isolated on the EDR after a confirmed SentinelOne threat, via a playbook."),
    ]
    edges = [
        edge("has_hash", "vt", "true"),
        edge("has_host", "info", "true"),
        edge("confirmed", "iso_ask", "true"),
        edge("info", "iso_ask"),
        *gate_edges,
        edge("iso_go", "isolate", "true"),
        edge("isolate", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "sentinelone-confirmed-threat-isolation",
        "SentinelOne confirmed threat: isolate and open a case",
        "Use it when a SentinelOne threat's file is confirmed bad. When VirusTotal flags the hash it asks whether to "
        "isolate the host; once isolated it opens a case and documents it. Tune the VirusTotal threshold in the Decision "
        "block. " + EDR_TOOL,
        scenario="edr",
        vendors=["sentinelone"],
        kinds=["response", "containment", "prompt", "case", "enrichment"],
        nodes=nodes,
        edges=edges,
    )


def _carbonblack() -> Dict[str, Any]:
    nodes = [
        present("has_hash", "hash"),
        vt("vt", ent("hash")),
        octi("octi", ent("hash")),
        search("events", "CarbonBlack", "", "7d", phrase=ent("hash")),
        # More than this alert's own event: the hash shows up beyond it.
        check("seen", ref("events", "total"), "greater_than", "1"),
        tag("tag", "watchlist-hit"),
        fmt(
            "summary",
            "Hash {{1}} checked via a playbook. Carbon Black events naming it in the last 7 days: {{2}}. VirusTotal "
            "engines flagging it as malicious: {{3}}.",
            ent("hash"),
            ref("events", "total"),
            ref("vt", MALICIOUS),
        ),
        comment("note", ref("summary", "text")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("packages", "agent_packages", search=""),
    ]
    edges = [
        edge("has_hash", "vt", "true"),
        edge("has_hash", "octi", "true"),
        edge("has_hash", "events", "true"),
        edge("seen", "tag", "true"),
        edge("summary", "note"),
        edge("has_host", "info", "true"),
        edge("has_host", "packages", "true"),
    ]
    return template(
        "carbonblack-watchlist-triage",
        "Carbon Black watchlist hit triage",
        "Use it on a Carbon Black watchlist or binary alert. It checks the file hash in VirusTotal and OpenCTI, counts "
        "the hash's last 7 days of Carbon Black events and notes how often with the VirusTotal verdict; when the hash "
        "shows up beyond this alert it tags the alert watchlist-hit. It also reads the host's details and packages. It "
        "changes nothing on the endpoint; it comments on and tags the alert. " + _source("CarbonBlack"),
        scenario="edr",
        vendors=["carbonblack"],
        kinds=["enrichment", "triage", "hunt"],
        nodes=nodes,
        edges=edges,
    )


def _huntress() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("iso", "Isolate this host? Huntress found a persistence foothold.", "Isolate host", "Skip")
    done = "Host isolated on the EDR after a Huntress persistence finding, via a playbook."
    nodes = [
        node("ad", "alert_details"),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("cases", "host_cases"),
        search("events", "Huntress", "", "30d", phrase=ent("host")),
        tag("tag", "huntress-finding"),
        *gate_nodes,
        any_tool("isolate", "shuffle_action_change", "EDR", "Isolate host", ent("host")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_host", "info", "true"),
        edge("has_host", "cases", "true"),
        edge("has_host", "events", "true"),
        edge("ad", "tag"),
        edge("info", "iso_ask"),
        edge("cases", "iso_ask"),
        edge("events", "iso_ask"),
        *gate_edges,
        edge("iso_go", "isolate", "true"),
        edge("isolate", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "huntress-persistence-finding",
        "Huntress persistence finding",
        "Use it on a Huntress persistence or foothold finding. It tags the alert, reads the host's details and earlier "
        "cases, searches the host's last 30 days of Huntress events, then asks whether to isolate the host; once approved "
        "it also opens a case and documents it. " + EDR_TOOL + " " + _source("Huntress"),
        scenario="edr",
        vendors=["huntress"],
        kinds=["triage", "hunt", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _sophos() -> Dict[str, Any]:
    nodes = [
        present("has_hash", "hash"),
        vt("vt_hash", ent("hash")),
        intel("intel_hash", ent("hash")),
        fmt(
            "hash_summary",
            "Sophos file {{1}} checked via a playbook. VirusTotal engines flagging it as malicious: {{2}}.",
            ent("hash"),
            ref("vt_hash", MALICIOUS),
        ),
        comment("hash_note", ref("hash_summary", "text")),
        present("has_ip", "ip"),
        vt("vt_ip", ent("ip")),
        octi("octi_ip", ent("ip")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        search("events", "Sophos", "", "24h", phrase=ent("host")),
        fmt(
            "host_summary",
            "Host {{1}} reviewed via a playbook. OS: {{2}}. Sophos events naming it in the last 24 hours: {{3}}.",
            ent("host"),
            ref("info", "os"),
            ref("events", "total"),
        ),
        comment("host_note", ref("host_summary", "text")),
        # PB-12: the tag hangs off the alert's details, never the host branch, so an alert naming no host is tagged too.
        node("ad", "alert_details"),
        tag("tag", "sophos-triaged"),
    ]
    edges = [
        edge("has_hash", "vt_hash", "true"),
        edge("has_hash", "intel_hash", "true"),
        edge("hash_summary", "hash_note"),
        edge("has_ip", "vt_ip", "true"),
        edge("has_ip", "octi_ip", "true"),
        edge("has_host", "info", "true"),
        edge("has_host", "events", "true"),
        edge("host_summary", "host_note"),
        edge("ad", "tag"),
    ]
    return template(
        "sophos-detection-triage",
        "Sophos detection triage",
        "Use it on a Sophos Central detection. It checks the file hash (VirusTotal, SOCFortress threat intel) and the IP "
        "(VirusTotal, OpenCTI), reads the host's details and counts its last 24 hours of Sophos events, then notes the "
        "hash and host findings and tags the alert. It changes nothing on the endpoint; it comments on and tags the "
        "alert. " + _source("Sophos"),
        scenario="edr",
        vendors=["sophos"],
        kinds=["enrichment", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _bitdefender_triage() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "iso",
        "Isolate this host on the EDR? Review the Bitdefender detection, the lookups and the host's events in the run first.",
        "Isolate host",
        "Skip",
    )
    done = "Host isolated on the EDR after a Bitdefender detection review, via a playbook."
    nodes = [
        node("ad", "alert_details"),
        present("has_hash", "hash"),
        vt("vt_hash", ent("hash")),
        octi("octi_hash", ent("hash")),
        intel("intel_hash", ent("hash")),
        present("has_ip", "ip"),
        vt("vt_ip", ent("ip")),
        octi("octi_ip", ent("ip")),
        present("has_domain", "domain"),
        vt("vt_domain", ent("domain")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("cases", "host_cases"),
        search("events", "Bitdefender", "", "24h", phrase=ent("host")),
        *gate_nodes,
        any_tool("isolate", "shuffle_action_change", "EDR", "Isolate host", ent("host")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_hash", "vt_hash", "true"),
        edge("has_hash", "octi_hash", "true"),
        edge("has_hash", "intel_hash", "true"),
        edge("has_ip", "vt_ip", "true"),
        edge("has_ip", "octi_ip", "true"),
        edge("has_domain", "vt_domain", "true"),
        edge("has_host", "info", "true"),
        edge("has_host", "cases", "true"),
        edge("has_host", "events", "true"),
        # The question follows the host reads whatever they found (a source named differently is no reason not to ask).
        edge("info", "iso_ask"),
        edge("cases", "iso_ask"),
        edge("events", "iso_ask"),
        *gate_edges,
        edge("iso_go", "isolate", "true"),
        edge("isolate", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "bitdefender-detection-triage",
        "Bitdefender GravityZone detection triage",
        "Use it on a Bitdefender GravityZone detection (malware, a blocked attack or an exploit on an endpoint). It checks "
        "the detection's file hash in VirusTotal, OpenCTI and SOCFortress threat intel, its IP in VirusTotal and OpenCTI and "
        "its domain in VirusTotal, reads the host's details and earlier cases, searches the host's last 24 hours of "
        "Bitdefender events, then asks whether to isolate the host; once approved it also opens a case and documents it. "
        + EDR_TOOL
        + " "
        + _source("Bitdefender"),
        scenario="edr",
        vendors=["bitdefender"],
        kinds=["enrichment", "triage", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


EDR: List[Dict[str, Any]] = [
    _crowdstrike_triage(),
    _crowdstrike_critical(),
    _defender_triage(),
    _defender_block_hash(),
    _sentinelone_triage(),
    _sentinelone_isolation(),
    _carbonblack(),
    _huntress(),
    _sophos(),
    _bitdefender_triage(),
]
