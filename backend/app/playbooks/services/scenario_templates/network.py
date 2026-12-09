"""PB-1: network starter templates (SonicWall / Fortinet firewalls, Suricata, the SOCFortress WAF, Darktrace, scans, and
PB-8's login failures on a switch, router or firewall reported by syslog).

An IP is blocked only through the network tool chosen in the customer's Shuffle (category Network), behind a prompt
and the approval gate, and only as an IPv4 address taken from the alert by an Extract block.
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
from app.playbooks.services.scenario_templates.kit import extract
from app.playbooks.services.scenario_templates.kit import fmt
from app.playbooks.services.scenario_templates.kit import gate
from app.playbooks.services.scenario_templates.kit import host_block
from app.playbooks.services.scenario_templates.kit import intel
from app.playbooks.services.scenario_templates.kit import node
from app.playbooks.services.scenario_templates.kit import octi
from app.playbooks.services.scenario_templates.kit import present
from app.playbooks.services.scenario_templates.kit import quarantine
from app.playbooks.services.scenario_templates.kit import ref
from app.playbooks.services.scenario_templates.kit import search
from app.playbooks.services.scenario_templates.kit import tag
from app.playbooks.services.scenario_templates.kit import template
from app.playbooks.services.scenario_templates.kit import vt

MALICIOUS = "last_analysis_stats.malicious"
NETWORK_TOOL = (
    "Uses the Network tool chosen in this customer's Shuffle; Validate names any input still to set. The block waits for " "an approval."
)


def _source(vendor: str) -> str:
    return f"Change the Search events block's source to this customer's {vendor} event source if it is named differently."


#: PB-3: SonicWall selects events by SonicOS event id (``m``), stable across firmware where the text is not: failed
#: user and administrator logins (the Administration dashboard's) and remote user logins through the VPN, WAN and SSL VPN
#: zones (the VPN dashboard's). The keyword clause is for Fortinet (``ssl-login-fail``, ``tunnel-up``).
VPN_FAILURES = "m:(30 OR 32 OR 33 OR 200) OR (vpn AND (fail OR failed OR denied OR invalid))"
#: PB-6: a successful login only in login words (no bare "connected" or "established", which every VPN keepalive and
#: session line carries), plus Fortinet's "SSL VPN tunnel up", its record of a successful SSL-VPN login.
VPN_SUCCESSES = (
    "m:(237 OR 238 OR 1080) OR (vpn AND ((tunnel AND up) OR ((login OR logon OR auth*) AND "
    "(success OR succeeded OR successful OR allowed))))"
)


def _firewall_c2() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("blk", "Block this IP on the firewall?", "Block IP", "Skip")
    nodes = [
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        octi("octi", ent("ip")),
        intel("intel", ent("ip")),
        search("events", "SonicWall", "", "24h", phrase=ent("ip")),
        check("flagged", ref("vt", MALICIOUS), "greater_than", "0"),
        extract("ipv4", ent("ip"), "external_ipv4"),
        check("has_ipv4", ref("ipv4", "match"), "is_present"),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "Network", "Block IP", ref("ipv4", "match")),
        comment("note", "Command-and-control IP blocked on the firewall via a playbook."),
    ]
    edges = [
        edge("has_ip", "vt", "true"),
        edge("has_ip", "octi", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "events", "true"),
        edge("has_ip", "ipv4", "true"),
        edge("ipv4", "has_ipv4"),
        edge("flagged", "blk_ask", "true"),
        edge("has_ipv4", "blk_ask", "true"),
        edge("events", "blk_ask"),
        *gate_edges,
        edge("blk_go", "block", "true"),
        edge("block", "note"),
    ]
    return template(
        "firewall-c2-block",
        "Firewall C2 or blocked traffic: block the IP",
        "Use it on a SonicWall or Fortinet alert about command-and-control or repeated blocked traffic. It checks the IP "
        "in VirusTotal, OpenCTI and SOCFortress threat intel, searches its last 24 hours of firewall events and, when "
        "VirusTotal flags it, asks whether to block it (only an external IPv4 address: a private, loopback, link-local or "
        "reserved one is never offered). " + NETWORK_TOOL + " " + _source("SonicWall (or Fortinet)"),
        scenario="network",
        vendors=["sonicwall", "fortinet"],
        kinds=["enrichment", "response", "containment", "prompt"],
        nodes=nodes,
        edges=edges,
    )


def _suricata() -> Dict[str, Any]:
    nodes = [
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        octi("octi", ent("ip")),
        intel("intel", ent("ip")),
        search("events", "Suricata", "", "24h", phrase=ent("ip")),
        fmt(
            "summary",
            "Suricata alert IP {{1}} checked via a playbook. IDS events naming it in the last 24 hours: {{2}}. VirusTotal "
            "engines flagging it as malicious: {{3}}. OpenCTI score: {{4}}.",
            ent("ip"),
            ref("events", "total"),
            ref("vt", MALICIOUS),
            ref("octi", "score"),
        ),
        comment("note", ref("summary", "text")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        tag("tag", "ids-triaged"),
    ]
    edges = [
        edge("has_ip", "vt", "true"),
        edge("has_ip", "octi", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "events", "true"),
        edge("summary", "note"),
        edge("note", "tag"),
        edge("has_host", "info", "true"),
    ]
    return template(
        "suricata-ids-triage",
        "Suricata IDS alert triage",
        "Use it on a Suricata signature hit. It checks the IP in VirusTotal, OpenCTI and SOCFortress threat intel, counts "
        "its last 24 hours of IDS events, reads the internal host's details when the alert names one, then notes the "
        "findings and tags the alert. It changes nothing on the network or the endpoint; it comments on and tags the "
        "alert. " + _source("Suricata"),
        scenario="network",
        vendors=["suricata"],
        kinds=["enrichment", "triage", "hunt"],
        nodes=nodes,
        edges=edges,
    )


def _waf() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("blk", "Block this attacking IP on the firewall?", "Block IP", "Skip")
    nodes = [
        node("ad", "alert_details"),
        tag("tag", "waf-attack"),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        intel("intel", ent("ip")),
        search("events", "WAF", "", "1h", phrase=ent("ip")),
        extract("ipv4", ent("ip"), "external_ipv4"),
        check("has_ipv4", ref("ipv4", "match"), "is_present"),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "Network", "Block IP", ref("ipv4", "match")),
        comment("note", "Attacking IP blocked on the firewall after a WAF alert, via a playbook."),
    ]
    edges = [
        edge("ad", "tag"),
        edge("has_ip", "vt", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "events", "true"),
        edge("has_ip", "ipv4", "true"),
        edge("ipv4", "has_ipv4"),
        # The question follows the search whatever it found (a source named differently is no reason not to ask).
        edge("events", "blk_ask"),
        edge("has_ipv4", "blk_ask", "true"),
        *gate_edges,
        edge("blk_go", "block", "true"),
        edge("block", "note"),
    ]
    return template(
        "waf-attack-block",
        "WAF attack or brute force: block the source",
        "Use it on a SOCFortress WAF BLOCKED or BRUTE FORCE alert. It tags the alert, checks the client IP in VirusTotal "
        "and SOCFortress threat intel, searches its last hour of WAF events, then asks whether to block it on the "
        "firewall tool (not at the WAF itself). Only an external IPv4 address is offered, never a private, loopback, "
        "link-local or reserved one, since the WAF's client IP can be the customer's own egress. " + NETWORK_TOOL + " " + _source("WAF"),
        scenario="network",
        vendors=["waf"],
        kinds=["enrichment", "response", "containment", "prompt"],
        nodes=nodes,
        edges=edges,
    )


def _port_scan() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("scan", "Quarantine this host? It is scanning the internal network.", "Quarantine", "Skip")
    done = "Host quarantined after an internal port scan, via a playbook."
    nodes = [
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("cases", "host_cases"),
        search("events", "Wazuh", "", "1h", phrase=ent("host")),
        *gate_nodes,
        quarantine("quarantine"),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_host", "info", "true"),
        edge("has_host", "cases", "true"),
        edge("has_host", "events", "true"),
        # The question follows the search whatever it found (a source named differently is no reason not to ask).
        edge("events", "scan_ask"),
        edge("info", "scan_ask"),
        *gate_edges,
        edge("scan_go", "quarantine", "true"),
        edge("quarantine", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "internal-port-scan",
        "Port scan from inside the network",
        "Use it on a port scan or host sweep from an internal host. It reads the host's details and earlier cases, "
        "searches its last hour of events, then asks whether to quarantine the host; once approved it also opens a case "
        "and documents it. Quarantine waits for an approval and runs as the approver; it needs the host enrolled in "
        "Velociraptor. " + _source("Wazuh"),
        scenario="network",
        kinds=["endpoint", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _darktrace() -> Dict[str, Any]:
    # An analyst decides, not the alert's severity: Darktrace alerts store none, so it always read as High.
    case_nodes, case_edges = gate(
        "case",
        "Open a case for this Darktrace model breach? Review the host, its earlier cases and the IP checks in the run first.",
        "Open case",
        "Skip",
    )
    nodes = [
        node("ad", "alert_details"),
        *case_nodes,
        fmt("summary", "Darktrace model breach {{1}}: case opened via a playbook after an analyst review.", ref("ad", "alert_name")),
        case("case"),
        case_note("case_note", "case", ref("summary", "text")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("cases", "host_cases"),
        search("events", "Darktrace", "", "24h", phrase=ent("host")),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        octi("octi", ent("ip")),
    ]
    edges = [
        # Asked from the alert alone, so an alert without a host is still asked about.
        edge("ad", "case_ask"),
        *case_edges,
        edge("case_go", "summary", "true"),
        edge("summary", "case"),
        edge("case", "case_note"),
        edge("has_host", "info", "true"),
        edge("has_host", "cases", "true"),
        edge("has_host", "events", "true"),
        edge("has_ip", "vt", "true"),
        edge("has_ip", "octi", "true"),
    ]
    return template(
        "darktrace-model-breach",
        "Darktrace model breach triage",
        "Use it on a Darktrace model breach. It reads the host's details and earlier cases, searches the host's last 24 "
        "hours of Darktrace events and checks the IP in VirusTotal and OpenCTI, then asks whether to open a case naming "
        "the model. " + _source("Darktrace"),
        scenario="network",
        vendors=["darktrace"],
        kinds=["enrichment", "triage", "case", "prompt"],
        nodes=nodes,
        edges=edges,
    )


def _vpn_auth_failures() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "blk",
        "Block this source IP on the firewall? Review the VPN login failures, any successful login from it and the IP checks "
        "in the run first.",
        "Block IP",
        "Skip",
    )
    case_nodes, case_edges = gate(
        "case",
        "Open a case for this source? Events matching a successful VPN login from it came with failed logins in the last "
        "24 hours; confirm the account in the run first.",
        "Open case",
        "Skip",
    )
    nodes = [
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        intel("intel", ent("ip")),
        octi("octi", ent("ip")),
        search("events", "SonicWall", VPN_FAILURES, "24h", phrase=ent("ip")),
        search("success", "SonicWall", VPN_SUCCESSES, "24h", phrase=ent("ip")),
        fmt(
            "summary",
            "VPN source {{1}} checked via a playbook. Failed login events naming it in the last 24 hours: {{2}}. "
            "Events matching a successful VPN login: {{3}}. VirusTotal engines flagging it as malicious: {{4}}. OpenCTI score: {{5}}.",
            ent("ip"),
            ref("events", "total"),
            ref("success", "total"),
            ref("vt", MALICIOUS),
            ref("octi", "score"),
        ),
        comment("note", ref("summary", "text")),
        check("got_in", ref("success", "total"), "greater_than", "0"),
        check("had_failures", ref("events", "total"), "greater_than", "0"),
        fmt(
            "success_text",
            "Events matching a successful VPN login from {{1}} and {{2}} failed login events from it in the last 24 hours, "
            "found via a playbook. Successful login events naming it: {{3}}. Check their order and confirm the account that "
            "logged in.",
            ent("ip"),
            ref("events", "total"),
            ref("success", "total"),
        ),
        *case_nodes,
        case("case"),
        case_note("case_note", "case", ref("success_text", "text")),
        extract("ipv4", ent("ip"), "external_ipv4"),
        check("has_ipv4", ref("ipv4", "match"), "is_present"),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "Network", "Block IP", ref("ipv4", "match")),
        comment("blocked", "VPN login-failure source blocked on the firewall via a playbook."),
    ]
    edges = [
        edge("has_ip", "vt", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "octi", "true"),
        edge("has_ip", "events", "true"),
        edge("has_ip", "success", "true"),
        edge("has_ip", "ipv4", "true"),
        edge("summary", "note"),
        # Both: a successful login and failed ones from the source; then a person decides on the case.
        edge("got_in", "success_text", "true"),
        edge("had_failures", "success_text", "true"),
        edge("success_text", "case_ask"),
        *case_edges,
        edge("case_go", "case", "true"),
        edge("case", "case_note"),
        edge("ipv4", "has_ipv4"),
        # Not gated on VirusTotal: spraying sources are often unknown to it. The question follows both searches whatever
        # they found (a source named differently is no reason not to ask), so the successful-login count is in first.
        edge("events", "blk_ask"),
        edge("success", "blk_ask"),
        edge("has_ipv4", "blk_ask", "true"),
        *gate_edges,
        edge("blk_go", "block", "true"),
        edge("block", "blocked"),
    ]
    return template(
        "firewall-vpn-auth-failures",
        "SonicWall or Fortinet SSL-VPN login failures or spraying",
        "Use it on a SonicWall or Fortinet SSL-VPN login failure, brute force or password spraying alert. It checks the "
        "source IP in VirusTotal, SOCFortress threat intel and OpenCTI, searches its last 24 hours of failed logins and of "
        "successful VPN logins (SonicWall by event id, Fortinet by keyword) and notes them, then asks whether to block it "
        "on the firewall, whatever VirusTotal says (spraying sources are often unknown to it). Only an external IPv4 "
        "address is offered, never a private, loopback, link-local or reserved one. When events also match a successful "
        "VPN login from the source together with failed ones in those 24 hours, it asks whether to open a case and "
        "documents it: confirm that account and reset its password in the identity provider yourself (this template "
        "changes no account). "
        + NETWORK_TOOL
        + " Change both Search events blocks' source (failed and successful logins) to this customer's SonicWall or "
        "Fortinet event source if it is named differently.",
        scenario="network",
        vendors=["sonicwall", "fortinet"],
        kinds=["enrichment", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _network_device_auth_failures() -> Dict[str, Any]:
    """PB-8: a switch, router or firewall's syslog login failures (``DELL SWITCHES - MULTIPLE AUTH FAILURES: <ip>``). The
    IP comes from the alert's title or its event data; the alert's asset is the server that received the syslog."""
    gate_nodes, gate_edges = gate(
        "blk",
        "Block this source IP on the firewall? It is the address the alert names, which may be the device itself rather than "
        "the client that failed to log in: review the login failures and the IP checks in the run first.",
        "Block IP",
        "Skip",
    )
    nodes = [
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        intel("intel", ent("ip")),
        search("events", "Syslog", "", "24h", phrase=ent("ip")),
        fmt(
            "summary",
            "Login failures on a network device checked via a playbook; the alert names {{1}}. Events naming it in the last "
            "24 hours: {{2}}. VirusTotal engines flagging it as malicious: {{3}}.",
            ent("ip"),
            ref("events", "total"),
            ref("vt", MALICIOUS),
        ),
        comment("note", ref("summary", "text")),
        extract("ipv4", ent("ip"), "external_ipv4"),
        check("has_ipv4", ref("ipv4", "match"), "is_present"),
        # An IPv4 address that is not external is the customer's own: no block, a pointer to the device's own logs.
        extract("anyv4", ent("ip"), "ipv4"),
        check("is_v4", ref("anyv4", "match"), "is_present"),
        comment(
            "internal_note",
            "The address this alert names is internal (it may be the device itself or the client that failed to log in), so "
            "it was not offered for a firewall block (noted via a playbook). Check the device's AAA, TACACS+ or RADIUS logs "
            "for the accounts tried and the client behind the failed logins.",
        ),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "Network", "Block IP", ref("ipv4", "match")),
        comment("blocked", "Network device login-failure source blocked on the firewall via a playbook."),
    ]
    edges = [
        edge("has_ip", "vt", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "events", "true"),
        edge("has_ip", "ipv4", "true"),
        edge("has_ip", "anyv4", "true"),
        edge("summary", "note"),
        edge("ipv4", "has_ipv4"),
        edge("anyv4", "is_v4"),
        # Both: an IPv4 address (is_v4) that is not external (has_ipv4 false).
        edge("has_ipv4", "internal_note", "false"),
        edge("is_v4", "internal_note", "true"),
        # Not gated on VirusTotal: brute-force sources are often unknown to it. The question follows the search whatever it
        # found (a source named differently is no reason not to ask).
        edge("events", "blk_ask"),
        edge("has_ipv4", "blk_ask", "true"),
        *gate_edges,
        edge("blk_go", "block", "true"),
        edge("block", "blocked"),
    ]
    return template(
        "network-device-auth-failures",
        "Network device login failures or brute force (switch, firewall, router)",
        "Use it on a login-failure or brute-force alert from a switch, firewall or router (syslog). It checks the source IP "
        "in VirusTotal and SOCFortress threat intel, searches its last 24 hours of events in the Syslog event source and "
        "notes them, then asks whether to block it on the firewall, whatever VirusTotal says (brute-force sources are often "
        "unknown to it). The IP is the one the alert names (its title or event data): on an aggregated alert it may be the "
        "device's own address rather than the client's. Only an external IPv4 address is offered, never a private, loopback, "
        "link-local or reserved one; an IPv6 address is checked and searched but never offered for a block. When the "
        "address is an internal IPv4 one it says so and points to the device's AAA, TACACS+ or RADIUS logs. "
        + NETWORK_TOOL
        + " "
        + _source("syslog"),
        scenario="network",
        kinds=["enrichment", "response", "containment", "prompt"],
        nodes=nodes,
        edges=edges,
    )


NETWORK: List[Dict[str, Any]] = [
    _firewall_c2(),
    _suricata(),
    _waf(),
    _port_scan(),
    _darktrace(),
    _vpn_auth_failures(),
    _network_device_auth_failures(),
]
