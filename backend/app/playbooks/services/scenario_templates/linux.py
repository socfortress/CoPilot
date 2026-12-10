"""PB-1: Linux endpoint starter templates (Wazuh alerts, Velociraptor collections on a Linux host).

PB-9: a Wazuh file integrity (syscheck) change and a Wazuh rootcheck finding (rootkit, hidden process, trojaned binary).
"""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List

from app.playbooks.services.scenario_templates.kit import WAZUH_FIM_EVENTS
from app.playbooks.services.scenario_templates.kit import any_tool
from app.playbooks.services.scenario_templates.kit import case
from app.playbooks.services.scenario_templates.kit import case_note
from app.playbooks.services.scenario_templates.kit import check
from app.playbooks.services.scenario_templates.kit import collect
from app.playbooks.services.scenario_templates.kit import comment
from app.playbooks.services.scenario_templates.kit import edge
from app.playbooks.services.scenario_templates.kit import ent
from app.playbooks.services.scenario_templates.kit import extract
from app.playbooks.services.scenario_templates.kit import fmt
from app.playbooks.services.scenario_templates.kit import gate
from app.playbooks.services.scenario_templates.kit import host_block
from app.playbooks.services.scenario_templates.kit import intel
from app.playbooks.services.scenario_templates.kit import present
from app.playbooks.services.scenario_templates.kit import quarantine
from app.playbooks.services.scenario_templates.kit import ref
from app.playbooks.services.scenario_templates.kit import search
from app.playbooks.services.scenario_templates.kit import tag
from app.playbooks.services.scenario_templates.kit import template
from app.playbooks.services.scenario_templates.kit import vt

MALICIOUS = "last_analysis_stats.malicious"
WAZUH_SOURCE = "Change the Search events block's source to this customer's Wazuh event source if it is named differently."
LINUX_ONLY = "The collections are Linux artifacts: use it on a Linux host."
#: The log lines a cron or systemd persistence change leaves (Go RE2, as Velociraptor reads it): a crontab edited, a unit
#: enabled, or sudo running crontab or systemctl enable / daemon-reload. Routine unit starts and cron runs don't match.
#: No backslash: written when a playbook collection's parameter values were VQL-unescaped on the way to Velociraptor,
#: which turned ``crontab\[\d+\]`` into ``crontab[d+]`` (found 2026-12-07). Since PB-12 a value is sent exactly as
#: written (``literal_values``), so a backslash would now arrive as typed; the backslash-free form reads the same either
#: way. ``[0-9]``/``[^ ]`` stand for ``\d``/``\S``, and ``.`` for the literal brackets and parentheses around the pid and user.
CRON_SYSTEMD_CHANGES = (
    "(?i)(crontab.[0-9]+.: .[^ )]+. (REPLACE|BEGIN EDIT|END EDIT|DELETE)|Created symlink .*systemd"
    "|COMMAND=[^ ]*(crontab|systemctl (enable|daemon-reload)))"
)
#: PB-9: the log lines that say who changed a watched file: auditd records carrying Wazuh's who-data key (``wazuh_fim``)
#: and sudo command lines. No backslash and no quote (written when collection values were VQL-unescaped; see above).
FIM_AUDIT_LINES = "(?i)(key=.?wazuh_fim|sudo:.{0,200}COMMAND=)"
#: PB-9: Wazuh's rootcheck events (``rule_groups`` is a keyword holding the rule's group list). No double quote and no
#: brace (the pack's rule for an event search query).
WAZUH_ROOTCHECK_EVENTS = "rule_groups:*rootcheck*"


def _ssh_brute_force() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("blk", "Block the attacking IP on the firewall?", "Block IP", "Skip")
    nodes = [
        present("has_host", "host"),
        collect("ssh_logins", "Linux.Syslog.SSHLogin"),
        collect("last_logins", "Linux.Sys.LastUserLogin"),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        intel("intel", ent("ip")),
        search("events", "Wazuh", "", "24h", phrase=ent("ip")),
        # Did the attacker get in? sshd's "Accepted password/publickey" lines naming the source IP.
        search("accepted", "Wazuh", "sshd AND Accepted", "24h", phrase=ent("ip")),
        check("got_in", ref("accepted", "total"), "greater_than", "0"),
        fmt(
            "success_text",
            "Successful SSH login from {{1}} after a brute force, via a playbook. Accepted logins in the last 24 hours: {{2}}.",
            ent("ip"),
            ref("accepted", "total"),
        ),
        tag("success_tag", "ssh-bruteforce-success"),
        case("case"),
        case_note("case_note", "case", ref("success_text", "text")),
        extract("ipv4", ent("ip"), "external_ipv4"),
        check("has_ipv4", ref("ipv4", "match"), "is_present"),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "Network", "Block IP", ref("ipv4", "match")),
        comment("note", "SSH brute-force source blocked on the firewall via a playbook."),
    ]
    edges = [
        edge("has_host", "ssh_logins", "true"),
        edge("has_host", "last_logins", "true"),
        edge("has_ip", "vt", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "events", "true"),
        edge("has_ip", "accepted", "true"),
        edge("got_in", "success_tag", "true"),
        edge("success_tag", "case"),
        edge("case", "case_note"),
        edge("has_ip", "ipv4", "true"),
        edge("ipv4", "has_ipv4"),
        # The question follows the searches whatever they found (a source named differently is no reason not to ask).
        edge("events", "blk_ask"),
        edge("accepted", "blk_ask"),
        edge("has_ipv4", "blk_ask", "true"),
        *gate_edges,
        edge("blk_go", "block", "true"),
        edge("block", "note"),
    ]
    return template(
        "linux-ssh-brute-force",
        "SSH brute force on a Linux host",
        "Use it on an SSH brute-force or many-failed-logins alert. It collects the host's SSH logins and last user "
        "logins, checks the source IP in VirusTotal and SOCFortress threat intel, searches its last 24 hours of events, "
        "then asks whether to block it on the firewall (only an external IPv4 address: a private, loopback, link-local or "
        "reserved one is never offered). When the events show an accepted SSH login from that IP in the last 24 hours, it "
        "tags the alert ssh-bruteforce-success and opens a case documenting it. Uses the Network tool chosen in this "
        "customer's Shuffle; Validate names any input still to set. The block waits for an approval. " + LINUX_ONLY + " " + WAZUH_SOURCE,
        scenario="linux",
        kinds=["endpoint", "enrichment", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _reverse_shell() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("rs", "Quarantine this host? It may be running a reverse shell.", "Quarantine", "Skip")
    done = "Host quarantined on a suspected reverse shell, via a playbook."
    collects = [
        collect("processes", "Linux.Sys.Pslist"),
        collect("connections", "Linux.Network.NetstatEnriched"),
        collect("history", "Linux.Sys.BashHistory"),
    ]
    nodes = [
        present("has_host", "host"),
        *collects,
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        *gate_nodes,
        quarantine("quarantine"),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        *[edge("has_host", c["id"], "true") for c in collects],
        *[edge(c["id"], "rs_ask") for c in collects],
        edge("has_ip", "vt", "true"),
        *gate_edges,
        edge("rs_go", "quarantine", "true"),
        edge("quarantine", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "linux-reverse-shell",
        "Suspicious process or reverse shell on a Linux host",
        "Use it on a reverse shell, unexpected interpreter or suspicious outbound process alert. It collects the host's "
        "processes, connections with their processes and the bash history, checks the remote IP in VirusTotal, then asks "
        "whether to quarantine the host; once approved it also opens a case and documents it. Quarantine waits for an "
        "approval and runs as the approver. " + LINUX_ONLY,
        scenario="linux",
        kinds=["endpoint", "hunt", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _persistence() -> Dict[str, Any]:
    collects = [
        collect("users", "Linux.Sys.Users"),
        collect("interactive", "Linux.Users.InteractiveUsers"),
        collect("suid", "Linux.Sys.SUID"),
        collect("immutable", "Linux.Forensics.ImmutableFiles"),
        collect("cron_systemd", "Linux.Sys.LogHunter", SearchRegex=CRON_SYSTEMD_CHANGES),
    ]
    nodes = [
        present("has_host", "host"),
        *collects,
        comment(
            "note",
            "Linux persistence review via a playbook: collections of the users, interactive users, SUID files, immutable "
            "files and crontab or systemd change log lines were requested; each one's result, or why it failed, is in the "
            "playbook run.",
        ),
        tag("tag", "persistence-reviewed"),
    ]
    edges = [edge("has_host", c["id"], "true") for c in collects] + [edge(c["id"], "note") for c in collects] + [edge("note", "tag")]
    return template(
        "linux-persistence-review",
        "Linux persistence review (cron, systemd, accounts)",
        "Use it on an alert about a new cron job, systemd unit, user or SUID file. It collects the host's users, "
        "interactive users, SUID and immutable files, and searches its logs for persistence changes: crontab edits, "
        'systemd units enabled ("Created symlink") and sudo commands running crontab or systemctl enable or '
        "daemon-reload. It changes nothing on the endpoint (the collections only read); it comments on and tags the "
        "alert. No cron or systemd artifact is on the analyst artifact list, so the log search stands in for one. " + LINUX_ONLY,
        scenario="linux",
        kinds=["endpoint", "hunt", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _host_triage() -> Dict[str, Any]:
    nodes = [
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("vulns", "agent_vulnerabilities", severity="Critical"),
        host_block("packages", "agent_packages", search=""),
        host_block("cases", "host_cases"),
        collect("processes", "Linux.Sys.Pslist"),
        collect("netstat", "Linux.Network.Netstat"),
        fmt(
            "summary",
            "Linux host {{1}} triaged via a playbook. OS: {{2}}. Critical vulnerabilities: {{3}}. Packages: {{4}}. Earlier "
            "cases: {{5}}. Process and connection collections were requested; their results are in the playbook run.",
            ent("host"),
            ref("info", "os"),
            ref("vulns", "count"),
            ref("packages", "total"),
            ref("cases", "count"),
        ),
        comment("note", ref("summary", "text")),
    ]
    edges = [
        edge("has_host", "info", "true"),
        edge("has_host", "vulns", "true"),
        edge("has_host", "packages", "true"),
        edge("has_host", "cases", "true"),
        edge("has_host", "processes", "true"),
        edge("has_host", "netstat", "true"),
        edge("processes", "summary"),
        edge("netstat", "summary"),
        edge("summary", "note"),
    ]
    return template(
        "linux-host-triage",
        "Linux host triage",
        "Use it as the first pass on any alert from a Linux server. It reads the host's agent details, critical "
        "vulnerabilities, packages and earlier cases, collects its live processes and connections, and notes a summary. "
        "It changes nothing on the endpoint (the collections only read); it only comments on the alert. " + LINUX_ONLY,
        scenario="linux",
        kinds=["endpoint", "enrichment", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _fim_change() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "iso",
        "Quarantine this host? Review the file integrity events, the process list, the bash history and the audit and sudo "
        "log lines in the run first.",
        "Quarantine",
        "Skip",
    )
    done = "Host quarantined after a file integrity change review, via a playbook."
    collects = [
        collect("processes", "Linux.Sys.Pslist"),
        collect("history", "Linux.Sys.BashHistory"),
        collect("audit", "Linux.Sys.LogHunter", SearchRegex=FIM_AUDIT_LINES),
    ]
    nodes = [
        present("has_host", "host"),
        host_block("info", "agent_info"),
        search("events", "Wazuh", WAZUH_FIM_EVENTS, "24h", phrase=ent("host")),
        *collects,
        fmt(
            "summary",
            "File integrity change on {{1}} reviewed via a playbook. OS: {{2}}. File integrity (syscheck) events naming the "
            "host in the last 24 hours: {{3}}. The process list, bash history and audit and sudo log lines are in the "
            "playbook run.",
            ent("host"),
            ref("info", "os"),
            ref("events", "total"),
        ),
        comment("review_note", ref("summary", "text")),
        *gate_nodes,
        quarantine("quarantine"),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    reads = ["info", "events"] + [c["id"] for c in collects]
    edges = [
        *[edge("has_host", r, "true") for r in reads],
        *[edge(c["id"], "summary") for c in collects],
        edge("summary", "review_note"),
        # The question follows the reads whatever they found (a source named differently is no reason not to ask).
        *[edge(r, "iso_ask") for r in reads],
        *gate_edges,
        edge("iso_go", "quarantine", "true"),
        edge("quarantine", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "wazuh-fim-change-triage-linux",
        "Wazuh file integrity (FIM) change on a Linux host",
        "Use it on a Wazuh file integrity (syscheck) alert on a Linux host: an integrity checksum changed, or a file added "
        "or deleted. It reads the host's details, searches its last 24 hours of syscheck events, collects the process "
        "list, the bash history and the log lines that say who changed a file (auditd records with Wazuh's who-data key, "
        "and sudo commands), notes the review, then asks whether to quarantine the host; once approved it also opens a "
        "case and documents it. The audit lines need Wazuh who-data (auditd) on the watched paths: without it that "
        "collection finds only sudo commands. Quarantine asks you first, then waits for an approval and runs as the "
        "approver. " + LINUX_ONLY + " " + WAZUH_SOURCE,
        scenario="linux",
        kinds=["endpoint", "hunt", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _rootcheck() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "esc",
        "Escalate this rootcheck finding to a case? Review the packages, process list, kernel modules and rootcheck events "
        "in the run first.",
        "Escalate",
        "Benign",
    )
    collects = [
        collect("processes", "Linux.Sys.Pslist"),
        collect("modules", "Linux.Proc.Modules"),
    ]
    nodes = [
        present("has_host", "host"),
        host_block("info", "agent_info"),
        host_block("packages", "agent_packages", search=""),
        *collects,
        search("events", "Wazuh", WAZUH_ROOTCHECK_EVENTS, "24h", phrase=ent("host")),
        fmt(
            "summary",
            "Rootcheck review on {{1}} via a playbook. OS: {{2}}. Installed packages: {{3}}. Rootcheck events naming the "
            "host in the last 24 hours: {{4}}. The process and kernel module lists are in the playbook run.",
            ent("host"),
            ref("info", "os"),
            ref("packages", "total"),
            ref("events", "total"),
        ),
        comment("note", ref("summary", "text")),
        *gate_nodes,
        case("case"),
        case_note(
            "case_note",
            "case",
            "Rootcheck finding escalated to a case via a playbook; the packages, process list, kernel modules and rootcheck "
            "events are in the playbook run.",
        ),
        # The benign path runs only on that exact answer: an expired or unexpected answer runs nothing.
        check("benign_go", ref("esc_ask", "answer"), "equals", "Benign"),
        tag("benign_tag", "rootcheck-benign"),
        comment("benign_note", "Rootcheck finding reviewed and judged benign via a playbook."),
    ]
    reads = ["info", "packages"] + [c["id"] for c in collects] + ["events"]
    edges = [
        *[edge("has_host", r, "true") for r in reads],
        *[edge(c["id"], "summary") for c in collects],
        edge("summary", "note"),
        # The question follows the reads whatever they found (a source named differently is no reason not to ask).
        *[edge(r, "esc_ask") for r in reads],
        *gate_edges,
        edge("esc_go", "case", "true"),
        edge("case", "case_note"),
        edge("esc_ask", "benign_go"),
        edge("benign_go", "benign_tag", "true"),
        edge("benign_tag", "benign_note"),
    ]
    return template(
        "linux-rootcheck-anomaly",
        "Linux rootcheck: rootkit, hidden process or trojaned binary",
        "Use it on a Wazuh rootcheck alert on a Linux host: a possible rootkit, a hidden process or port, or a trojaned "
        "system binary. It reads the host's details and installed packages, collects the process list and the loaded "
        "kernel modules, searches its last 24 hours of rootcheck events, notes the review, then asks whether to escalate. "
        "Escalate opens a case and documents it; Benign tags the alert rootcheck-benign and notes it. Nothing on the "
        "endpoint changes (the collections only read). " + LINUX_ONLY + " " + WAZUH_SOURCE,
        scenario="linux",
        kinds=["endpoint", "hunt", "triage", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


LINUX: List[Dict[str, Any]] = [
    _ssh_brute_force(),
    _reverse_shell(),
    _persistence(),
    _host_triage(),
    _fim_change(),
    _rootcheck(),
]
