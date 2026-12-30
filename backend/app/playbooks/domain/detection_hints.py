"""PB-7: which starter templates an alert's own detection (its name) points to. Pure, no I/O.

The library ranks the suggested templates by how well they fit an alert (``domain.scenarios.template_fit_score``). The
entity types an alert carries say little about what it is *about*: a ``rundll32`` alert and a lateral-movement alert both
carry a host and a user. Its name does. ``DETECTION_HINTS`` maps a starter template's slug to title patterns; a match adds
``scenarios.DETECTION_MATCH_SCORE`` to that template's score, so the detection's own template ranks first.

A hint only ranks: it never makes an unfitting template fit. The vendor, host OS, ``needs`` and host rules and PB-4's
off-endpoint rule still apply; a hint only waives the "shares an entity type with the alert" condition.

Hints are keyed by slug, so no template file changes (a test checks every key is a real slug). An alert name is untrusted:
it is cut to ``MAX_ALERT_NAME_CHARS`` before matching, never echoed, and every pattern is compiled once, case-insensitive,
word-bounded, with bounded gaps only (``.{0,64}?``): never ``.*``, ``.+`` or a nested quantifier.

Two refinements keep the order honest when a title names more than one thing. ``DETECTION_EXCLUSIONS`` drops a slug when
the title also names something that is not its concern (an SSH or VPN brute force is never the Windows logon template's).
``GENERIC_DETECTION_SLUGS`` are the templates a title names in passing (PowerShell launches most Windows detections; a
Sigma rule or an outbound connection says little): they get ``scenarios.DETECTION_GENERIC_MATCH_SCORE``, so a specific
template the same title names (ransomware, LSASS, LOLBin) ranks first, never deciding on a display name.

PB-8: a login failure or brute force on a switch, router, firewall or "network device" is the network device template's,
never the Windows logon template's (a Windows, 4625/4740 or RDP title stays the Windows logon template's).

PB-9: Bitdefender GravityZone detections, Wazuh file integrity (syscheck) changes (one hint for the Windows and the Linux
template: the host OS rule picks the right one, and a title naming the other OS or a registry key cancels the wrong one),
Wazuh rootcheck findings, and Office 365 OAuth consents, admin role assignments and MFA method changes.
"""
from __future__ import annotations

import re
import time
from re import _constants as _regex_constants
from re import _parser as _regex_parser
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import Mapping
from typing import Optional
from typing import Pattern
from typing import Set
from typing import Tuple

import regex

_MAXREPEAT = _regex_constants.MAXREPEAT

#: An alert name is cut to this many characters before it is matched.
MAX_ALERT_NAME_CHARS = 512


def _p(*patterns: str) -> Tuple[Pattern[str], ...]:
    return tuple(re.compile(x, re.IGNORECASE) for x in patterns)


#: PB-8: the network devices a login-failure title may name, and what a login failure reads like in one.
_DEVICE = r"(switch(es)?|routers?|firewalls?|network devices?)"
_AUTH_FAILURE = r"(auth(entication)?|log[- ]?(in|on)) failures?"
_FAILED_AUTH = r"failed (log[- ]?(in|on)s?|auth\w*)"
#: PB-9: what a Wazuh file integrity (syscheck) title reads like, for both FIM templates.
_FIM = (
    r"\bsyscheck",
    r"\bfile integrity\b",
    r"\bfim\b",
    r"\bintegrity checksum changed\b",
    r"\bfile added to the system\b",
    r"\bfile deleted\b",  # Wazuh rule 553, "File deleted."
)

#: Starter template slug -> the alert-name patterns that say the alert is about what that template investigates.
DETECTION_HINTS: Dict[str, Tuple[Pattern[str], ...]] = {
    "lolbin-execution-triage": _p(
        r"\b(rundll32|regsvr32|mshta|certutil|bitsadmin|msbuild|installutil|wmic|cscript|wscript|lolbins?|lolbas)\b",
        r"\bliving[- ]off[- ]the[- ]land\b",
    ),
    "windows-credential-access-lsass": _p(r"\blsass\b", r"\bmimikatz\b", r"\bsekurlsa\b", r"\bcredential[- ]dump", r"\bprocdump\b"),
    "windows-ransomware-precursor": _p(r"\bshadow ?cop", r"\bvssadmin\b", r"\bwbadmin\b", r"\bransom", r"\bbcdedit\b"),
    "windows-suspicious-powershell": _p(
        r"\bpowershell\b",
        r"\bpwsh\b",
        r"\bencodedcommand\b",
        r"(?<![\w-])-enc\b",
        r"\bscript ?block\b",
    ),
    "windows-persistence-review": _p(
        r"\brun ?keys?\b",
        r"\bscheduled tasks?\b",
        r"\bschtasks\b",
        r"\bnew service\b",
        r"\bservice (was )?(installed|created)\b",
        r"\bautoruns?\b",
        r"\bstartup folder\b",
    ),
    "linux-ssh-brute-force": _p(
        r"\bsshd\b",
        r"\bssh\b.{0,64}?\b(brute|failed|failure|invalid)",
        r"\b(brute|failed|invalid)\b.{0,64}?\bssh\b",
    ),
    "windows-logon-brute-force": _p(
        r"\b4625\b",
        r"\b4740\b",
        r"\blogon failures?\b",
        r"\bfailed logons?\b",
        r"\bbrute[- ]?force\b",  # cancelled when the title says SSH or VPN (``DETECTION_EXCLUSIONS``)
        r"\baccount lock",
        r"\brdp\b",
    ),
    "rmm-remote-access-tool": _p(
        r"\b(anydesk|teamviewer|screenconnect|connectwise control|splashtop|atera|rustdesk|meshagent|remote access tools?|rmm)\b",
    ),
    # Bare "audit log" is deliberately not a hint here: an Office 365 "Exchange admin audit log" alert is not about a
    # Windows log being cleared. 5001 is a common port, so it counts only after "event", "event id" or "eid".
    "windows-log-cleared-av-tampering": _p(
        r"\b1102\b",
        r"\b(event |security |audit )?logs? (was |were )?cleared\b",
        r"\bdefender\b.{0,48}?\b(disabled|tamper\w*|turned off)",
        r"\b(antivirus|av) (disabled|tamper\w*)",
        r"\b(event ?(id)?|eid)\W{0,3}5001\b",
    ),
    "o365-suspicious-sign-in": _p(
        r"\bimpossible travel\b",
        r"\b(suspicious|risky|unusual|anomalous) sign[- ]?ins?\b",
        r"\bsign[- ]?ins? from\b",
    ),
    "o365-malicious-inbox-rule": _p(
        r"\binbox rules?\b",
        r"\b(new|set)-inboxrule\b",
        r"\bmail(box)? forwarding\b",
        r"\bforwarding rules?\b",
        r"\bexchange admin\b",
        r"\bmailbox audit\b",  # lab alert 104: "Events from an Exchange mailbox audit log for actions that ..."
    ),
    "o365-mass-download": _p(r"\bmass (file )?download", r"\bbulk download"),
    "windows-lateral-movement": _p(
        r"\blateral movement\b",
        r"\bpsexec\b",
        r"\bwmiexec\b",
        r"\bsmbexec\b",
        r"\bpass[- ]the[- ](hash|ticket)\b",
    ),
    "windows-account-manipulation": _p(
        r"\b4720\b",
        r"\b4728\b",
        r"\b4732\b",
        r"\bnew (local )?(admin|user|account)\b",
        r"\badded to (the )?(local )?administrators\b",
    ),
    "windows-malicious-document": _p(r"\bmacros?\b", r"\b(office|word|excel) (document|process)\b", r"\bwinword\b"),
    "firewall-vpn-auth-failures": _p(r"\b(ssl[- ]?)?vpn\b.{0,48}?\b(fail\w*|brute|spray\w*|login|logon)", r"\bpassword spray"),
    "internal-port-scan": _p(r"\bport ?scan", r"\bnmap\b", r"\bnetwork scan"),
    "waf-attack-block": _p(r"\bwaf\b", r"\bsql injection\b", r"\bxss\b", r"\bweb attack\b"),
    "suricata-ids-triage": _p(r"\bsuricata\b", r"\bET (MALWARE|TROJAN|EXPLOIT|SCAN|POLICY)\b"),
    "phishing-triage": _p(r"\bphish", r"\bmalicious (email|attachment|link)\b"),
    "critical-vulnerability-on-host": _p(r"\bCVE-\d{4}-\d{4,}\b", r"\bvulnerabilit(?:y|ies)\b"),
    "velociraptor-sigma-follow-up": _p(r"\bsigma\b"),
    "uba-anomalous-user": _p(r"\buba\b", r"\buser behaviou?r\b", r"\banomalous user\b"),
    "duo-mfa-fatigue": _p(r"\bmfa (fatigue|bombing|push)", r"\bpush (bombing|fatigue|spam)"),
    "linux-reverse-shell": _p(
        r"\breverse shell\b",
        r"\b(ncat|netcat|socat)\b",
        r"\bnc\b.{0,48}?\b(shell|listen\w*|reverse)\b",
        r"/dev/tcp/",
    ),
    "linux-persistence-review": _p(r"\bcron(tab)?\b", r"\bsystemd (unit|service|timer)\b", r"\bauthorized_keys\b"),
    # lab alert 182 writes "command-and-control"
    "c2-beacon-triage": _p(r"\bbeacon", r"\bc2\b", r"\bcommand[- ]and[- ]control\b", r"\bcobalt ?strike\b"),
    "darktrace-model-breach": _p(r"\bmodel breach\b"),
    "beyondtrust-session-review": _p(r"\bbeyondtrust\b", r"\bremote support session\b"),
    "mimecast-phishing-with-case": _p(r"\bmimecast\b"),
    "windows-suspicious-connection": _p(
        r"\b(suspicious|outbound|unusual) (network )?connection\b",
        r"\b(network )?connection to (an? )?(uncommon|unusual|rare) port\b",  # lab alert 151 (Sysmon event 3)
    ),
    # lab alert 148: "Sysmon - Event 1: Process creation Unapproved Software ..." carries the binary's sha256
    "hash-triage": _p(r"\bunapproved software\b", r"\bunsigned (binary|executable)\b", r"\bmalicious (file|hash)\b"),
    "network-device-auth-failures": _p(
        rf"\b{_DEVICE}\b.{{0,64}}?\b{_AUTH_FAILURE}\b",
        rf"\b{_AUTH_FAILURE}\b.{{0,64}}?\b{_DEVICE}\b",
        rf"\b{_DEVICE}\b.{{0,64}}?\b{_FAILED_AUTH}\b",
        rf"\b{_FAILED_AUTH}\b.{{0,64}}?\b{_DEVICE}\b",
        rf"\b{_DEVICE}\b.{{0,64}}?\bbrute[- ]?forc",
        rf"\bbrute[- ]?forc\w*\b.{{0,64}}?\b{_DEVICE}\b",
    ),
    "bitdefender-detection-triage": _p(r"\bbitdefender\b", r"\bgravity ?zone\b"),
    "wazuh-fim-change-triage-windows": _p(*_FIM, r"\bregistry (key|value)\b.{0,48}?\b(integrity|added|deleted)\b"),
    "wazuh-fim-change-triage-linux": _p(*_FIM),
    "linux-rootcheck-anomaly": _p(
        r"\brootcheck\b",
        r"\brootkits?\b",
        r"\bhidden (process(es)?|ports?)\b",
        r"\bhidden from /?proc\b",
        r"\btrojaned\b",
    ),
    "o365-oauth-consent-or-mfa-change": _p(
        r"\bconsent(ed)?\b",
        r"\boauth\w*",  # also "Add OAuth2PermissionGrant."
        r"\b(delegated )?permission grants?\b",
        r"\b(admin )?role assignments?\b",
        r"\badd(ed)? member to (a )?role\b",
        r"\bmfa (methods?|registration)\b",
        r"\bsecurity info\b",  # "User registered security info", "User deleted security info"
        r"\bstrong ?authentication\w*",  # "Disable Strong Authentication.", StrongAuthenticationMethod
    ),
}


#: Slug -> title patterns that cancel its hint: the title is about something that template does not investigate.
DETECTION_EXCLUSIONS: Dict[str, Tuple[Pattern[str], ...]] = {
    # An SSH or VPN brute force is the Linux SSH or the firewall VPN template's, never the Windows logon template's.
    "windows-logon-brute-force": _p(
        r"\bsshd?\b",
        r"\bvpn\b",
        # PB-8: a switch, router or network device login failure is the network device template's. A firewall is not
        # listed: "RDP brute force blocked by the firewall" is still a Windows logon.
        r"\b(switch(es)?|routers?|network devices?)\b",
    ),
    # PB-8: a VPN login failure is the firewall VPN template's; a Windows title (Windows Firewall, 4625, RDP) is a Windows
    # logon.
    "network-device-auth-failures": _p(r"\bvpn\b", r"\bwindows\b", r"\b(4625|4740|rdp)\b"),
    # PB-9: a registry or Windows title is the Windows FIM template's, a Linux title the Linux one's (the host OS rule
    # already drops the wrong one when the host's OS is known).
    "wazuh-fim-change-triage-linux": _p(r"\bregistry\b", r"\bwindows\b"),
    "wazuh-fim-change-triage-windows": _p(r"\blinux\b"),
}

#: Templates a title names in passing: ranked below a specific template the same title names
#: (``scenarios.DETECTION_GENERIC_MATCH_SCORE``).
GENERIC_DETECTION_SLUGS: FrozenSet[str] = frozenset(
    {"windows-suspicious-powershell", "windows-suspicious-connection", "velociraptor-sigma-follow-up"},
)


#: #1473: a template file's own title rules (``detections.alert_titles``, ``services/template_files.py``): how many, how
#: long, and how much one may repeat. They are regexes read from a GitHub repo (a customer's own among them) and run on
#: every alert's title, so a rule that could take long is refused: no unbounded repeat; no repeat, optional piece or
#: choice inside a repeat (each pass can then match the same text in several ways: ``(?:\w|\w\w){0,40}!`` ran for over 20
#: seconds on a title of 40 characters); no backreference; and the bounds of its repeats multiplied together at most
#: ``MAX_TITLE_RULE_REPEAT`` (``.{0,64}?`` twice and a ``\w{0,8}``). No check of a rule's text finds every slow one, so
#: they also run against the clock (``templates_naming``).
MAX_TITLE_RULES = 40
MAX_TITLE_RULE_CHARS = 400
MAX_TITLE_RULE_REPEAT = 64 * 64 * 8

#: #1473: how long one title rule may run on one alert's title, and all of them together. The 2,597 rules of SOCFortress's
#: repo take about 3 ms together, the slowest 0.3 ms.
TITLE_RULE_SECONDS = 0.01
TITLE_RULES_SECONDS = 0.5


def _repeat_cost(parsed: Any, inside: bool = False) -> int:
    """The bounds of a parsed rule's repeats multiplied together (a choice counts its costliest branch). Raises
    ``ValueError`` for a repeat with no bound, for a repeat, an optional piece or a choice inside a repeat, and for a
    backreference."""
    cost = 1
    for op, value in parsed:
        name = str(op)
        if name in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"):
            _low, high, sub = value
            if high is _MAXREPEAT or inside:
                raise ValueError("repeat")
            cost *= max(1, int(high)) * _repeat_cost(sub, int(high) > 1)
        elif name == "SUBPATTERN":
            cost *= _repeat_cost(value[-1], inside)
        elif name == "ATOMIC_GROUP":
            cost *= _repeat_cost(value, inside)
        elif name == "BRANCH":
            if inside:
                raise ValueError("choice")
            cost *= max(_repeat_cost(branch) for branch in value[1])
        elif name in ("ASSERT", "ASSERT_NOT"):
            cost *= _repeat_cost(value[1], inside)
        elif name.startswith("GROUPREF"):
            raise ValueError("backreference")
    return cost


def compile_title_rule(rule: object) -> Optional[regex.Pattern]:
    """A template file's title rule, compiled ignoring case, or ``None`` when it isn't one CoPilot will run. Compiled by
    ``regex``, which reads it as ``re`` does and can be stopped (``templates_naming``)."""
    if not isinstance(rule, str) or not rule.strip() or len(rule) > MAX_TITLE_RULE_CHARS:
        return None
    try:
        if _repeat_cost(_regex_parser.parse(rule)) > MAX_TITLE_RULE_REPEAT:
            return None
        return regex.compile(rule, regex.IGNORECASE)
    except (re.error, regex.error, ValueError, OverflowError, RecursionError):
        return None


def templates_naming(title: str, rules: Mapping[str, Iterable[regex.Pattern]]) -> Tuple[Set[str], Set[str]]:
    """#1473: the keys of ``rules`` (library ids) with a rule that matches ``title``, and the keys that got no answer. A
    rule is stopped after ``TITLE_RULE_SECONDS`` and the whole call after ``TITLE_RULES_SECONDS``, so one repo's slow rule
    costs its own template's suggestion, never the backend. Run it in a thread (``run_blocking``), which lets the event
    loop in between two rules. ``concurrent=False``: by default ``regex`` lets go of the interpreter in every search and
    then waits to get it back, and on a busy backend the real rules took 2.4 s instead of 3 ms."""
    found: Set[str] = set()
    unanswered: Set[str] = set()
    if not title:
        return found, unanswered
    end = time.monotonic() + TITLE_RULES_SECONDS
    for key, patterns in rules.items():
        stopped = False
        for pattern in patterns:
            left = end - time.monotonic()
            if left <= 0:
                stopped = True
                break
            try:
                if pattern.search(title, timeout=min(left, TITLE_RULE_SECONDS), concurrent=False):
                    found.add(key)
                    break
            except TimeoutError:
                stopped = True
        if stopped and key not in found:
            unanswered.add(key)
    return found, unanswered


#: "Event 1", "event ID 4625", "EventID: 10", "EID 4104", "(4688)": the numbers a title names as event IDs. Bounded.
_TITLE_EVENT_ID = re.compile(r"\b(?:event ?(?:id)?|eid)[\s:#-]{0,3}(\d{1,5})\b|\((\d{1,5})\)", re.IGNORECASE)


def title_event_ids(title: Optional[str]) -> FrozenSet[str]:
    """The event IDs an alert title names (``_TITLE_EVENT_ID``), leading zeros dropped; empty for no title."""
    if not title:
        return frozenset()
    found = set()
    for m in _TITLE_EVENT_ID.finditer(str(title)[:MAX_ALERT_NAME_CHARS]):
        number = m.group(1) or m.group(2)
        found.add(str(int(number)))
    return frozenset(found)


def detection_slugs(alert_name: object) -> FrozenSet[str]:
    """The starter template slugs whose patterns match the alert's name (cut to ``MAX_ALERT_NAME_CHARS``), less those
    ``DETECTION_EXCLUSIONS`` cancels. Anything but a non-blank string matches nothing. Pure."""
    if not isinstance(alert_name, str) or not alert_name.strip():
        return frozenset()
    text = alert_name[:MAX_ALERT_NAME_CHARS]
    return frozenset(
        slug
        for slug, patterns in DETECTION_HINTS.items()
        if any(p.search(text) for p in patterns) and not any(p.search(text) for p in DETECTION_EXCLUSIONS.get(slug, ()))
    )
