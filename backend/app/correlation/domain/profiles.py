"""Where each source keeps the entities an event is about.

One profile per source *shape*, matched on the fields an event carries rather than on the
index it came from. Index names are a deployment convention (``wazuh-<customer>``,
``office365-<customer>``, a bare ``pfsense``); field names are what the ingest pipeline
produces. An event can match several profiles (every Wazuh agent event matches
``wazuh_agent``, a Windows one ``wazuh_windows`` as well), and its entities are the union.

Field names are Graylog's flat convention (``data_win_eventdata_user``), which is what the
SOCFortress pipelines produce; ``lookup`` also walks the nested Wazuh-vanilla shape
(``data.win.eventdata.user``) for stock installs. Graylog flattens lists into
comma-separated strings (``rule_mitre_tactic: "Defense Evasion, Privilege Escalation"``),
so multi-valued fields are split.

The profiles below cover the sources measured on production: Wazuh (Windows/Sysmon,
syslog, Office 365 through the manager), Suricata, Cisco ASA/FTD, pfSense, Sophos Central,
Trellix ePO and Acronis Cyber Protect. Adding a source is one more ``SourceProfile``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any
from typing import FrozenSet
from typing import Iterator
from typing import Mapping
from typing import Optional
from typing import Tuple

from app.correlation.domain.entities import EntityType
from app.correlation.domain.entities import Role


class Family(str, Enum):
    """What kind of sensor saw it.

    Corroboration counts families, not sources: two Wazuh rules agreeing is one opinion,
    Wazuh and the EDR agreeing is two.
    """

    ENDPOINT = "endpoint"  # Wazuh: OS and Sysmon telemetry on the host
    EDR = "edr"  # an endpoint security product's own detections (Sophos, Trellix, ...)
    NETWORK = "network"  # firewalls and IDS (Cisco, pfSense, Suricata)
    CLOUD = "cloud"  # SaaS audit logs (Office 365)
    UNKNOWN = "unknown"


class SeedKind(str, Enum):
    """What an event from a mixed stream is."""

    THREAT = "threat"  # a detection
    POLICY = "policy"  # an enforced policy (device control, web filtering): context, not a threat
    OPS = "ops"  # housekeeping: updates, scans completed, registrations


@dataclass(frozen=True)
class FieldRule:
    field: str
    type: EntityType
    role: Role = Role.SUBJECT
    #: Prefix that makes an identifier unambiguous across products: a Sophos endpoint id and
    #: a Wazuh agent id are both short strings.
    namespace: Optional[str] = None
    #: The value is a comma-separated list (Graylog's flattening of an array).
    split: bool = False


@dataclass(frozen=True)
class SeedRule:
    """Which of a source's events are detections rather than housekeeping.

    Sophos Central sends update and scan events in the same stream as its detections:
    ``UpdateSuccess``, ``UpdateRebootRequired``, ``SavScanComplete`` and ``UpdateFailure``
    were 84% of the measured stream. Patterns are matched case-insensitively against the
    first field present; anything matching neither is ``OPS``.
    """

    fields: Tuple[str, ...]
    threat: str
    policy: str = ""


@dataclass(frozen=True)
class SourceProfile:
    name: str
    family: Family
    #: The event matches when at least one of these fields is present ...
    requires_any: Tuple[str, ...]
    #: ... and none of these fields holds one of the listed values.
    excludes: Tuple[Tuple[str, FrozenSet[str]], ...] = ()
    #: Profiles whose entities this one replaces when both match: a network sensor's Wazuh
    #: agent is the sensor, not the asset the traffic belongs to.
    suppresses: Tuple[str, ...] = ()
    fields: Tuple[FieldRule, ...] = ()
    #: What fired beneath the alert title: Wazuh's rule id under a catch-all definition, an
    #: IDS signature id, an EDR rule name.
    detection_fields: Tuple[str, ...] = ()
    tactic_fields: Tuple[str, ...] = ()
    technique_fields: Tuple[str, ...] = ()
    #: The process that performed the action. The noise model keys on (detection, actor).
    actor_fields: Tuple[str, ...] = ()
    seed: Optional[SeedRule] = None
    #: When several profiles match, the highest priority sets the event's family.
    priority: int = 0


_ABSENT = (None, "", "-", "null", "None", [], {})


def lookup(event: Mapping[str, Any], field: str) -> Any:
    """A field's value in the flat (``a_b_c``) or the nested (``a.b.c``) shape, or None."""
    if field in event:
        return event[field]
    if "." in field:
        value: Any = event
        for part in field.split("."):
            if not isinstance(value, Mapping) or part not in value:
                return None
            value = value[part]
        return value
    return _walk(event, field)


def _walk(node: Mapping[str, Any], rest: str) -> Any:
    """Find ``data_win_eventdata_user`` in ``{"data": {"win": {"eventdata": {"user": ..}}}}``.

    Greedy on key boundaries, because a nested key can itself contain ``_``
    (``data.alert.signature_id``).
    """
    if rest in node:
        return node[rest]
    for key, child in node.items():
        if isinstance(child, Mapping) and rest.startswith(f"{key}_"):
            found = _walk(child, rest[len(key) + 1 :])
            if found is not None:
                return found
    return None


def present(event: Mapping[str, Any], field: str) -> bool:
    return lookup(event, field) not in _ABSENT


def values_of(event: Mapping[str, Any], field: str, split: bool = False) -> Iterator[Any]:
    """Every value of a field: a list's items, a comma-separated string's parts when ``split``."""
    value = lookup(event, field)
    if value in _ABSENT:
        return
    items = value if isinstance(value, (list, tuple, set)) else [value]
    for item in items:
        if split and isinstance(item, str) and "," in item:
            yield from (part.strip() for part in item.split(",") if part.strip())
        elif item not in _ABSENT:
            yield item


def matches(profile: SourceProfile, event: Mapping[str, Any]) -> bool:
    if not any(present(event, field) for field in profile.requires_any):
        return False
    for field, excluded in profile.excludes:
        if str(lookup(event, field)) in excluded:
            return False
    return True


#: Rule metadata Wazuh stamps on everything it decodes, the manager's own events included.
WAZUH_RULE = SourceProfile(
    name="wazuh_rule",
    family=Family.UNKNOWN,
    requires_any=("rule_id",),
    detection_fields=("rule_id",),
    tactic_fields=("rule_mitre_tactic",),
    technique_fields=("rule_mitre_id",),
    priority=-10,
)

#: The agent an event came from. Agent 000 is the Wazuh manager itself: events it collects
#: on behalf of others (Office 365, cloud, syslog relays) carry its name, which is not the
#: asset. All 1,216 Office 365 alert originals measured were agent 000.
WAZUH_AGENT = SourceProfile(
    name="wazuh_agent",
    family=Family.ENDPOINT,
    requires_any=("agent_id", "agent_name"),
    excludes=(("agent_id", frozenset({"000"})),),
    fields=(
        FieldRule("agent_name", EntityType.HOST),
        FieldRule("agent_ip", EntityType.IP),
        FieldRule("agent_id", EntityType.EDR_ID, namespace="wazuh"),
    ),
    priority=1,
)

WAZUH_WINDOWS = SourceProfile(
    name="wazuh_windows",
    family=Family.ENDPOINT,
    requires_any=("data_win_system_eventID", "data_win_system_channel"),
    fields=(
        FieldRule("data_win_system_computer", EntityType.HOST),
        FieldRule("data_win_eventdata_user", EntityType.USER),  # Sysmon: the process's account
        FieldRule("data_win_eventdata_sourceUser", EntityType.USER),  # Sysmon 10: the accessing process's account
        FieldRule("data_win_eventdata_subjectUserName", EntityType.USER),
        FieldRule("data_win_eventdata_targetUserName", EntityType.USER, Role.TARGET),
        FieldRule("data_win_eventdata_processGuid", EntityType.PROCESS),
        FieldRule("data_win_eventdata_sourceProcessGUID", EntityType.PROCESS),  # Sysmon 10: the accessing process
        FieldRule("data_win_eventdata_sourceProcessGuid", EntityType.PROCESS),  # Sysmon 8
        FieldRule("data_win_eventdata_parentProcessGuid", EntityType.PROCESS, Role.PARENT),
        FieldRule("data_win_eventdata_targetProcessGUID", EntityType.PROCESS, Role.TARGET),
        FieldRule("data_win_eventdata_targetProcessGuid", EntityType.PROCESS, Role.TARGET),
        # The logon session is the bridge between Sysmon (process events carry logonId) and
        # the Security log (4624 creates targetLogonId).
        FieldRule("data_win_eventdata_logonId", EntityType.LOGON),
        FieldRule("data_win_eventdata_subjectLogonId", EntityType.LOGON),
        FieldRule("data_win_eventdata_targetLogonId", EntityType.LOGON, Role.TARGET),
        FieldRule("data_win_eventdata_hashes", EntityType.HASH),
        FieldRule("data_win_eventdata_image", EntityType.IMAGE),
        FieldRule("data_win_eventdata_sourceImage", EntityType.IMAGE),
        FieldRule("data_win_eventdata_parentImage", EntityType.IMAGE, Role.PARENT),
        FieldRule("data_win_eventdata_targetImage", EntityType.IMAGE, Role.TARGET),
        FieldRule("data_win_eventdata_sourceIp", EntityType.IP, Role.SOURCE),
        FieldRule("data_win_eventdata_destinationIp", EntityType.IP, Role.DESTINATION),
        FieldRule("data_win_eventdata_ipAddress", EntityType.IP, Role.SOURCE),  # 4624/4625: where the logon came from
        FieldRule("data_win_eventdata_workstationName", EntityType.HOST, Role.SOURCE),
        FieldRule("data_win_eventdata_queryName", EntityType.DOMAIN, Role.DESTINATION),  # Sysmon 22
        FieldRule("data_win_eventdata_destinationHostname", EntityType.DOMAIN, Role.DESTINATION),
    ),
    actor_fields=("data_win_eventdata_sourceImage", "data_win_eventdata_image", "process_image"),
    priority=10,
)

WAZUH_SYSLOG = SourceProfile(
    name="wazuh_syslog",
    family=Family.ENDPOINT,
    requires_any=("data_srcip", "data_srcuser", "data_dstuser"),
    fields=(
        FieldRule("data_srcip", EntityType.IP, Role.SOURCE),
        FieldRule("data_dstip", EntityType.IP, Role.DESTINATION),
        FieldRule("data_srcuser", EntityType.USER),
        FieldRule("data_dstuser", EntityType.USER, Role.TARGET),
    ),
    priority=5,
)

#: Linux auditd, decoded by the Wazuh agent. An execve record carries the executable that
#: ran (``data.audit.exe``) and its argv (``execve.a0..aN``); the Wazuh agent name is the host
#: (WAZUH_AGENT). Only ``exe`` is an entity we pivot on — it is the actor (the process that
#: acted), so the noise model keys on it on Linux the way it keys on Sysmon's image on Windows.
#: argv, the audit key and the record type are context, not entities. (Fields confirmed present
#: on the lab stream: ``data_audit_exe``, ``data_audit_command``, ``data_audit_execve_a0..a2``.)
AUDITD = SourceProfile(
    name="auditd",
    family=Family.ENDPOINT,
    requires_any=("data_audit_exe", "data_audit_command", "data_audit_execve_a0"),
    fields=(FieldRule("data_audit_exe", EntityType.IMAGE),),
    actor_fields=("data_audit_exe",),
    priority=6,
)

#: Tetragon (Cilium eBPF) — the SOCFortress Linux endpoint standard. Its ``process_exec`` /
#: ``process_kprobe`` / ``process_exit`` events carry the binary that ran, its parent binary,
#: and a unique ``exec_id`` per execution (and the parent's) — the Linux analogue of a Sysmon
#: process GUID, so it gives Linux the same strong process-lineage linking Windows has. Comes
#: through a Wazuh agent (WAZUH_AGENT supplies the host/ip). ``arguments`` and ``uid`` are
#: context, not pivots. Fields confirmed on the lab stream (``data_process_exec_process_binary``,
#: ``_parent_binary``, ``_process_exec_id``, ``_process_parent_exec_id``, and the kprobe/exit
#: parallels).
TETRAGON = SourceProfile(
    name="tetragon",
    family=Family.ENDPOINT,
    requires_any=(
        "data_process_exec_process_binary",
        "data_process_kprobe_process_binary",
        "data_process_exit_process_binary",
        "data_process_exec_process_exec_id",
    ),
    fields=(
        # process_exec — a process started
        FieldRule("data_process_exec_process_binary", EntityType.IMAGE),
        FieldRule("data_process_exec_parent_binary", EntityType.IMAGE, Role.PARENT),
        FieldRule("data_process_exec_process_exec_id", EntityType.PROCESS),
        FieldRule("data_process_exec_process_parent_exec_id", EntityType.PROCESS, Role.PARENT),
        # process_kprobe — a hooked syscall (file, network, capability)
        FieldRule("data_process_kprobe_process_binary", EntityType.IMAGE),
        FieldRule("data_process_kprobe_parent_binary", EntityType.IMAGE, Role.PARENT),
        FieldRule("data_process_kprobe_process_exec_id", EntityType.PROCESS),
        FieldRule("data_process_kprobe_process_parent_exec_id", EntityType.PROCESS, Role.PARENT),
        # process_exit — a process ended
        FieldRule("data_process_exit_process_binary", EntityType.IMAGE),
        FieldRule("data_process_exit_process_exec_id", EntityType.PROCESS),
    ),
    actor_fields=(
        "data_process_exec_process_binary",
        "data_process_kprobe_process_binary",
        "data_process_exit_process_binary",
    ),
    priority=10,
)

OFFICE365 = SourceProfile(
    name="office365",
    family=Family.CLOUD,
    requires_any=("data_office365_UserId", "data_office365_Operation"),
    fields=(
        FieldRule("data_office365_UserId", EntityType.USER),
        FieldRule("data_office365_ClientIP", EntityType.IP, Role.SOURCE),
        FieldRule("data_office365_ClientIPAddress", EntityType.IP, Role.SOURCE),
        FieldRule("data_office365_MailboxOwnerUPN", EntityType.USER, Role.TARGET),
        # Mail threat events: the sender and its server are what a phishing wave shares.
        FieldRule("data_office365_P1Sender", EntityType.USER, Role.SOURCE),
        FieldRule("data_office365_SenderIp", EntityType.IP, Role.SOURCE),
        FieldRule("data_office365_Recipients", EntityType.USER, Role.TARGET, split=True),
    ),
    priority=20,
)

SURICATA = SourceProfile(
    name="suricata",
    family=Family.NETWORK,
    requires_any=("data_src_ip", "data_dest_ip"),
    suppresses=("wazuh_agent",),
    fields=(
        FieldRule("data_src_ip", EntityType.IP, Role.SOURCE),
        FieldRule("data_dest_ip", EntityType.IP, Role.DESTINATION),
        FieldRule("data_dns_rrname", EntityType.DOMAIN, Role.DESTINATION),
        FieldRule("data_http_hostname", EntityType.DOMAIN, Role.DESTINATION),
    ),
    detection_fields=("data_alert_signature_id",),
    priority=15,
)

CISCO_FIREWALL = SourceProfile(
    name="cisco_firewall",
    family=Family.NETWORK,
    requires_any=("asa_src_ip", "asa_dst_ip", "ftd_SrcIP", "ftd_DstIP"),
    fields=(
        FieldRule("asa_src_ip", EntityType.IP, Role.SOURCE),
        FieldRule("asa_dst_ip", EntityType.IP, Role.DESTINATION),
        FieldRule("ftd_SrcIP", EntityType.IP, Role.SOURCE),
        FieldRule("ftd_DstIP", EntityType.IP, Role.DESTINATION),
    ),
    priority=15,
)

PFSENSE = SourceProfile(
    name="pfsense",
    family=Family.NETWORK,
    requires_any=("SourceIP", "DestIP"),
    fields=(
        FieldRule("SourceIP", EntityType.IP, Role.SOURCE),
        FieldRule("DestIP", EntityType.IP, Role.DESTINATION),
    ),
    priority=15,
)

SOPHOS_CENTRAL = SourceProfile(
    name="sophos_central",
    family=Family.EDR,
    requires_any=("sophos_endpoint_id", "sophos_endpoint_name"),
    fields=(
        FieldRule("sophos_endpoint_name", EntityType.HOST),
        FieldRule("sophos_endpoint_id", EntityType.EDR_ID, namespace="sophos"),
        FieldRule("sophos_source_info_ip", EntityType.IP),
        FieldRule("sophos_username", EntityType.USER),
    ),
    detection_fields=("event_type",),
    seed=SeedRule(
        fields=("event_type", "sophos_type"),
        threat=r"detection|threat|malware|exploit|ransom|pua|intrusion|clean|hmpa|cryptoguard",
        policy=r"blocked|violation|noncompliant",
    ),
    priority=20,
)

TRELLIX_EPO = SourceProfile(
    name="trellix_epo",
    family=Family.EDR,
    requires_any=("AgentGUID", "MachineName"),
    fields=(
        FieldRule("MachineName", EntityType.HOST),
        FieldRule("AgentGUID", EntityType.EDR_ID, namespace="trellix"),
        FieldRule("IPAddress", EntityType.IP),
        FieldRule("RawMACAddress", EntityType.MAC),
        FieldRule("UserName", EntityType.USER),
        FieldRule("TargetUserName", EntityType.USER, Role.TARGET),
        FieldRule("TargetHash", EntityType.HASH, Role.TARGET),
        FieldRule("TargetProcessName", EntityType.IMAGE, Role.TARGET),
        FieldRule("SourceProcessName", EntityType.IMAGE),
    ),
    detection_fields=("AnalyzerRuleName", "ThreatName"),
    actor_fields=("SourceProcessName",),
    # ThreatCategory is a dotted family: hip.* and av.* are detections, ops.* housekeeping.
    seed=SeedRule(fields=("ThreatCategory",), threat=r"^(av|hip|ips|bo|exploit|jti|atp|ens)\b"),
    priority=20,
)

#: Acronis Cyber Protect's EDR incidents and alerts, as copilot-acronis-module ships them: the
#: incident's endpoint, and the evidence of the detection that triggered it (``acronis_trigger_*``)
#: with the hashes of all its detections. The endpoint's address is the one Acronis's agent reports.
#: The engine gets the event definition's title, the same for every incident, so the incident's number
#: (an alert's type) tells detections apart (``extract.CATCH_ALL_TITLE``): two incidents are never one
#: detection repeated or a campaign, and join through what they share (a file, an asset, a user).
ACRONIS = SourceProfile(
    name="acronis",
    family=Family.EDR,
    requires_any=("acronis_resource_id", "acronis_host_name"),
    fields=(
        FieldRule("acronis_host_name", EntityType.HOST),
        FieldRule("acronis_host_address", EntityType.IP, split=True),
        FieldRule("acronis_resource_id", EntityType.EDR_ID, namespace="acronis"),
        FieldRule("acronis_trigger_process_account", EntityType.USER),
        FieldRule("acronis_sha256s", EntityType.HASH, split=True),
        FieldRule("acronis_md5s", EntityType.HASH, split=True),
        FieldRule("acronis_trigger_process_path", EntityType.IMAGE),
        FieldRule("acronis_trigger_parent_process_path", EntityType.IMAGE, Role.PARENT),
        FieldRule("acronis_trigger_dest_url", EntityType.DOMAIN, Role.DESTINATION),
        FieldRule("acronis_trigger_dest_url", EntityType.IP, Role.DESTINATION),
    ),
    detection_fields=("acronis_incident_short_id", "acronis_alert_type"),
    technique_fields=("acronis_mitre_ids",),
    actor_fields=("acronis_trigger_process_path",),
    # An EDR incident is a detection, and so is a quarantine that failed (the malware is still there,
    # as Sophos's failed cleanups); protection that stopped running is the agent's health.
    seed=SeedRule(fields=("acronis_alert_type", "acronis_event_type"), threat=r"^(edr_incident|QuarantineFailed)$"),
    priority=20,
)

BUILTIN_PROFILES: Tuple[SourceProfile, ...] = (
    WAZUH_RULE,
    WAZUH_AGENT,
    WAZUH_WINDOWS,
    WAZUH_SYSLOG,
    AUDITD,
    TETRAGON,
    OFFICE365,
    SURICATA,
    CISCO_FIREWALL,
    PFSENSE,
    SOPHOS_CENTRAL,
    TRELLIX_EPO,
    ACRONIS,
)
