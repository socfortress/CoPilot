"""PB-1: general analysis starter templates (any alert source)."""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List

from app.playbooks.services.scenario_templates.kit import TYPE_USER
from app.playbooks.services.scenario_templates.kit import any_tool
from app.playbooks.services.scenario_templates.kit import case
from app.playbooks.services.scenario_templates.kit import case_note
from app.playbooks.services.scenario_templates.kit import check
from app.playbooks.services.scenario_templates.kit import comment
from app.playbooks.services.scenario_templates.kit import edge
from app.playbooks.services.scenario_templates.kit import ent
from app.playbooks.services.scenario_templates.kit import extract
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
WAZUH_SOURCE = "Change the Search events block's source to this customer's Wazuh event source if it is named differently."
COMMUNICATION = (
    "Uses the Communication tool chosen in this customer's Shuffle; Validate names any input still to set (usually a "
    "channel or recipient)."
)


def _baseline() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        node("ac", "alert_comments"),
        present("has_ip", "ip"),
        vt("vt_ip", ent("ip")),
        octi("octi_ip", ent("ip")),
        intel("intel_ip", ent("ip")),
        present("has_hash", "hash"),
        vt("vt_hash", ent("hash")),
        present("has_domain", "domain"),
        vt("vt_domain", ent("domain")),
        octi("octi_domain", ent("domain")),
        fmt(
            "summary",
            "Baseline triage via a playbook. Alert: {{1}}. Severity: {{2}}. Source: {{3}}. Earlier comments: {{4}}. "
            "The indicator lookups are in the playbook run.",
            ref("ad", "alert_name"),
            ref("ad", "severity"),
            ref("ad", "source"),
            ref("ac", "count"),
        ),
        comment("note", ref("summary", "text")),
        node("status", "alert_status", {"status": "IN_PROGRESS"}),
    ]
    edges = [
        edge("has_ip", "vt_ip", "true"),
        edge("has_ip", "octi_ip", "true"),
        edge("has_ip", "intel_ip", "true"),
        edge("has_hash", "vt_hash", "true"),
        edge("has_domain", "vt_domain", "true"),
        edge("has_domain", "octi_domain", "true"),
        edge("summary", "note"),
        edge("note", "status"),
    ]
    return template(
        "alert-baseline-triage",
        "Baseline alert triage",
        "Use it as the first pass on any alert. It reads the alert and its earlier comments, checks whichever IP, file "
        "hash and domain the alert carries in VirusTotal, OpenCTI and SOCFortress threat intel, posts a one-line summary "
        "and marks the alert in progress. Nothing to pick before running.",
        scenario="general",
        kinds=["triage", "enrichment"],
        nodes=nodes,
        edges=edges,
    )


def _hash() -> Dict[str, Any]:
    nodes = [
        present("has_hash", "hash"),
        vt("vt", ent("hash")),
        octi("octi", ent("hash")),
        intel("intel", ent("hash")),
        check("flagged", ref("vt", MALICIOUS), "greater_than", "0"),
        fmt(
            "summary",
            "File hash {{1}} checked via a playbook. VirusTotal engines flagging it as malicious: {{2}}. OpenCTI score: {{3}}.",
            ent("hash"),
            ref("vt", MALICIOUS),
            ref("octi", "score"),
        ),
        comment("note", ref("summary", "text")),
        tag("tag", "malicious-hash"),
    ]
    edges = [
        edge("has_hash", "vt", "true"),
        edge("has_hash", "octi", "true"),
        edge("has_hash", "intel", "true"),
        edge("summary", "note"),
        edge("flagged", "tag", "true"),
    ]
    return template(
        "hash-triage",
        "File hash triage",
        "Use it on an alert that names a file hash. It checks the hash in VirusTotal, OpenCTI and SOCFortress threat "
        "intel and notes the verdict; when at least one VirusTotal engine flags it, it tags the alert malicious-hash. Tune "
        "the VirusTotal threshold in the Decision block.",
        scenario="general",
        kinds=["enrichment", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _domain_url() -> Dict[str, Any]:
    nodes = [
        present("has_domain", "domain"),
        vt("vt_domain", ent("domain")),
        octi("octi_domain", ent("domain")),
        intel("intel_domain", ent("domain")),
        fmt(
            "domain_summary",
            "Domain {{1}} checked via a playbook. VirusTotal engines flagging it as malicious: {{2}}. OpenCTI score: {{3}}.",
            ent("domain"),
            ref("vt_domain", MALICIOUS),
            ref("octi_domain", "score"),
        ),
        comment("domain_note", ref("domain_summary", "text")),
        present("has_url", "url"),
        # VirusTotal takes no URL (CoPilot's lookup refuses one): it gets the URL's domain, OpenCTI the whole URL. The
        # extractor takes the URL's host when it is a domain name (never an IP address), so the note names the one
        # VirusTotal was asked about (PB-12).
        extract("url_domain", ent("url"), "url_domain"),
        check("has_url_domain", ref("url_domain", "match"), "is_present"),
        vt("vt_url", ref("url_domain", "match")),
        octi("octi_url", ent("url")),
        fmt(
            "url_summary",
            "URL {{1}} checked via a playbook. VirusTotal engines flagging its domain {{2}} as malicious: {{3}}. OpenCTI " "score: {{4}}.",
            ent("url"),
            ref("url_domain", "match"),
            ref("vt_url", MALICIOUS),
            ref("octi_url", "score"),
        ),
        comment("url_note", ref("url_summary", "text")),
        # A URL that names no domain (an IP address as its host) is never sent to VirusTotal: it still gets its note,
        # with the OpenCTI score alone.
        check("no_url_domain", ref("url_domain", "match"), "is_empty"),
        fmt(
            "url_plain_summary",
            "URL {{1}} checked via a playbook. It names no domain to check in VirusTotal. OpenCTI score: {{2}}.",
            ent("url"),
            ref("octi_url", "score"),
        ),
        comment("url_plain_note", ref("url_plain_summary", "text")),
    ]
    edges = [
        edge("has_domain", "vt_domain", "true"),
        edge("has_domain", "octi_domain", "true"),
        edge("has_domain", "intel_domain", "true"),
        edge("domain_summary", "domain_note"),
        edge("has_url", "url_domain", "true"),
        edge("url_domain", "has_url_domain"),
        edge("has_url_domain", "vt_url", "true"),
        edge("has_url", "octi_url", "true"),
        edge("url_summary", "url_note"),
        edge("url_domain", "no_url_domain"),
        edge("no_url_domain", "url_plain_summary", "true"),
        edge("url_plain_summary", "url_plain_note"),
    ]
    return template(
        "domain-url-triage",
        "Domain and URL triage",
        "Use it on a web, proxy or email alert that names a domain or a URL. Each one the alert carries is checked (the "
        "domain in VirusTotal, OpenCTI and SOCFortress threat intel; the URL in OpenCTI and its domain in VirusTotal) and "
        "gets its own note with the verdict; one the alert doesn't carry is skipped. A URL with an IP address for a host "
        "names no domain, so it is checked in OpenCTI only. Nothing to pick before running.",
        scenario="general",
        kinds=["enrichment", "triage", "phishing"],
        nodes=nodes,
        edges=edges,
    )


def _ip_pivot() -> Dict[str, Any]:
    nodes = [
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        octi("octi", ent("ip")),
        intel("intel", ent("ip")),
        search("events", "Wazuh", "", "24h", phrase=ent("ip")),
        fmt(
            "summary",
            "IP {{1}} checked via a playbook. Events naming it in the searched event source in the last 24 hours: {{2}}. "
            "VirusTotal engines flagging it as malicious: {{3}}.",
            ent("ip"),
            ref("events", "total"),
            ref("vt", MALICIOUS),
        ),
        comment("note", ref("summary", "text")),
    ]
    edges = [
        edge("has_ip", "vt", "true"),
        edge("has_ip", "octi", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "events", "true"),
        edge("summary", "note"),
    ]
    return template(
        "ip-triage-event-pivot",
        "IP triage with an event pivot",
        "Use it on an alert that names an IP. It checks the IP in VirusTotal, OpenCTI and SOCFortress threat intel, "
        "searches the last 24 hours of events for it and notes how often it shows up (this alert's own event counts when "
        "it came from that event source) with the VirusTotal verdict. " + WAZUH_SOURCE,
        scenario="general",
        kinds=["enrichment", "triage", "pivot"],
        nodes=nodes,
        edges=edges,
    )


def _user() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        present("has_user", "user"),
        search("events", "Wazuh", "", "7d", phrase=ent("user")),
        fmt(
            "summary",
            "User {{1}} reviewed via a playbook for alert {{3}}. Events naming the user in the last 7 days: {{2}}.",
            ent("user"),
            ref("events", "total"),
            ref("ad", "alert_name"),
        ),
        comment("note", ref("summary", "text")),
        tag("tag", "user-reviewed"),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("summary", "note"),
        edge("note", "tag"),
    ]
    return template(
        "user-activity-triage",
        "User activity triage",
        "Use it when an alert is about an account. It searches the last 7 days of events for the user, notes how much "
        "activity there is and tags the alert user-reviewed. " + TYPE_USER + " Without one nothing runs. " + WAZUH_SOURCE,
        scenario="general",
        kinds=["triage", "identity", "pivot"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


def _host_deep_dive() -> Dict[str, Any]:
    nodes = [
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("vulns", "agent_vulnerabilities", severity="Critical"),
        host_block("sca", "agent_sca"),
        host_block("packages", "agent_packages", search=""),
        host_block("cases", "host_cases"),
        fmt(
            "summary",
            "Host {{1}} reviewed via a playbook. OS: {{2}}. Critical vulnerabilities: {{3}}. SCA policies: {{4}}. "
            "Packages: {{5}}. Earlier cases: {{6}}.",
            ent("host"),
            ref("info", "os"),
            ref("vulns", "count"),
            ref("sca", "count"),
            ref("packages", "total"),
            ref("cases", "count"),
        ),
        comment("note", ref("summary", "text")),
    ]
    edges = [
        edge("has_host", "info", "true"),
        edge("has_host", "vulns", "true"),
        edge("has_host", "sca", "true"),
        edge("has_host", "packages", "true"),
        edge("has_host", "cases", "true"),
        edge("summary", "note"),
    ]
    return template(
        "host-deep-dive",
        "Host deep-dive",
        "Use it when the host matters more than the alert. It reads the host's agent details, critical vulnerabilities, "
        "SCA policies, installed packages and earlier cases, and notes them in one summary. Nothing runs on the endpoint; "
        "nothing to pick before running.",
        scenario="general",
        kinds=["enrichment", "endpoint", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _false_positive() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("fp", "Close this alert as a false positive?", "Close as false positive", "Keep open")
    nodes = [
        node("ad", "alert_details"),
        node("ac", "alert_comments"),
        *gate_nodes,
        comment("note", "Closed as a false positive via a playbook, after an analyst confirmed it."),
        node("close", "alert_status", {"status": "CLOSED"}),
        tag("tag", "false-positive"),
    ]
    edges = [
        edge("ad", "fp_ask"),
        edge("ac", "fp_ask"),
        *gate_edges,
        edge("fp_go", "note", "true"),
        edge("note", "close"),
        edge("note", "tag"),
    ]
    return template(
        "false-positive-closure",
        "Close as a false positive",
        "Use it once you are sure the alert is benign. It reads the alert and its comments, asks you to confirm, and only "
        "then explains the closure in a comment, closes the alert and tags it false-positive. Choosing Keep open changes "
        "nothing.",
        scenario="general",
        kinds=["triage", "prompt", "action"],
        nodes=nodes,
        edges=edges,
    )


def _escalate() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        node("ac", "alert_comments"),
        fmt(
            "summary",
            "Escalated via a playbook. Alert: {{1}}. Severity: {{2}}. Source: {{3}}. Earlier comments: {{4}}.",
            ref("ad", "alert_name"),
            ref("ad", "severity"),
            ref("ad", "source"),
            ref("ac", "count"),
        ),
        case("case"),
        case_note("case_note", "case", ref("summary", "text")),
        node("status", "alert_status", {"status": "IN_PROGRESS"}),
        comment("note", "Escalated to a case via a playbook."),
    ]
    edges = [
        edge("summary", "case"),
        edge("case", "case_note"),
        edge("case_note", "status"),
        edge("status", "note"),
    ]
    return template(
        "escalate-to-case-with-summary",
        "Escalate to a case with a summary",
        "Use it when an alert needs a case. It opens a case from the alert, writes the alert's name, severity, source and "
        "comment count into the case, marks the alert in progress and notes the escalation. Nothing to pick before running.",
        scenario="general",
        kinds=["case", "action", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _assign() -> Dict[str, Any]:
    nodes = [
        node("assign", "alert_assign", {"assigned_to": ""}),
        node("status", "alert_status", {"status": "IN_PROGRESS"}),
        comment("note", "Picked up via a playbook: assigned and in progress."),
    ]
    edges = [edge("assign", "status"), edge("status", "note")]
    return template(
        "assign-and-acknowledge",
        "Assign to me and acknowledge",
        "Use it to take an alert. It assigns the alert to you (the analyst running the playbook), marks it in progress and "
        "notes it, which starts the SLA acknowledgement. Type a name in the Assign block to give it to someone else.",
        scenario="general",
        kinds=["triage", "action"],
        nodes=nodes,
        edges=edges,
    )


def _repeat_offender() -> Dict[str, Any]:
    nodes = [
        present("has_host", "host"),
        host_block("cases", "host_cases"),
        # PB-12: ``other_count`` leaves out the alert's own case (it is linked to the alert, or this run opened it).
        check("repeat", ref("cases", "other_count"), "greater_than", "0"),
        tag("tag", "repeat-offender"),
        fmt(
            "summary",
            "Host {{1}} has {{2}} earlier case(s); tagged repeat-offender via a playbook.",
            ent("host"),
            ref("cases", "other_count"),
        ),
        comment("note", ref("summary", "text")),
    ]
    edges = [
        edge("has_host", "cases", "true"),
        edge("repeat", "tag", "true"),
        edge("tag", "summary"),
        edge("summary", "note"),
    ]
    return template(
        "repeat-offender-check",
        "Repeat-offender host check",
        "Use it to spot a host that keeps coming back. It counts the host's earlier cases (never the case this alert is "
        "already in) and, when there is at least one, tags the alert repeat-offender and notes how many. Raise the threshold in the Decision block to tag only hosts "
        "with several cases.",
        scenario="general",
        kinds=["triage", "logic", "endpoint"],
        nodes=nodes,
        edges=edges,
    )


def _critical_vuln() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        # The CVE typed in the run inputs first, then the alert's name (a vulnerability alert names its CVE there).
        fmt("cve_text", "{{1}} {{2}}", ent("cve"), ref("ad", "alert_name"), blank=None),
        extract("cve_id", ref("cve_text", "text"), "cve"),
        check("has_cve", ref("cve_id", "match"), "is_present"),
        node("epss", "epss_cve", {"cve": ref("cve_id", "match")}),
        check("likely", ref("epss", "epss"), "greater_than", "0.1"),
        fmt(
            "cve_summary",
            "{{1}} has an EPSS score of {{2}}, above the 0.1 threshold this playbook uses. Case opened via a playbook.",
            ref("cve_id", "match"),
            ref("epss", "epss"),
        ),
        case("case"),
        case_note("case_note", "case", ref("cve_summary", "text")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("vulns", "agent_vulnerabilities", severity="Critical"),
        fmt(
            "host_summary",
            "Host {{1}} checked via a playbook. OS: {{2}}. Critical vulnerabilities: {{3}}.",
            ent("host"),
            ref("info", "os"),
            ref("vulns", "count"),
        ),
        comment("host_note", ref("host_summary", "text")),
    ]
    edges = [
        edge("has_cve", "epss", "true"),
        edge("likely", "cve_summary", "true"),
        edge("cve_summary", "case"),
        edge("case", "case_note"),
        edge("has_host", "info", "true"),
        edge("has_host", "vulns", "true"),
        edge("host_summary", "host_note"),
    ]
    return template(
        "critical-vulnerability-on-host",
        "Critical vulnerability on a host",
        "Use it on a vulnerability alert. It takes the CVE from the alert's name (or the CVE you type in the run inputs), "
        "reads its EPSS score and, above 0.1, opens a case with the score; it also notes the host's OS and its count of "
        "critical vulnerabilities. Tune the EPSS threshold in the Decision block.",
        scenario="general",
        kinds=["vulnerability", "enrichment", "case"],
        nodes=nodes,
        edges=edges,
    )


def _triage_notify() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        node("status", "alert_status", {"status": "IN_PROGRESS"}),
        tag("tag", "triaged"),
        fmt(
            "message",
            "CoPilot alert {{1}} (severity {{2}}, customer {{3}}) needs a look; it was triaged via a playbook.",
            ref("ad", "alert_name"),
            ref("ad", "severity"),
            ref("ad", "customer_code"),
        ),
        any_tool("notify", "shuffle_action_write", "Communication", "Send Message", ref("message", "text")),
    ]
    edges = [
        edge("status", "tag"),
        edge("tag", "notify"),
        edge("message", "notify"),
    ]
    return template(
        "triage-and-notify",
        "Triage, then notify the team",
        "Use it to hand an alert to the team. It marks the alert in progress, tags it triaged, then posts a message naming "
        "the alert, its severity and customer on the customer's communication tool. " + COMMUNICATION,
        scenario="general",
        kinds=["triage", "notification"],
        nodes=nodes,
        edges=edges,
    )


def _escalate_notify() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        case("case"),
        fmt(
            "message",
            "CoPilot escalated alert {{1}} (severity {{2}}, customer {{3}}) to a case via a playbook.",
            ref("ad", "alert_name"),
            ref("ad", "severity"),
            ref("ad", "customer_code"),
        ),
        any_tool("notify", "shuffle_action_write", "Communication", "Send Message", ref("message", "text")),
        case_note("case_note", "case", "Case opened via a playbook; the team was notified."),
        case_note("fail_note", "case", "Case opened via a playbook; the team could not be notified, so tell them yourself."),
    ]
    edges = [
        edge("case", "notify"),
        edge("message", "notify"),
        edge("notify", "case_note"),
        edge("notify", "fail_note", "failure"),
    ]
    return template(
        "escalate-and-notify",
        "Escalate to a case and notify the team",
        "Use it when an alert becomes a case the team must know about. It opens a case from the alert, posts a message "
        "naming the alert, its severity and customer on the customer's communication tool, then notes on the case whether "
        "the message went out. " + COMMUNICATION,
        scenario="general",
        kinds=["case", "notification", "action"],
        nodes=nodes,
        edges=edges,
    )


GENERAL: List[Dict[str, Any]] = [
    _baseline(),
    _hash(),
    _domain_url(),
    _ip_pivot(),
    _user(),
    _host_deep_dive(),
    _false_positive(),
    _escalate(),
    _assign(),
    _repeat_offender(),
    _critical_vuln(),
    _triage_notify(),
    _escalate_notify(),
]
