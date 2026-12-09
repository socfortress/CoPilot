"""PB-1: Windows endpoint starter templates (Wazuh / Sysmon alerts, Velociraptor collections on a Windows host)."""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List
from typing import Tuple

from app.playbooks.services.scenario_templates.edr import EDR_TOOL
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
from app.playbooks.services.scenario_templates.kit import node
from app.playbooks.services.scenario_templates.kit import octi
from app.playbooks.services.scenario_templates.kit import present
from app.playbooks.services.scenario_templates.kit import quarantine
from app.playbooks.services.scenario_templates.kit import ref
from app.playbooks.services.scenario_templates.kit import search
from app.playbooks.services.scenario_templates.kit import tag
from app.playbooks.services.scenario_templates.kit import template
from app.playbooks.services.scenario_templates.kit import vt
from app.playbooks.services.scenario_templates.network import NETWORK_TOOL

MALICIOUS = "last_analysis_stats.malicious"
WAZUH_SOURCE = "Change the Search events block's source to this customer's Wazuh event source if it is named differently."
#: PB-3: for the brute-force template, with three Wazuh searches; a block left on a source that doesn't exist reads
#: "not available".
WAZUH_SOURCES = "Change all three Search events blocks' source to this customer's Wazuh event source if it is named differently."
WINDOWS_ONLY = "The collections are Windows artifacts: use it on a Windows host."
APPROVAL = "Quarantine asks you first, then waits for an approval and runs as the approver."


def _image_clause(names: Tuple[str, ...]) -> str:
    """PB-6: a Sysmon image path ending in one of ``names`` (``*\\\\certutil.exe``: query_string's escaped backslash, so
    ``certutil.exe`` alone or ``notcertutil.exe`` never matches). The field is a keyword and its wildcards match case,
    so each name is written in the binary's usual on-disk case and again in lower case (how it is usually typed)."""
    return "data_win_eventdata_image:(" + " OR ".join("*\\\\" + n for n in with_lower(names)) + ")"


def with_lower(names: Tuple[str, ...]) -> Tuple[str, ...]:
    """PB-6: ``names`` and their lower-case forms, each once, in order."""
    out: List[str] = []
    for name in names:
        for form in (name, name.lower()):
            if form not in out:
                out.append(form)
    return tuple(out)


#: PB-6: the living-off-the-land binaries the event search counts, by Sysmon image path...
LOLBIN_IMAGES = (
    "certutil.exe",
    "mshta.exe",
    "regsvr32.exe",
    "wmic.exe",
    "WMIC.exe",
    "bitsadmin.exe",
    "MSBuild.exe",
    "InstallUtil.exe",
    "cscript.exe",
    "wscript.exe",
)
#: ...and by the PE header's original file name, which keeps its name and case when the binary is renamed.
LOLBIN_ORIGINAL = (
    "CertUtil.exe",
    "MSHTA.EXE",
    "REGSVR32.EXE",
    "wmic.exe",
    "bitsadmin.exe",
    "MSBuild.exe",
    "InstallUtil.exe",
    "cscript.exe",
    "wscript.exe",
)
#: PB-6: the LOLBin event search. rundll32 runs all day on every host, so it counts only with a script, URL or
#: user-folder argument. No double quote and no brace (the pack's rule for an event search query). The command line is
#: a keyword too: each argument word in its usual and its other common case.
LOLBIN_EVENTS = (
    _image_clause(LOLBIN_IMAGES)
    + " OR data_win_eventdata_originalFileName:("
    + " OR ".join(LOLBIN_ORIGINAL)
    + ") OR (data_win_eventdata_image:*\\\\rundll32.exe AND data_win_eventdata_commandLine:"
    + "(*javascript* OR *JavaScript* OR *http* OR *HTTP* OR *\\\\AppData\\\\* OR *\\\\appdata\\\\* OR *\\\\Temp\\\\* OR "
    "*\\\\temp\\\\*))"
)
#: PB-3/PB-6: the binaries a living-off-the-land review lists in the process list (Velociraptor's ProcessRegex),
#: anchored to the whole executable name. ``[.]`` matches the dot without a backslash (PB-12: a playbook collection's
#: parameter values are now sent as written, ``literal_values``, so ``\.`` would match it too).
LOLBINS = (
    "(?i)^(certutil|mshta|rundll32|regsvr32|wmic|bitsadmin|msbuild|installutil|cscript|wscript|regasm|regsvcs|msiexec|"
    "cmstp|odbcconf|mavinject|forfiles|pcalua|hh|certreq|esentutl|msdt|curl|finger)[.]exe$"
)
#: PB-3/PB-6: remote access tools by process name (the process list's ProcessRegex): common RMM and remote control
#: tools' real executables (Splashtop SRService, ConnectWise Automate LTSVC, Atera AteraAgent, ...); a tool missing
#: here still shows in the programs, services and signers collections.
RMM_TOOLS = (
    "(?i)anydesk|teamviewer|screenconnect|ateraagent|ltsvc|lttray|splashtop|srservice|srmanager|sragent|rustdesk|logmein|"
    "lmiguardian|gotoassist|g2ax|bomgar|remoteutilities|rutserv|rfusclient|netsupport|client32|simplehelp|simpleservice|"
    "meshagent|tacticalrmm|zohoassist|za_connect|zohours|dwagent|dwrcs|aa_v3|rserver3|ninjarmm|agentmon|basupsrvc|"
    "supremo|quickassist|remoting_host|tightvnc|ultravnc|winvnc|tvnserver|vncserver|ngrok|cloudflared|tailscale"
)
#: PB-6: the same tools' executables for the event search, by Sysmon image path (each also in lower case). Every one
#: matches RMM_TOOLS; RMM_TOOLS words with no image here are vendor names whose processes another word names.
RMM_IMAGES = (
    "AnyDesk.exe",
    "TeamViewer.exe",
    "TeamViewer_Service.exe",
    "ScreenConnect.*",
    "AteraAgent.exe",
    "SRService.exe",
    "SRManager.exe",
    "SRAgent.exe",
    "RustDesk.exe",
    "LogMeIn.exe",
    "LMIGuardianSvc.exe",
    "rutserv.exe",
    "rfusclient.exe",
    "client32.exe",
    "SimpleService.exe",
    "MeshAgent.exe",
    "tacticalrmm.exe",
    "ZA_Connect.exe",
    "ZohoURS.exe",
    "dwagent.exe",
    "LTSVC.exe",
    "LTTray.exe",
    "AA_v3.exe",
    "rserver3.exe",
    "DWRCS.EXE",
    "NinjaRMMAgent.exe",
    "AgentMon.exe",
    "BASupSrvc.exe",
    "Supremo*.exe",
    "QuickAssist.exe",
    "GoToAssist*.exe",
    "g2ax_*.exe",
    "bomgar-*.exe",
    "remoting_host.exe",
    "vncserver.exe",
    "winvnc.exe",
    "tvnserver.exe",
    "ngrok.exe",
    "cloudflared.exe",
    "tailscaled.exe",
)
RMM_EVENTS = _image_clause(RMM_IMAGES)
#: PB-6: one event log file per Evtx collection (EvtxGlob), so a collection never parses every log on the host.
#: Forward slashes, which Windows reads as backslashes (PB-12: a playbook collection's parameter values are now sent as
#: written, ``literal_values``, so backslashes would work too).
EVTX_LOGS = "%SystemRoot%/System32/winevt/Logs/"
SECURITY_EVTX = EVTX_LOGS + "Security.evtx"
SYSTEM_EVTX = EVTX_LOGS + "System.evtx"
DEFENDER_EVTX = EVTX_LOGS + "Microsoft-Windows-Windows Defender%4Operational.evtx"
#: PB-9: Sysmon's operational log, for the file integrity template.
SYSMON_EVTX = EVTX_LOGS + "Microsoft-Windows-Sysmon%4Operational.evtx"
#: PB-9: Sysmon file events that say which process wrote or removed a file: created (11), deleted and archived (23),
#: deletion detected (26).
FIM_SYSMON_IDS = "^(11|23|26)$"
#: PB-9: Security object access events Wazuh's who-data (a SACL on the watched paths) leaves: a handle requested (4656),
#: an object deleted (4660), an object accessed (4663). Each names the account and the process.
FIM_OBJECT_ACCESS_IDS = "^(4656|4660|4663)$"
#: PB-3: failed logon (4625), lockout (4740), Kerberos pre-authentication failure (4771) and NTLM validation (4776), for
#: the collection, where the analyst reads each row (4776 is logged for successful validations too).
LOGON_FAILURE_IDS = "^(4625|4740|4771|4776)$"
#: PB-3: the searches count failures and lockouts only, by Wazuh's event id field (4776 left out: it counts successes).
LOGON_FAILURES = "data_win_system_eventID:(4625 OR 4740 OR 4771)"
#: PB-6: successful network (3) and RDP (10) logons, to see whether a brute-force source got in.
LOGON_SUCCESSES = "data_win_system_eventID:4624 AND data_win_eventdata_logonType:(3 OR 10)"
#: PB-3: Defender detections (1116, 1117), real-time protection off (5001), setting changed (5007), scanning off (5010),
#: virus scanning off (5012) and tamper protection blocked a change (5013), for the collection.
DEFENDER_TAMPER_IDS = "^(1116|1117|5001|5007|5010|5012|5013)$"
#: PB-6: the count: log clearing (Security 1102; 104 from the Eventlog provider only) and Defender protection turned off
#: or blocked (5001, 5010, 5012, 5013 from the Defender provider only: ``?`` stands for its space, so no quote is
#: needed). 5007, a setting changed, is routine (updates change settings) and stays in the collection only.
LOG_TAMPER_EVENTS = (
    "data_win_system_eventID:1102 OR (data_win_system_eventID:104 AND data_win_system_providerName:Microsoft-Windows-Eventlog) "
    "OR (data_win_system_providerName:Microsoft-Windows-Windows?Defender AND data_win_system_eventID:(5001 OR 5010 OR 5012 OR 5013))"
)
#: PB-6: PowerShell script blocks that change Defender settings or exclusions, or clear or shrink event logs.
TAMPER_SCRIPTBLOCKS = (
    "Set-MpPreference|Add-MpPreference|Exclusion(Path|Process|Extension)|Disable(Realtime|Behavior|IOAV|Script)|wevtutil|"
    "Clear-EventLog|Remove-EventLog|Limit-EventLog"
)


def _powershell() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("iso", "Quarantine this host after reviewing its PowerShell activity?", "Quarantine", "Skip")
    done = "Host quarantined after a review of its PowerShell activity, via a playbook."
    nodes = [
        present("has_host", "host"),
        collect("scriptblocks", "Windows.EventLogs.PowershellScriptblock"),
        collect("modules", "Windows.EventLogs.PowershellModule"),
        collect("processes", "Windows.System.Pslist", ProcessRegex="(?i)powershell|pwsh"),
        search("events", "Wazuh", "powershell OR pwsh", "24h", phrase=ent("host")),
        *gate_nodes,
        quarantine("quarantine"),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_host", "scriptblocks", "true"),
        edge("has_host", "modules", "true"),
        edge("has_host", "processes", "true"),
        edge("has_host", "events", "true"),
        edge("scriptblocks", "iso_ask"),
        edge("modules", "iso_ask"),
        edge("processes", "iso_ask"),
        edge("events", "iso_ask"),
        *gate_edges,
        edge("iso_go", "quarantine", "true"),
        edge("quarantine", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "windows-suspicious-powershell",
        "Suspicious PowerShell on a Windows host",
        "Use it on a suspicious or encoded PowerShell alert. It collects the host's PowerShell script block and module "
        "logs and its running PowerShell processes, and searches the host's last 24 hours of events for PowerShell; then "
        "it asks whether to quarantine the host; once approved it also opens a case and documents it. "
        + APPROVAL
        + " "
        + WINDOWS_ONLY
        + " "
        + WAZUH_SOURCE,
        scenario="windows",
        kinds=["endpoint", "hunt", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _persistence() -> Dict[str, Any]:
    collects = [
        collect("services", "Windows.System.Services"),
        collect("tasks", "Windows.EventLogs.ScheduledTasks"),
        collect("wmi", "Windows.Persistence.PermanentWMIEvents"),
        collect("service_creation", "Windows.EventLogs.ServiceCreationComspec"),
        collect("debuggers", "Windows.Persistence.Debug"),
        # Run keys: Sysmon's registry events (12 create/delete, 13 value set, 14 rename).
        collect("registry", "Windows.EventLogs.Evtx", ChannelRegex="Sysmon", IDRegex="^(12|13|14)$"),
    ]
    nodes = [
        present("has_host", "host"),
        *collects,
        comment(
            "note",
            "Persistence review via a playbook: collections of the services, scheduled task events, WMI subscriptions, "
            "service creation events, debugger keys and Sysmon registry events (12 to 14, Run key changes among them; "
            "needs Sysmon) were requested; "
            "each one's result, or why it failed, is in the playbook run.",
        ),
        tag("tag", "persistence-reviewed"),
    ]
    edges = [edge("has_host", c["id"], "true") for c in collects] + [edge(c["id"], "note") for c in collects] + [edge("note", "tag")]
    return template(
        "windows-persistence-review",
        "Windows persistence review",
        "Use it on an alert about a new service, scheduled task, Run key or WMI subscription. It collects the host's "
        "services, scheduled task events, permanent WMI event subscriptions, service creation events, image debugger "
        "keys and Sysmon registry events (12 to 14, every registry change Sysmon logged, Run key changes among them; "
        "needs Sysmon), then notes and tags the review. It changes nothing on "
        "the endpoint (the collections only read); it comments on and tags the alert. Sysinternals Autoruns is not on the "
        "analyst artifact list, so these artifacts stand in for it. " + WINDOWS_ONLY,
        scenario="windows",
        kinds=["endpoint", "hunt", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _lsass() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("cred", "Quarantine this host? Access to LSASS can mean credential theft.", "Quarantine", "Skip")
    nodes = [
        present("has_host", "host"),
        # Who opened LSASS is Sysmon's process access event (10); Windows.System.Handles lists the handles LSASS holds.
        # The artifact can't filter on the target: it returns every event 10, and those whose TargetImage is lsass.exe
        # show who opened LSASS.
        collect("lsass_access", "Windows.EventLogs.Evtx", ChannelRegex="Sysmon", IDRegex="^10$"),
        collect("renamed", "Windows.Detection.BinaryRename"),
        collect("wdigest", "Windows.Registry.WDigest"),
        collect("processes", "Windows.System.Pslist"),
        *gate_nodes,
        quarantine("quarantine"),
        case("case"),
        case_note(
            "case_note",
            "case",
            "Host quarantined after a credential-access review (Sysmon process access events, event 10, where those "
            "targeting lsass.exe show who opened LSASS; renamed tools, WDigest setting, processes), via a playbook.",
        ),
    ]
    edges = [
        edge("has_host", "lsass_access", "true"),
        edge("has_host", "renamed", "true"),
        edge("has_host", "wdigest", "true"),
        edge("has_host", "processes", "true"),
        edge("lsass_access", "cred_ask"),
        edge("renamed", "cred_ask"),
        edge("wdigest", "cred_ask"),
        edge("processes", "cred_ask"),
        *gate_edges,
        edge("cred_go", "quarantine", "true"),
        edge("quarantine", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "windows-credential-access-lsass",
        "Credential access (LSASS) on a Windows host",
        "Use it on an LSASS access or credential-dumping alert. It collects Sysmon's process access events (Sysmon event "
        "10, needs Sysmon: every process opening another, and those whose target is lsass.exe show who opened LSASS), "
        "renamed tools, the WDigest setting (plain-text credentials in memory) and the process list, "
        "then asks whether to quarantine the host; once approved it opens a case and documents it. " + APPROVAL + " " + WINDOWS_ONLY,
        scenario="windows",
        kinds=["endpoint", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _ransomware() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "rw",
        "Quarantine this host now? The alert reports a ransomware precursor (shadow copy deletion, backup tampering or mass "
        "encryption).",
        "Quarantine",
        "Skip",
    )
    collects = [
        collect("processes", "Windows.System.Pslist"),
        collect("parents", "Windows.Attack.ParentProcess"),
        collect("renamed", "Windows.Detection.BinaryRename"),
        collect("prefetch", "Windows.Forensics.Prefetch"),
    ]
    nodes = [
        present("has_host", "host"),
        *gate_nodes,
        quarantine("quarantine"),
        case("case"),
        case_note(
            "case_note",
            "case",
            "Host quarantined on a ransomware precursor via a playbook; the process, parent process, renamed binary and "
            "prefetch collections are in the playbook run.",
        ),
        # PB-12: the collections wait for the answer (either one), so the question is alone in its wave: the engine folds
        # an answer in only after a whole pass (``executor._one_pass``), and a pass waits on every block of its waves, so
        # a collection beside the question would hold the quarantine's approval request for minutes.
        node("evidence", "join"),
        *collects,
        comment(
            "note",
            "Ransomware precursor collections requested via a playbook (processes, parent processes, renamed binaries, "
            "prefetch); each one's result, or why it failed, is in the playbook run.",
        ),
        tag("tag", "ransomware-precursor"),
    ]
    edges = [
        edge("has_host", "rw_ask", "true"),
        *gate_edges,
        edge("rw_go", "quarantine", "true"),
        edge("quarantine", "case"),
        edge("case", "case_note"),
        edge("rw_go", "evidence", "true"),
        edge("rw_go", "evidence", "false"),
        *[edge("evidence", c["id"]) for c in collects],
        *[edge(c["id"], "note") for c in collects],
        edge("note", "tag"),
    ]
    return template(
        "windows-ransomware-precursor",
        "Ransomware precursor: fast containment",
        "Use it on a shadow copy deletion, backup tampering or mass-encryption alert. It asks first whether to quarantine "
        "the host, so the approval request never waits for the evidence. Once the question is answered, either way, it "
        "collects the process list, parent processes, renamed binaries and prefetch, notes them and tags the alert; if "
        "nobody answers before the question expires, nothing is collected. Once approved it opens a case. " + APPROVAL + " " + WINDOWS_ONLY,
        scenario="windows",
        kinds=["endpoint", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _lateral() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("lm", "Quarantine this host to stop lateral movement?", "Quarantine", "Skip")
    done = "Host quarantined after a lateral movement review (logons and connections), via a playbook."
    collects = [
        collect("rdp", "Windows.EventLogs.RDPAuth"),
        collect("explicit", "Windows.EventLogs.ExplicitLogon"),
        collect("alternate", "Windows.EventLogs.AlternateLogon"),
        collect("netstat", "Windows.Network.Netstat"),
    ]
    nodes = [
        present("has_host", "host"),
        *collects,
        present("has_user", "user"),
        search("events", "Wazuh", "", "24h", phrase=ent("user")),
        *gate_nodes,
        quarantine("quarantine"),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        *[edge("has_host", c["id"], "true") for c in collects],
        *[edge(c["id"], "lm_ask") for c in collects],
        edge("has_user", "events", "true"),
        *gate_edges,
        edge("lm_go", "quarantine", "true"),
        edge("quarantine", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "windows-lateral-movement",
        "Lateral movement on a Windows host",
        "Use it on an RDP, explicit-credential, pass-the-hash or remote service alert. It collects the host's RDP, "
        "explicit and alternate logon events and its network connections, searches the user's last 24 hours of events, "
        "then asks whether to quarantine the host; once approved it also opens a case and documents it. " + APPROVAL + " "
        "The user search runs only when the alert's event data carries a user; otherwise type the account in the run inputs "
        "before launching. " + WINDOWS_ONLY + " " + WAZUH_SOURCE,
        scenario="windows",
        kinds=["endpoint", "hunt", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _connection() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("blk", "Block this IP on the firewall?", "Block IP", "Skip")
    nodes = [
        present("has_host", "host"),
        collect("netstat", "Windows.Network.Netstat"),
        collect("processes", "Windows.System.Pslist"),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        intel("intel", ent("ip")),
        check("flagged", ref("vt", MALICIOUS), "greater_than", "0"),
        extract("ipv4", ent("ip"), "external_ipv4"),
        check("has_ipv4", ref("ipv4", "match"), "is_present"),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "Network", "Block IP", ref("ipv4", "match")),
        comment("note", "Remote IP blocked on the firewall after VirusTotal flagged it, via a playbook."),
    ]
    edges = [
        edge("has_host", "netstat", "true"),
        edge("has_host", "processes", "true"),
        edge("has_ip", "vt", "true"),
        edge("has_ip", "intel", "true"),
        edge("flagged", "ipv4", "true"),
        edge("ipv4", "has_ipv4"),
        edge("has_ipv4", "blk_ask", "true"),
        *gate_edges,
        edge("blk_go", "block", "true"),
        edge("block", "note"),
    ]
    return template(
        "windows-suspicious-connection",
        "Suspicious network connection from a Windows process",
        "Use it on an alert about a process connecting out (Sysmon event 3, a DNS or C2 rule). It collects the host's "
        "connections and processes, checks the remote IP in VirusTotal and SOCFortress threat intel and, when VirusTotal "
        "flags it, asks whether to block it on the firewall (only an external IPv4 address: a private, loopback, "
        "link-local or reserved one is never offered). Uses the Network tool chosen in this customer's Shuffle; Validate "
        "names any input still to set. The block waits for an approval. " + WINDOWS_ONLY,
        scenario="windows",
        kinds=["endpoint", "enrichment", "response", "containment", "prompt"],
        nodes=nodes,
        edges=edges,
    )


def _account() -> Dict[str, Any]:
    # PB-12/PB-13: the alert's User is the account that MADE the change (the event's SubjectUserName): CoPilot never
    # reads TargetUserName from event data (an attacker types it on a failed logon). So this template never offers to
    # disable anyone: it gathers the evidence and asks whether to open a case; disabling the account that was created
    # or changed is the "Disable the alert's user in the customer's IAM" template, with that account typed as its User.
    gate_nodes, gate_edges = gate(
        "esc",
        "Open a case for this account change? The Security events and SAM accounts above name the account that was "
        "created, enabled, reset or added; the alert's User is the account that made the change.",
        "Open a case",
        "Skip",
    )
    done = "Account manipulation reviewed and escalated to a case, via a playbook."
    nodes = [
        present("has_host", "host"),
        collect(
            "security_events",
            "Windows.EventLogs.Evtx",
            ChannelRegex="Security",
            IDRegex="^(4720|4722|4724|4728|4732|4738|4756)$",
        ),
        collect("sam", "Windows.Forensics.SAM"),
        present("has_user", "user"),
        search("events", "Wazuh", "", "7d", phrase=ent("user")),
        *gate_nodes,
        case("case"),
        case_note("case_note", "case", done),
        comment("note", done),
    ]
    edges = [
        edge("has_host", "security_events", "true"),
        edge("has_host", "sam", "true"),
        edge("has_user", "events", "true"),
        edge("events", "esc_ask"),
        *gate_edges,
        edge("esc_go", "case", "true"),
        edge("case", "case_note"),
        edge("case_note", "note"),
    ]
    return template(
        "windows-account-manipulation",
        "New local admin or account manipulation",
        "Use it on an account created, enabled, reset or added to an admin group alert (events 4720, 4722, 4724, 4728, "
        "4732, 4738, 4756). It collects those Security events and the local SAM accounts from the host, searches the "
        "user's last 7 days of events, then asks whether to open a case, and documents it. The User in the run inputs, "
        "filled from the alert's event data, is the account that made the change (SubjectUserName), never the account "
        "created or changed (TargetUserName, or MemberName for a group change), which CoPilot does not read from event "
        "data; the collected events name that account. It never disables an account: to disable the account created or "
        "changed, run the \"Disable the alert's user in the customer's IAM\" template with that account as its User. "
        + WINDOWS_ONLY
        + " "
        + WAZUH_SOURCE,
        scenario="windows",
        kinds=["endpoint", "identity", "response", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _document() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate("doc", "Quarantine this host? The document's hash is flagged.", "Quarantine", "Skip")
    done = "Host quarantined after a malicious document was found, via a playbook."
    nodes = [
        present("has_host", "host"),
        collect("macros", "Windows.Applications.OfficeMacros"),
        collect("downloads", "Windows.Analysis.EvidenceOfDownload"),
        present("has_hash", "hash"),
        vt("vt", ent("hash")),
        octi("octi", ent("hash")),
        check("flagged", ref("vt", MALICIOUS), "greater_than", "0"),
        *gate_nodes,
        quarantine("quarantine"),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_host", "macros", "true"),
        edge("has_host", "downloads", "true"),
        edge("has_hash", "vt", "true"),
        edge("has_hash", "octi", "true"),
        edge("flagged", "doc_ask", "true"),
        edge("macros", "doc_ask"),
        edge("downloads", "doc_ask"),
        *gate_edges,
        edge("doc_go", "quarantine", "true"),
        edge("quarantine", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "windows-malicious-document",
        "Malicious Office document on a Windows host",
        "Use it on a macro, Office child process or downloaded document alert. It collects the host's Office macros and "
        "evidence of downloads, checks the file hash in VirusTotal and OpenCTI and, when VirusTotal flags it, asks "
        "whether to quarantine the host; once approved it also opens a case and documents it. " + APPROVAL + " " + WINDOWS_ONLY,
        scenario="windows",
        kinds=["endpoint", "enrichment", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _sigma() -> Dict[str, Any]:
    collects = [
        collect("processes", "Windows.System.Pslist"),
        collect("prefetch", "Windows.Forensics.Prefetch"),
        collect("amcache", "Windows.Detection.Amcache"),
        collect("scriptblocks", "Windows.EventLogs.PowershellScriptblock"),
    ]
    nodes = [
        node("ad", "alert_details"),
        present("has_host", "host"),
        *collects,
        fmt(
            "summary",
            "Sigma follow-up hunt on {{1}} for rule {{2}} via a playbook: collections of the processes, prefetch, Amcache "
            "and PowerShell script blocks were requested; each one's result, or why it failed, is in the playbook run.",
            ent("host"),
            ref("ad", "alert_name"),
        ),
        comment("note", ref("summary", "text")),
        tag("tag", "sigma-followup"),
    ]
    edges = [
        *[edge("has_host", c["id"], "true") for c in collects],
        *[edge(c["id"], "summary") for c in collects],
        edge("summary", "note"),
        edge("note", "tag"),
    ]
    return template(
        "velociraptor-sigma-follow-up",
        "Velociraptor Sigma follow-up hunt",
        "Use it on a Velociraptor Sigma alert. It reads the alert's details (the Sigma rule's name) and collects the "
        "host's processes, prefetch, Amcache and PowerShell script blocks for the follow-up, then notes the hunt and tags "
        "the alert sigma-followup. It changes nothing on the endpoint (the collections only read); it comments on and "
        "tags the alert. " + WINDOWS_ONLY,
        scenario="windows",
        vendors=["velociraptor"],
        kinds=["hunt", "endpoint", "triage"],
        nodes=nodes,
        edges=edges,
    )


def _logon_brute_force() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "blk",
        "Block this source IP on the firewall? Review the logon failures, any successful logon from it and the IP checks in the run first.",
        "Block IP",
        "Skip",
    )
    nodes = [
        present("has_host", "host"),
        collect("rdp", "Windows.EventLogs.RDPAuth"),
        collect("alternate", "Windows.EventLogs.AlternateLogon"),
        collect("failures", "Windows.EventLogs.Evtx", EvtxGlob=SECURITY_EVTX, IDRegex=LOGON_FAILURE_IDS),
        search("host_events", "Wazuh", LOGON_FAILURES, "24h", phrase=ent("host")),
        fmt(
            "host_summary",
            "Logon failures on {{1}} reviewed via a playbook. Failure or lockout events naming the host in the last 24 hours: {{2}}.",
            ent("host"),
            ref("host_events", "total"),
        ),
        comment("host_note", ref("host_summary", "text")),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        intel("intel", ent("ip")),
        search("events", "Wazuh", LOGON_FAILURES, "24h", phrase=ent("ip")),
        search("success", "Wazuh", LOGON_SUCCESSES, "24h", phrase=ent("ip")),
        fmt(
            "ip_summary",
            "Source {{1}} checked via a playbook. Failure or lockout events naming it in the last 24 hours: {{2}}. Successful "
            "network or RDP logons (4624, logon type 3 or 10) naming it in the last 24 hours: {{3}}. VirusTotal engines "
            "flagging it as malicious: {{4}}.",
            ent("ip"),
            ref("events", "total"),
            ref("success", "total"),
            ref("vt", MALICIOUS),
        ),
        comment("ip_note", ref("ip_summary", "text")),
        extract("ipv4", ent("ip"), "external_ipv4"),
        check("has_ipv4", ref("ipv4", "match"), "is_present"),
        *gate_nodes,
        any_tool("block", "shuffle_action_change", "Network", "Block IP", ref("ipv4", "match")),
        comment("blocked", "Brute-force source blocked on the firewall via a playbook."),
    ]
    edges = [
        edge("has_host", "rdp", "true"),
        edge("has_host", "alternate", "true"),
        edge("has_host", "failures", "true"),
        edge("has_host", "host_events", "true"),
        edge("host_summary", "host_note"),
        edge("has_ip", "vt", "true"),
        edge("has_ip", "intel", "true"),
        edge("has_ip", "events", "true"),
        edge("has_ip", "success", "true"),
        edge("has_ip", "ipv4", "true"),
        edge("ip_summary", "ip_note"),
        edge("ipv4", "has_ipv4"),
        # The question follows the searches whatever they found (a source named differently is no reason not to ask).
        edge("events", "blk_ask"),
        edge("success", "blk_ask"),
        edge("has_ipv4", "blk_ask", "true"),
        *gate_edges,
        edge("blk_go", "block", "true"),
        edge("block", "blocked"),
    ]
    return template(
        "windows-logon-brute-force",
        "Windows logon failures, account lockout or RDP brute force",
        "Use it on a failed logon, account lockout or RDP brute force alert. It collects the host's RDP and alternate "
        "logon events and its Security log's events 4625, 4740, 4771 and 4776 (the lockout and Kerberos ones are logged on "
        "domain controllers), searches the last 24 hours of failure and lockout events (4625, 4740, 4771) naming the host and naming "
        "the source IP, and of successful network or RDP logons (4624, logon types 3 and 10) from the source IP, so you see "
        "whether it got in, checks the IP in VirusTotal and SOCFortress threat intel and notes both, then asks whether to "
        "block the source on the firewall. Only an external IPv4 address is offered, never a private, loopback, link-local or "
        "reserved one: for an internal source, investigate that machine from an alert on it (for example with Lateral movement "
        "on a Windows host); this template never blocks or quarantines it. " + NETWORK_TOOL + " " + WINDOWS_ONLY + " " + WAZUH_SOURCES,
        scenario="windows",
        kinds=["endpoint", "enrichment", "response", "containment", "prompt"],
        nodes=nodes,
        edges=edges,
    )


def _lolbin() -> Dict[str, Any]:
    iso_nodes, iso_edges = gate(
        "iso",
        "Quarantine this host? Review the events (each with its parent process), prefetch, download and masquerading "
        "collections in the run first; the process list shows only what still runs.",
        "Quarantine",
        "Skip",
    )
    hash_nodes, hash_edges = gate("blkhash", "Block this file hash on the EDR? VirusTotal flags it.", "Block hash", "Skip")
    collects = [
        collect("parents", "Windows.Attack.ParentProcess"),
        collect("renamed", "Windows.Detection.BinaryRename"),
        collect("image_paths", "Windows.Attack.UnexpectedImagePath"),
        collect("processes", "Windows.System.Pslist", ProcessRegex=LOLBINS),
        collect("downloads", "Windows.Analysis.EvidenceOfDownload"),
        collect("prefetch", "Windows.Timeline.Prefetch"),
    ]
    nodes = [
        present("has_host", "host"),
        *collects,
        search("events", "Wazuh", LOLBIN_EVENTS, "24h", phrase=ent("host")),
        fmt(
            "summary",
            "Living-off-the-land review on {{1}} via a playbook. Sysmon events naming the host and one of these binaries by "
            "image path or original file name in the last 24 hours (rundll32 only with a script, URL or user-folder "
            "argument): {{2}}. Prefetch and these events, each naming its parent process, are the execution evidence; the "
            "process list shows only what still runs. The masquerading, renamed binary, download and prefetch results are in "
            "the playbook run.",
            ent("host"),
            ref("events", "total"),
        ),
        comment("note", ref("summary", "text")),
        *iso_nodes,
        quarantine("quarantine"),
        comment("iso_note", "Host quarantined after a living-off-the-land binary review, via a playbook."),
        present("has_hash", "hash"),
        vt("vt", ent("hash")),
        octi("octi", ent("hash")),
        check("flagged", ref("vt", MALICIOUS), "greater_than", "0"),
        *hash_nodes,
        any_tool("blockhash", "shuffle_action_change", "EDR", "Block hash", ent("hash")),
        comment("hash_note", "File hash blocked on the EDR after VirusTotal flagged it, via a playbook."),
        present("has_url", "url"),
        # VirusTotal refuses a URL: the URL goes to OpenCTI only.
        octi("octi_url", ent("url")),
    ]
    edges = [
        *[edge("has_host", c["id"], "true") for c in collects],
        edge("has_host", "events", "true"),
        *[edge(c["id"], "summary") for c in collects],
        edge("summary", "note"),
        *[edge(c["id"], "iso_ask") for c in collects],
        # The question follows the search whatever it found (a source named differently is no reason not to ask).
        edge("events", "iso_ask"),
        *iso_edges,
        edge("iso_go", "quarantine", "true"),
        edge("quarantine", "iso_note"),
        edge("has_hash", "vt", "true"),
        edge("has_hash", "octi", "true"),
        edge("flagged", "blkhash_ask", "true"),
        *hash_edges,
        edge("blkhash_go", "blockhash", "true"),
        edge("blockhash", "hash_note"),
        edge("has_url", "octi_url", "true"),
    ]
    return template(
        "lolbin-execution-triage",
        "Living-off-the-land binary or suspicious process execution",
        "Use it on an alert about certutil, mshta, rundll32, regsvr32, wmic, bitsadmin, msbuild, installutil or a script "
        "host running oddly. It collects the host's system processes with an unexpected parent or path (masquerading), "
        "renamed binaries, evidence of downloads and prefetch (the execution evidence), and lists these and other "
        "proxy-execution binaries (regasm, msiexec, cmstp and the like) still running (most exit within seconds). It "
        "searches the host's last 24 hours of Sysmon events for those binaries by image path or original file name "
        "(rundll32 only with a script, URL or user-folder argument; each event names its parent process) and notes the "
        "review, then asks whether to quarantine the host. When the alert "
        "carries a file hash it checks it in VirusTotal and OpenCTI and, when VirusTotal flags it, asks separately "
        "whether to block the hash on the EDR; a URL goes to OpenCTI only (VirusTotal refuses URLs). "
        + APPROVAL
        + " "
        + EDR_TOOL
        + " "
        + WINDOWS_ONLY
        + " "
        + WAZUH_SOURCE,
        scenario="windows",
        kinds=["endpoint", "hunt", "enrichment", "response", "containment", "prompt"],
        nodes=nodes,
        edges=edges,
    )


def _rmm() -> Dict[str, Any]:
    auth_nodes, auth_edges = gate(
        "auth",
        "Is this remote access tool sanctioned on this host? Review the process, program, service and connection "
        "collections in the run first.",
        "Not sanctioned",
        "Sanctioned",
    )
    iso_nodes, iso_edges = gate(
        "iso",
        "Quarantine this host? An unsanctioned remote access tool gives someone outside hands-on control of it.",
        "Quarantine",
        "Skip",
    )
    collects = [
        collect("processes", "Windows.System.Pslist", ProcessRegex=RMM_TOOLS),
        collect("programs", "Windows.Sys.Programs"),
        collect("services", "Windows.System.Services"),
        collect("teamviewer", "Windows.Applications.TeamViewer.Incoming"),
        collect("netstat", "Windows.Network.Netstat"),
        collect("signers", "Windows.System.Signers"),
    ]
    nodes = [
        present("has_host", "host"),
        *collects,
        host_block("cases", "host_cases"),
        search("events", "Wazuh", RMM_EVENTS, "7d", phrase=ent("host")),
        fmt(
            "summary",
            "Remote access tool review on {{1}} via a playbook. Events naming the host and a remote access tool's executable "
            "in the last 7 days: {{2}}. Earlier cases on the host: {{3}}.",
            ent("host"),
            ref("events", "total"),
            ref("cases", "count"),
        ),
        comment("note", ref("summary", "text")),
        *auth_nodes,
        case("case"),
        case_note(
            "case_note",
            "case",
            "Unsanctioned remote access tool on the host, reviewed via a playbook; the process, program, service, TeamViewer, "
            "connection and signer results are in the playbook run.",
        ),
        *iso_nodes,
        quarantine("quarantine"),
        comment("iso_note", "Host quarantined after an unsanctioned remote access tool was found, via a playbook."),
        check("ok_go", ref("auth_ask", "answer"), "equals", "Sanctioned"),
        tag("ok_tag", "rmm-sanctioned"),
        node("close", "alert_status", {"status": "CLOSED"}),
    ]
    reads = [c["id"] for c in collects] + ["cases", "events"]
    edges = [
        *[edge("has_host", r, "true") for r in reads],
        edge("summary", "note"),
        *[edge(r, "auth_ask") for r in reads],
        *auth_edges,
        edge("auth_go", "case", "true"),
        edge("case", "case_note"),
        edge("auth_go", "iso_ask", "true"),
        *iso_edges,
        edge("iso_go", "quarantine", "true"),
        edge("quarantine", "iso_note"),
        edge("auth_ask", "ok_go"),
        edge("ok_go", "ok_tag", "true"),
        edge("ok_tag", "close"),
    ]
    return template(
        "rmm-remote-access-tool",
        "Unauthorized remote access tool (AnyDesk, TeamViewer, ScreenConnect and others)",
        "Use it on an alert about a remote access tool (AnyDesk, TeamViewer, ScreenConnect, Atera, Splashtop, RustDesk, "
        "ConnectWise Automate, NinjaOne, Kaseya, N-able and the like) on a host. It collects the host's remote access tool "
        "processes, installed programs, services, incoming TeamViewer connections, network connections and binary signers, "
        "reads the host's earlier cases, searches its last 7 days of Sysmon events for the common tools' executables by image "
        "path (by exact name, in its usual or lower case; the collections cover tools the search does not) and notes the "
        "review, then asks whether the tool is sanctioned. Sanctioned: it "
        "tags the alert rmm-sanctioned and closes it. Not sanctioned: it opens a case, documents it and asks whether to "
        "quarantine the host. It never kills or uninstalls the tool: use the customer's EDR for that. "
        + APPROVAL
        + " "
        + WINDOWS_ONLY
        + " "
        + WAZUH_SOURCE,
        scenario="windows",
        kinds=["endpoint", "hunt", "triage", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _log_cleared() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "iso",
        "Quarantine this host? Clearing logs or turning off the antivirus often comes just before an attacker acts.",
        "Quarantine",
        "Skip",
    )
    collects = [
        collect("cleared", "Windows.EventLogs.Evtx", EvtxGlob=SECURITY_EVTX, IDRegex="^1102$"),
        collect("cleared_system", "Windows.EventLogs.Evtx", EvtxGlob=SYSTEM_EVTX, IDRegex="^104$"),
        collect("defender", "Windows.EventLogs.Evtx", EvtxGlob=DEFENDER_EVTX, IDRegex=DEFENDER_TAMPER_IDS),
        collect("modifications", "Windows.EventLogs.Modifications"),
        collect("critical", "Windows.System.CriticalServices"),
        collect(
            "scriptblocks",
            "Windows.EventLogs.PowershellScriptblock",
            SearchStrings=TAMPER_SCRIPTBLOCKS,
        ),
    ]
    nodes = [
        present("has_host", "host"),
        *collects,
        host_block("cases", "host_cases"),
        search("events", "Wazuh", LOG_TAMPER_EVENTS, "24h", phrase=ent("host")),
        fmt(
            "summary",
            "Defense evasion review on {{1}} via a playbook. Log clearing or antivirus tampering events naming the host in "
            "the last 24 hours: {{2}}. Earlier cases on the host: {{3}}. The event log, Defender, log setting, critical service and "
            "PowerShell results are in the playbook run.",
            ent("host"),
            ref("events", "total"),
            ref("cases", "count"),
        ),
        comment("note", ref("summary", "text")),
        tag("tag", "defense-evasion"),
        *gate_nodes,
        quarantine("quarantine"),
        case("case"),
        case_note(
            "case_note",
            "case",
            "Host quarantined after an event log clearing or antivirus tampering review, via a playbook.",
        ),
    ]
    edges = [
        *[edge("has_host", c["id"], "true") for c in collects],
        edge("has_host", "cases", "true"),
        edge("has_host", "events", "true"),
        *[edge(c["id"], "summary") for c in collects],
        edge("summary", "note"),
        edge("note", "tag"),
        *[edge(c["id"], "iso_ask") for c in collects],
        # The question follows the search whatever it found (a source named differently is no reason not to ask).
        edge("events", "iso_ask"),
        *gate_edges,
        edge("iso_go", "quarantine", "true"),
        edge("quarantine", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "windows-log-cleared-av-tampering",
        "Event log cleared or antivirus/Defender tampering",
        "Use it on an event log cleared alert (Security 1102, System 104) or a Microsoft Defender tampering alert (5001, "
        "5007, 5010, 5012, 5013). It collects the host's log clearing events, Defender detections and setting changes, "
        "event log setting changes, critical services and PowerShell script blocks that change Defender settings or "
        "exclusions, or clear or shrink logs, reads the host's earlier cases, searches its last 24 hours of log clearing "
        "events (1102, and 104 from the Eventlog provider) and Defender protection turned off or blocked (5001, 5010, "
        "5012, 5013 from Defender; 5007, a setting changed, is routine and only collected), notes the review and tags the "
        "alert defense-evasion, then asks whether to quarantine the host; once approved it opens a case and documents it. "
        "For a Microsoft Defender for Endpoint alert, use the Microsoft Defender alert triage template instead. "
        + APPROVAL
        + " "
        + WINDOWS_ONLY
        + " "
        + WAZUH_SOURCE,
        scenario="windows",
        kinds=["endpoint", "hunt", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


def _fim_change() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "iso",
        "Quarantine this host? Review the file integrity events, the Sysmon file events, the object access events and the "
        "process list in the run first.",
        "Quarantine",
        "Skip",
    )
    done = "Host quarantined after a file integrity change review, via a playbook."
    collects = [
        collect("sysmon_files", "Windows.EventLogs.Evtx", EvtxGlob=SYSMON_EVTX, IDRegex=FIM_SYSMON_IDS),
        collect("object_access", "Windows.EventLogs.Evtx", EvtxGlob=SECURITY_EVTX, IDRegex=FIM_OBJECT_ACCESS_IDS),
        collect("processes", "Windows.System.Pslist"),
    ]
    nodes = [
        present("has_host", "host"),
        host_block("info", "agent_info"),
        search("events", "Wazuh", WAZUH_FIM_EVENTS, "24h", phrase=ent("host")),
        *collects,
        fmt(
            "summary",
            "File integrity change on {{1}} reviewed via a playbook. OS: {{2}}. File integrity (syscheck) events naming the "
            "host in the last 24 hours: {{3}}. The Sysmon file events, object access events and process list are in the "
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
        "wazuh-fim-change-triage-windows",
        "Wazuh file integrity (FIM) change on a Windows host",
        "Use it on a Wazuh file integrity (syscheck) alert on a Windows host: an integrity checksum changed, a file added "
        "or deleted, or a registry key or value changed. It reads the host's details, searches its last 24 hours of "
        "syscheck events, collects the Sysmon file events (created, deleted, archived) and the Security object access "
        "events that name who changed a file, and the process list, notes the review, then asks whether to quarantine the "
        "host; once approved it also opens a case and documents it. The Sysmon events need Sysmon on the host and the "
        "object access events need Wazuh who-data (or object auditing) on the watched paths: without them those "
        "collections come back empty. " + APPROVAL + " " + WINDOWS_ONLY + " " + WAZUH_SOURCE,
        scenario="windows",
        kinds=["endpoint", "hunt", "response", "containment", "prompt", "case"],
        nodes=nodes,
        edges=edges,
    )


WINDOWS: List[Dict[str, Any]] = [
    _powershell(),
    _persistence(),
    _lsass(),
    _ransomware(),
    _lateral(),
    _connection(),
    _account(),
    _document(),
    _sigma(),
    _logon_brute_force(),
    _lolbin(),
    _rmm(),
    _log_cleared(),
    _fim_change(),
]
