"""PB-1: the scenario and vendor vocabulary of the starter templates, and when a template fits an alert. Pure, no I/O.

Every starter template carries exactly one ``scenario:<key>`` tag (the library's group: General, Windows, Linux, EDR
vendors, Email & identity, Network, Other) and, when it is written for one product's alerts, one or more
``vendor:<key>`` tags. The frontend mirrors ``SCENARIOS`` and the vendor labels in
``components/responseBuilder/templateGroups.ts``: change both together.

``template_fits_alert`` only ever narrows the library's "Suggested" flag (which already needs an entity the alert
carries): a vendor template is suggested only for an alert whose source names that vendor, and a Windows or Linux
template is dropped for an alert whose known hosts all run another OS. ``template_fit_score`` decides the flag for a
starter template and ranks the ones that fit: a vendor match first, then a host OS match, then how many of the alert's
entity types the template reads. The library shows the best few on top; every one stays in its scenario group.

PB-4: an alert whose source names only email/identity or network vendors (``NON_ENDPOINT_VENDORS``: Office 365, a
firewall, a WAF…) is not about an endpoint. A Windows, Linux or EDR template written for no vendor of that source is
then not suggested, unless the alert's host OS is known to match it, and even then it scores 0 and ranks after every
other suggestion. Its asset is usually the Wazuh manager that received the event (the collector), never the endpoint.

PB-7: the alert's own detection (its name, ``domain.detection_hints``) can point to a template. ``template_fit_score``
then adds ``DETECTION_MATCH_SCORE`` and waives only the "shares an entity type" condition: every other rule still applies.

PB-8: ``non_endpoint_source`` tells an alert whose source is no endpoint telemetry (a switch's or a router's syslog such as
``DELLSWITCH``, an email or network vendor) from one an agent or an EDR raised (a hand-made ``manual`` alert's source is
unknown). ``services.alert_context`` reads the alert's asset as the collector that received the syslog, not the endpoint,
when no agent of the customer has its name and the source is no vendor whose asset is the device itself
(``asset_may_be_collector``: never Darktrace, UBA or WAF).
"""
from __future__ import annotations

import re
from typing import AbstractSet
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

SCENARIO_PREFIX = "scenario:"
VENDOR_PREFIX = "vendor:"

#: The library's groups, in the order the Templates tab shows them ("other" last).
SCENARIOS: Dict[str, str] = {
    "general": "General",
    "windows": "Windows",
    "linux": "Linux",
    "edr": "EDR vendors",
    "email-identity": "Email & identity",
    "network": "Network",
    "other": "Other",
}

#: A vendor's label and the names an alert's source may give it (matched as whole words, case-insensitively).
VENDORS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "crowdstrike": ("CrowdStrike", ("crowdstrike", "falcon")),
    "defender": ("Microsoft Defender", ("defender", "mde", "microsoft defender", "windows defender")),
    "sentinelone": ("SentinelOne", ("sentinelone", "sentinel one")),
    "carbonblack": ("Carbon Black", ("carbonblack", "carbon black")),
    "huntress": ("Huntress", ("huntress",)),
    "sophos": ("Sophos", ("sophos",)),
    "bitdefender": ("Bitdefender", ("bitdefender", "gravityzone", "gravity zone")),
    "office365": ("Office 365", ("office365", "office 365", "o365", "m365", "microsoft 365")),
    "mimecast": ("Mimecast", ("mimecast",)),
    "duo": ("Duo", ("duo",)),
    "beyondtrust": ("BeyondTrust", ("beyondtrust", "beyond trust")),
    "sonicwall": ("SonicWall", ("sonicwall",)),
    "fortinet": ("Fortinet", ("fortinet", "fortigate")),
    "suricata": ("Suricata", ("suricata",)),
    "waf": ("WAF", ("waf",)),
    "darktrace": ("Darktrace", ("darktrace",)),
    "velociraptor": ("Velociraptor", ("velociraptor", "sigma")),
    "uba": ("UBA", ("uba",)),
}

#: The kind tags a template may carry beside its scenario and vendor tags.
KIND_TAGS: FrozenSet[str] = frozenset(
    {
        "enrichment",
        "triage",
        "response",
        "containment",
        "logic",
        "composition",
        "prompt",
        "phishing",
        "pivot",
        "endpoint",
        "action",
        "shuffle",
        "any-tool",
        "notification",
        "hunt",
        "case",
        "identity",
        "vulnerability",
    },
)

_NON_WORD = re.compile(r"[^a-z0-9]+")


def _words(text: str) -> str:
    """``text`` lower case, every run of other characters one space, padded with a space each side."""
    return f" {_NON_WORD.sub(' ', text.lower()).strip()} "


def scenario_of(tags: Iterable[object]) -> str:
    """The scenario key a template's tags name (case-insensitive); ``other`` when none or an unknown one."""
    for tag in tags or ():
        if isinstance(tag, str) and tag.lower().startswith(SCENARIO_PREFIX):
            key = tag[len(SCENARIO_PREFIX) :].strip().lower()
            if key in SCENARIOS:
                return key
    return "other"


def vendors_of(tags: Iterable[object]) -> FrozenSet[str]:
    """The known vendor keys a template's tags name (case-insensitive)."""
    found = set()
    for tag in tags or ():
        if isinstance(tag, str) and tag.lower().startswith(VENDOR_PREFIX):
            key = tag[len(VENDOR_PREFIX) :].strip().lower()
            if key in VENDORS:
                found.add(key)
    return frozenset(found)


def source_vendors(source: Optional[str]) -> FrozenSet[str]:
    """The vendors an alert's source names: each alias matched as whole words (``crowdstrike_edr`` names CrowdStrike,
    ``s1`` names nothing)."""
    if not isinstance(source, str) or not source.strip():
        return frozenset()
    text = _words(source)
    return frozenset(key for key, (_label, aliases) in VENDORS.items() if any(_words(alias) in text for alias in aliases))


def _os_list(host_os: Optional[Iterable[object]]) -> List[str]:
    return [o.strip().lower() for o in (host_os or ()) if isinstance(o, str) and o.strip()]


def template_fits_alert(tags: Iterable[object], source: Optional[str], host_os: Optional[Iterable[object]]) -> bool:
    """Whether a template written for a vendor or an OS fits an alert with this ``source`` and these host OS names.

    A vendor template fits only an alert whose source names one of its vendors (no source: it doesn't). A
    ``scenario:windows`` template doesn't fit when the alert's known hosts all run something else; a ``scenario:linux``
    one doesn't when they all run Windows or macOS. Unknown OS names never rule a template out."""
    tags = list(tags or ())
    vendors = vendors_of(tags)
    if vendors and not (source_vendors(source) & vendors):
        return False
    scenario = scenario_of(tags)
    systems = _os_list(host_os)
    if scenario == "windows" and systems and not any("windows" in o for o in systems):
        return False
    if scenario == "linux" and systems and all(("windows" in o or "mac" in o or "darwin" in o) for o in systems):
        return False
    return True


#: The entity types an alert launch does not always fill (``services.alert_context.build_alert_context`` gives hosts
#: from the assets and IPs, domains, hashes and URLs from the IOCs; a user only when the alert's stored event data
#: carries one, a CVE never): otherwise the analyst types them in the run inputs. A template that needs one
#: (``needs_entities``) is never suggested for an alert that doesn't carry it, and says so in its description.
TYPED_ONLY_ENTITIES: FrozenSet[str] = frozenset({"user", "cve"})
#: How much a vendor match and a host OS match weigh in ``template_fit_score`` (each entity type shared adds 1).
VENDOR_MATCH_SCORE = 100
OS_MATCH_SCORE = 50
#: PB-7: the alert's detection (its title) names this template (``domain.detection_hints``). Above a vendor match plus an OS
#: match plus every entity type, so the detection's own template ranks first.
DETECTION_MATCH_SCORE = 200
#: PB-7: a template the title names in passing (``detection_hints.GENERIC_DETECTION_SLUGS``, e.g. PowerShell, the
#: launcher of most Windows detections): still above a vendor match plus an OS match plus every entity type, but below a
#: specific template the same title names, so the specific one ranks first.
DETECTION_GENERIC_MATCH_SCORE = 175
#: Words of an OS name that say Linux (an unknown name never counts as a match).
LINUX_OS_WORDS: Tuple[str, ...] = (
    "linux",
    "ubuntu",
    "debian",
    "centos",
    "red hat",
    "rhel",
    "fedora",
    "suse",
    "alma",
    "rocky",
    "amazon",
    "oracle",
)


#: PB-4: vendors whose alerts are about mail, identity or the network, never an endpoint's own telemetry. An alert whose
#: source names only these is "off-endpoint".
NON_ENDPOINT_VENDORS: FrozenSet[str] = frozenset(
    {"office365", "mimecast", "duo", "beyondtrust", "uba", "sonicwall", "fortinet", "suricata", "waf", "darktrace"},
)
#: The scenarios written for an endpoint.
ENDPOINT_SCENARIOS: FrozenSet[str] = frozenset({"windows", "linux", "edr"})


#: Words of a source that name endpoint telemetry (an agent or an OS log), so a source naming one beside an email or
#: network vendor (``wazuh office365``) is never off-endpoint.
_ENDPOINT_SOURCE_WORDS: Tuple[str, ...] = ("wazuh", "sysmon", "windows", "linux", "osquery", "auditd")


#: PB-8: the vendors whose alerts come from an endpoint agent (EDR, Velociraptor): an alert naming one is endpoint telemetry.
ENDPOINT_VENDORS: FrozenSet[str] = frozenset(VENDORS) - NON_ENDPOINT_VENDORS
#: PB-8: endpoint products ``VENDORS`` has no template for (CoPilot's Trellix integration among them; PB-9 made Bitdefender
#: a vendor, an endpoint one through ``ENDPOINT_VENDORS``) and words that say an endpoint agent raised the alert, matched as
#: whole words: a source naming one is endpoint telemetry.
_ENDPOINT_PRODUCT_WORDS: Tuple[str, ...] = (
    "trellix",
    "mcafee",
    "fireeye",
    "eset",
    "kaspersky",
    "symantec",
    "cylance",
    "cybereason",
    "malwarebytes",
    "webroot",
    "cortex",
    "edr",
    "xdr",
    "endpoint",
    "antivirus",
    "agent",
)
#: PB-8: source words that say nothing about where an alert came from (an analyst's hand-made alert): a source made only of
#: these is unknown, never off-endpoint.
_UNKNOWN_SOURCE_WORDS: FrozenSet[str] = frozenset({"manual", "copilot", "custom"})
#: PB-8: vendors whose alert names the device it is about as its asset (a Darktrace model breach's device, a UBA entity's
#: host, the WAF's site), never the server that received a log: that asset is never read as a collector.
SUBJECT_DEVICE_VENDORS: FrozenSet[str] = frozenset({"darktrace", "uba", "waf"})


def non_endpoint_source(source: Optional[str]) -> bool:
    """PB-8: whether an alert's source is known not to be endpoint telemetry: a non-blank source naming no endpoint vendor
    (``ENDPOINT_VENDORS``), none of the endpoint telemetry words (``_ENDPOINT_SOURCE_WORDS``: wazuh, sysmon, ...) and no
    other endpoint product (``_ENDPOINT_PRODUCT_WORDS``: trellix, edr, ...). ``DELLSWITCH``, ``office365`` and
    ``sonicwall`` are; ``wazuh``, ``crowdstrike_edr``, ``bitdefender``, a hand-made alert's ``manual`` and a blank or
    missing source (unknown) are not. Pure."""
    if not isinstance(source, str) or not source.strip():
        return False
    if source_vendors(source) & ENDPOINT_VENDORS:
        return False
    text = _words(source)
    if set(text.split()) <= _UNKNOWN_SOURCE_WORDS:
        return False
    return not any(_words(word) in text for word in (*_ENDPOINT_SOURCE_WORDS, *_ENDPOINT_PRODUCT_WORDS))


def asset_may_be_collector(source: Optional[str]) -> bool:
    """PB-8: whether an alert's unenrolled asset may be the server that received its log rather than the device it is
    about: its source is no endpoint telemetry (``non_endpoint_source``) and names no vendor whose asset is the subject
    device (``SUBJECT_DEVICE_VENDORS``: Darktrace, UBA, WAF). Pure."""
    return non_endpoint_source(source) and not (source_vendors(source) & SUBJECT_DEVICE_VENDORS)


def source_off_endpoint(source: Optional[str]) -> bool:
    """Whether every vendor an alert's source names is an email/identity or network vendor. A source that names no
    known vendor, another vendor beside them, or endpoint telemetry (``wazuh office365``) is never off-endpoint. Pure."""
    vendors = source_vendors(source)
    if not vendors or not vendors <= NON_ENDPOINT_VENDORS:
        return False
    text = _words(source or "")
    return not any(_words(word) in text for word in _ENDPOINT_SOURCE_WORDS)


def _endpoint_os_known(scenario: str, systems: List[str]) -> bool:
    """Whether a host's known OS matches an endpoint scenario (EDR: any Windows, Linux or macOS name)."""
    if scenario == "windows":
        return any("windows" in o for o in systems)
    if scenario == "linux":
        return any(any(word in o for word in LINUX_OS_WORDS) for o in systems)
    if scenario == "edr":
        return any("windows" in o or "mac" in o or "darwin" in o or any(word in o for word in LINUX_OS_WORDS) for o in systems)
    return False


def _os_matches(scenario: str, systems: List[str]) -> bool:
    if scenario == "windows":
        return any("windows" in o for o in systems)
    if scenario == "linux":
        return any(any(word in o for word in LINUX_OS_WORDS) for o in systems)
    return False


def template_fit_score(
    tags: Iterable[object],
    needs: Iterable[object],
    template_types: AbstractSet[str],
    alert_types: AbstractSet[str],
    source: Optional[str],
    host_os: Optional[Iterable[object]],
    *,
    detection_match: bool = False,
    detection_generic: bool = False,
) -> Optional[int]:
    """How well a starter template fits an alert, or ``None`` when it doesn't (it isn't suggested).

    It fits when ``template_fits_alert`` holds, it reads at least one entity type the alert carries (``template_types``:
    the types its blocks bind), it gets every type it ``needs`` and a Windows or Linux template has a host to work on.
    A template written for the alert's own vendor counts its ``needs`` as given: its description tells the analyst to
    type them in the run inputs, and it is the template for that alert. The score: ``VENDOR_MATCH_SCORE`` when the
    alert's source names one of its vendors, ``OS_MATCH_SCORE`` when a Windows or Linux template matches a host's known
    OS, plus one per entity type shared.

    PB-7: ``detection_match`` (the alert's name points to this template, ``domain.detection_hints``) waives only the
    "reads at least one entity type the alert carries" condition and adds ``DETECTION_MATCH_SCORE``. It never makes an
    unfitting template fit: the vendor, OS, ``needs`` and host rules hold, and PB-4's off-endpoint template stays at 0
    (no bonus). ``detection_generic`` (the template is one a title names in passing) makes the bonus
    ``DETECTION_GENERIC_MATCH_SCORE`` instead. Pure."""
    tags = list(tags or ())
    if not template_fits_alert(tags, source, host_os):
        return None
    vendor_match = bool(vendors_of(tags) & source_vendors(source))
    needs = {n for n in needs or () if isinstance(n, str)}
    given = set(alert_types) | (needs if vendor_match else set())
    shared = set(template_types) & given
    if not needs <= given or not (shared or detection_match):
        return None
    scenario = scenario_of(tags)
    if scenario in ("windows", "linux") and "host" not in alert_types:
        return None
    if scenario in ENDPOINT_SCENARIOS and not vendor_match and source_off_endpoint(source):
        # PB-4: an email/identity or network alert is not about an endpoint: an endpoint template is suggested only when
        # a host's OS is known to match it, and then ranked after every other suggestion.
        return 0 if _endpoint_os_known(scenario, _os_list(host_os)) else None
    score = len(shared)
    if detection_match:
        score += DETECTION_GENERIC_MATCH_SCORE if detection_generic else DETECTION_MATCH_SCORE
    if vendor_match:
        score += VENDOR_MATCH_SCORE
    if _os_matches(scenario, _os_list(host_os)):
        score += OS_MATCH_SCORE
    return score


def template_fit_reason(
    tags: Iterable[object],
    template_types: AbstractSet[str],
    alert_types: AbstractSet[str],
    source: Optional[str],
    host_os: Optional[Iterable[object]],
) -> Tuple[Optional[str], List[str]]:
    """Why a template ``template_fit_score`` suggests fits its alert, as ``(reason, entity types)``: ``source`` (it is
    written for the alert's own vendor), ``os`` (a host's known OS is the template's), else ``entities`` with the alert's
    entity types its blocks read, sorted. The strongest reason first, as the score ranks them; the alert's own detection is
    ``detection_match``, said apart. Only for a suggested template: it never decides whether one fits. Pure."""
    tags = list(tags or ())
    if vendors_of(tags) & source_vendors(source):
        return "source", []
    if _endpoint_os_known(scenario_of(tags), _os_list(host_os)):
        return "os", []
    shared = sorted(set(template_types) & set(alert_types))
    return ("entities", shared) if shared else (None, [])


# --- what a template needs set up (PB-1, owner 2026-12-04) -----------------------------------------------------------

#: Which integration each block type needs before it can run. Blocks that only read or write CoPilot's own data
#: (alerts, cases, logic) need nothing and are absent.
_BLOCK_NEEDS: Dict[str, str] = {
    "virustotal_ioc": "VirusTotal",
    "opencti_ioc": "OpenCTI",
    "socfortress_intel": "SOCFortress Threat Intel",
    "epss_cve": "internet access for EPSS",
    "event_search": "the customer's event source",
    "agent_info": "Wazuh",
    "agent_vulnerabilities": "Wazuh",
    "agent_sca": "Wazuh",
    "agent_packages": "Wazuh",
    "velociraptor_collect": "Velociraptor",
    "velociraptor_quarantine": "Velociraptor",
    "velociraptor_command": "Velociraptor",
    "copilot_action": "CoPilot Actions",
}
#: The prefix of a Shuffle block's ``app_id`` that names the customer's tool by its category (``category:EDR``).
_CATEGORY_REF = "category:"
#: The prefix of a Shuffle block's ``app_id`` that names one Shuffle app (``name:Microsoft_Teams``).
_NAME_REF = "name:"


def _shuffle_need(node: Dict[str, object]) -> str:
    """What a Shuffle block needs, in words: the customer's tool for a category, a named app, or a workflow."""
    inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
    app_id = inputs.get("app_id") if isinstance(inputs, dict) else None
    if isinstance(app_id, str) and app_id.startswith(_CATEGORY_REF):
        category = app_id[len(_CATEGORY_REF) :]
        article = "an" if category[:1].lower() in ("a", "e", "i", "o", "u") else "a"  # the frontend's toolNeededText rule
        return f"{article} {category} app in the customer's Shuffle organization"
    if isinstance(app_id, str) and app_id.startswith(_NAME_REF):
        return f"the {app_id[len(_NAME_REF):].replace('_', ' ')} app in the customer's Shuffle organization"
    if str(node.get("type", "")).startswith("shuffle_workflow"):
        return "a workflow in the customer's Shuffle organization"
    return "the customer's Shuffle organization"


def integrations_needed(graph: object) -> List[str]:
    """The integrations a template's blocks need, in the order they first appear, each once. Pure; an unreadable
    graph needs nothing."""
    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    out: List[str] = []
    for node in nodes if isinstance(nodes, list) else ():
        if not isinstance(node, dict):
            continue
        kind = str(node.get("type", ""))
        need = _shuffle_need(node) if kind.startswith("shuffle_") else _BLOCK_NEEDS.get(kind)
        if need and need not in out:
            out.append(need)
    return out


def needs_sentence(graph: object) -> str:
    """``Needs: VirusTotal, OpenCTI and Velociraptor.`` for a template's description, or ``Needs nothing beyond
    CoPilot.`` when its blocks use only CoPilot's own data."""
    needs = integrations_needed(graph)
    if not needs:
        return "Needs nothing beyond CoPilot."
    listed = needs[0] if len(needs) == 1 else ", ".join(needs[:-1]) + " and " + needs[-1]
    return f"Needs: {listed}."
