"""Build the entity context the Response Builder pre-fills from an alert.

Launched from an alert, the builder needs the alert's entities — host, IP, domain, hash, URL — with
where each came from, plus the alert's hosts as Velociraptor targets. This reads the access-checked
alert (``get_alert_by_id`` applies tag access; the caller's customer access is re-checked here) and
turns its assets and IOCs into typed, deduplicated entities **with provenance**. It invents nothing:
an entity exists only if the alert carries it.

A ``user``, a ``hash`` and an ``ip`` are also read from the alert's stored event data
(``incident_management_alertcontext.context``, one best-effort query) when the event carries one: a
Sysmon/Windows event's user or SHA256, an Office 365 event's ``UserId``, a source IP. Placeholders (SYSTEM,
service accounts, machine accounts, ``-``) and malformed values are dropped, never cut short. IOC provenance
wins on a duplicate.

An asset with agent id ``000`` is the Wazuh manager that received or forwarded the event (Office 365, syslog):
it is the collector, never the endpoint, so it is never a ``host`` entity and is listed with
``role="collector"``.

PB-8: an alert from a source that is no endpoint telemetry (``domain.scenarios.non_endpoint_source``: a switch's syslog
such as ``DELLSWITCH``, a firewall, Office 365) names as its asset the server that received the syslog (a Graylog node),
not the device. Such an asset is a collector too when it names no agent or Velociraptor id of its own and no ``agents``
row of the alert's customer has its name (the same one query as the OS lookup), or when it is the deployment's own
Graylog, Graylog-Network or Wazuh manager (the hosts in those connectors' URLs). An endpoint source (wazuh, sysmon, an
EDR, Bitdefender, Trellix), a hand-made ``manual`` alert and a vendor whose asset is the device the alert is about
(Darktrace, UBA, WAF: ``scenarios.asset_may_be_collector``) keep their asset as a host even when unenrolled. A collector
is never a ``host`` entity (so no template binds it as a change target; an unenrolled one has no ``agents`` row a change
could resolve) and has no OS for the library. For every source that is no endpoint telemetry the IPv4/IPv6 addresses in
the alert's title are read as ``ip`` entities too (``title_ips``: at most ``TITLE_IPS_MAX``, source ``title``; a version
number and a word such as ``bad::`` are not), after the IOCs and the event data fields (``data_srcip``, ``srcip``,
``src_ip``, ``source_ip``), so their provenance wins on a duplicate.

PB-10: an IOC value is the event's own text (ingest copies it from an event field an attacker may choose: a URL in a
phishing mail, a domain in a DNS log), and an entity is trusted (``domain/taint.py``). So every IOC value and every asset
name goes through ``_clean`` (hidden characters, the length cap) and each IOC through a shape check by type
(``ioc_entity_value``: an IP through ``ipaddress``, a hash as 32, 40 or 64 hex digits, a domain as ASCII host-name
labels, a URL as http/https with a host and none of whitespace, quotes, backticks or shell metacharacters). What fails is
dropped, never escaped; ``alert_entity_values`` (launch provenance) applies the same rules.
"""
from __future__ import annotations

import ipaddress
import re
import unicodedata
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple
from urllib.parse import urlsplit

from fastapi import HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.incidents.services.alert_severity import severity_of
from app.incidents.services.db_operations import get_alert_by_id
from app.middleware.customer_access import customer_access_handler
from app.playbooks.domain.detection_hints import MAX_ALERT_NAME_CHARS
from app.playbooks.domain.errors import exception_chain_names
from app.playbooks.domain.nodes import HOST_ACCESS_REFUSED
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.nodes import NodeContext
from app.playbooks.domain.nodes import NodeResult
from app.playbooks.domain.nodes import is_collector_agent
from app.playbooks.domain.nodes import require_host
from app.playbooks.domain.scenarios import asset_may_be_collector
from app.playbooks.domain.scenarios import non_endpoint_source
from app.playbooks.schema.playbooks import AlertContextAsset
from app.playbooks.schema.playbooks import AlertContextOut
from app.playbooks.schema.playbooks import AlertEntityOut
from app.playbooks.schema.playbooks import EntityRef
from app.playbooks.schema.playbooks import PlaybookGraph

#: IOC vocabulary (``AlertIocValue``) -> the builder's entity-type key.
_IOC_ENTITY_TYPE = {"IP": "ip", "DOMAIN": "domain", "HASH": "hash", "URL": "url"}

#: Event-data fields a user is read from. ``targetUserName`` is left out on purpose: on a failed logon it is
#: whatever the attacker typed, not an account that exists.
_CONTEXT_USER_FIELDS = ("data_win_eventdata_user", "data_win_eventdata_subjectUserName", "data_office365_UserId")
#: A SHA256 stored on its own, and Sysmon's ``SHA1=…,MD5=…,SHA256=…,IMPHASH=…`` list.
_CONTEXT_HASH_FIELD = "sha256"
_HASHES_FIELD = "data_win_eventdata_hashes"
_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_SHA256_PART = re.compile(r"(?i)(?:^|,)\s*SHA256=([0-9a-f]{64})\s*(?=,|$)")
_CONTEXT_IP_FIELDS = ("data_srcip", "srcip", "src_ip", "source_ip")
#: Accounts that are the operating system or a pipeline, never a person to look up (compared lowercased, on the whole
#: value and on the account part after the last backslash).
_USER_PLACEHOLDERS = frozenset(
    {
        "system",
        "local service",
        "network service",
        "local system",
        "anonymous logon",
        "threatintel",
        "-",
        "n/a",
        "none",
        "null",
        "unknown",
    },
)
_USER_PLACEHOLDER_PREFIXES = ("nt authority\\", "nt service\\", "window manager\\", "font driver host\\")
#: Well-known SIDs of the system's own accounts (anonymous, SYSTEM, LOCAL SERVICE, NETWORK SERVICE).
_PLACEHOLDER_SIDS = frozenset({"s-1-5-7", "s-1-5-18", "s-1-5-19", "s-1-5-20"})
#: Longer values are dropped, never cut short.
CONTEXT_VALUE_MAX = 256
#: At most this many event-context rows are read for one alert (the newest), and at most this many entities added.
CONTEXT_ROWS_MAX = 20
CONTEXT_ENTITIES_MAX = 20
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
#: The only user shapes read from event data: ``name``, ``DOMAIN\name`` or a UPN, each part starting with a letter or
#: digit and made of letters, digits, ``.``, ``_``, ``-`` and spaces (no ``%``, ``&``, ``$``, quotes, brackets or
#: backticks). Event data is the endpoint's own text and an entity is trusted (``domain/taint.py``), so anything a shell
#: or a command template could read as syntax is dropped, never escaped.
_ACCOUNT_PART = r"[A-Za-z0-9][A-Za-z0-9._ -]{0,127}"
_USER_ACCOUNT = re.compile(rf"(?:{_ACCOUNT_PART}\\)?{_ACCOUNT_PART}")
_USER_UPN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}@[A-Za-z0-9][A-Za-z0-9.-]{0,127}")
#: An Office 365 event about a failed sign-in: its ``UserId`` is whatever account the sign-in tried (a password sprayer
#: chooses it), so it is never read, as ``targetUserName`` is never read for a failed Windows logon.
_O365_USER_FIELD = "data_office365_UserId"
_O365_FAILED_OPERATION_WORDS = ("loginfailed", "logonfailed", "signinfailed")
_O365_FAILED_STATUSES = frozenset({"failed", "failure", "false"})


def _clean(value: Any) -> Optional[str]:
    """A context value as text, or ``None``: only a string, stripped, at most ``CONTEXT_VALUE_MAX`` characters (a longer
    one is dropped, not cut short), with no control, format or separator character (bidi overrides, zero-width)."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > CONTEXT_VALUE_MAX:
        return None
    if any(unicodedata.category(ch) in _HIDDEN_CATEGORIES for ch in text):
        return None
    return text


def _is_placeholder_user(value: str) -> bool:
    lowered = value.lower()
    account = lowered.rsplit("\\", 1)[-1]
    if lowered in _USER_PLACEHOLDERS or account in _USER_PLACEHOLDERS or not account:
        return True
    if lowered.startswith(_USER_PLACEHOLDER_PREFIXES):
        return True
    if lowered.endswith("$"):  # a machine account
        return True
    return lowered in _PLACEHOLDER_SIDS


def _is_account_shaped(value: str) -> bool:
    """True when a user value is a plain account name, ``DOMAIN\\name`` or a UPN (see ``_USER_ACCOUNT``)."""
    return bool(_USER_ACCOUNT.fullmatch(value) or _USER_UPN.fullmatch(value))


def _o365_failed_sign_in(context: dict) -> bool:
    """True when an Office 365 event records a failed sign-in (its operation, result status or logon error says so)."""
    operation = context.get("data_office365_Operation")
    if isinstance(operation, str) and any(word in operation.lower() for word in _O365_FAILED_OPERATION_WORDS):
        return True
    status = context.get("data_office365_ResultStatus")
    if isinstance(status, str) and status.strip().lower() in _O365_FAILED_STATUSES:
        return True
    error = context.get("data_office365_LogonError")
    return isinstance(error, str) and error.strip() not in ("", "-")


def _context_ip(value: str) -> Optional[str]:
    if "%" in value:  # a scoped IPv6 address names an interface of the host, not a peer
        return None
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    # PB-12: a dual-stack service logs an IPv4 client as ``::ffff:203.0.113.5``; ``str()`` of it is the hex form
    # (``::ffff:cb00:7105``), which no event or intel source holds, and the screens below would judge the wrapper. Unwrap.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast:
        return None
    return str(ip)


#: PB-10: an IOC hash: MD5, SHA1 or SHA256 hex digits.
_IOC_HASH = re.compile(r"[0-9a-fA-F]{32}|[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")
#: PB-10: an IOC domain: ASCII host-name labels (a label never holds a dot, so the pattern can't backtrack across them).
_DOMAIN_LABEL = r"[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?"
_IOC_DOMAIN = re.compile(rf"(?:{_DOMAIN_LABEL}\.)*{_DOMAIN_LABEL}\.?")
_IOC_DOMAIN_MAX = 253
#: PB-10: characters an IOC URL never carries (a shell or a command template could read them as syntax).
_URL_FORBIDDEN = frozenset("\"'`;&|$<>\\(){}!")


def _safe_url(text: str) -> bool:
    """PB-10: an IOC URL is ASCII, http or https, names a host (and a readable port), and holds no whitespace, quote,
    backtick or shell metacharacter. Pure."""
    if not text.isascii() or any(ch.isspace() or ch in _URL_FORBIDDEN for ch in text):
        return False
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018 (raises ValueError on a port that isn't a number in range)
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)


def ioc_entity_value(entity_type: str, raw: Any) -> Optional[str]:
    """PB-10: an alert IOC's value as an entity of ``entity_type``, or ``None`` when it isn't one: ``_clean`` first (a
    string, no hidden character, within ``CONTEXT_VALUE_MAX``), then the type's shape (``ip`` through ``_context_ip``,
    ``hash`` hex of 32, 40 or 64 digits, ``domain`` ASCII host-name labels, ``url`` through ``_safe_url``). Dropped,
    never escaped or cut. Pure."""
    text = _clean(raw)
    if text is None:
        return None
    if entity_type == "ip":
        return _context_ip(text)
    if entity_type == "hash":
        return text if _IOC_HASH.fullmatch(text) else None
    if entity_type == "domain":
        return text if len(text) <= _IOC_DOMAIN_MAX and _IOC_DOMAIN.fullmatch(text) else None
    if entity_type == "url":
        return text if _safe_url(text) else None
    return None


def _ioc_type(ioc: Any) -> str:
    """An alert IOC's type, upper-cased (an enum's value or a plain string). Pure."""
    return str(getattr(getattr(ioc, "type", None), "value", getattr(ioc, "type", None)) or "").upper()


def ioc_was_dropped(ioc: Any) -> bool:
    """PB-10: whether an alert IOC of a type the builder reads, holding a value, was dropped by ``ioc_entity_value``
    (counted in ``AlertContextOut.dropped_iocs``, so the analyst is told; the value itself is never sent). Pure."""
    entity_type = _IOC_ENTITY_TYPE.get(_ioc_type(ioc))
    raw = getattr(ioc, "value", None)
    if entity_type is None or raw is None or (isinstance(raw, str) and not raw.strip()):
        return False
    return ioc_entity_value(entity_type, raw) is None


def _ioc_entity(ioc: Any) -> Optional[Tuple[str, str, str]]:
    """PB-10: an alert IOC as ``(entity type, value, IOC type)``, or ``None`` for a type the builder doesn't read or a
    value ``ioc_entity_value`` drops. Pure."""
    ioc_type = _ioc_type(ioc)
    entity_type = _IOC_ENTITY_TYPE.get(ioc_type)
    if entity_type is None:
        return None
    value = ioc_entity_value(entity_type, getattr(ioc, "value", None))
    return (entity_type, value, ioc_type) if value else None


#: PB-8: at most this many IP addresses are read from an alert's title.
TITLE_IPS_MAX = 5
#: PB-8: IPv4 and IPv6 candidates in a title, bounded (no nested quantifier); ``ipaddress`` decides what is an address.
#: An IPv4 is not part of a longer dotted run (``1.2.3.4.5``); an IPv6 is not glued to a word (``Std::Error``).
_TITLE_IPV4 = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9]|\.[0-9])")
_TITLE_IPV6 = re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:]|\.[0-9])")
#: PB-8: a dotted number right after one of these words is a version (``IOS 15.2.4.1``, ``firmware v10.2.0.1``), not an
#: address: the word, then at most a few separators, ends the text before the candidate.
_VERSION_BEFORE = re.compile(r"(?i)\b(?:version|ver|v|firmware|fw|ios|release|rel|build|rev|revision)[\s:=#._-]{0,3}$")
#: PB-8: the connectors whose URL names one of the deployment's own nodes (a syslog alert's asset may be one of them).
DEPLOYMENT_NODE_CONNECTORS = ("Graylog", "Graylog-Network", "Wazuh-Manager")


def title_ips(alert_name: Any, source: Any) -> List[str]:
    """PB-8: the IP addresses an alert's title names, for an alert whose source is no endpoint telemetry
    (``non_endpoint_source``); none for any other. Pure. The title is cut to ``MAX_ALERT_NAME_CHARS``; each candidate is
    validated as ``_context_ip`` does (loopback, unspecified, link-local, multicast and scoped addresses dropped, a private
    one kept), in title order, each once, at most ``TITLE_IPS_MAX``. A dotted number after a version word (``IOS 15.2.4.1``,
    ``firmware 10.2.0.1``) is a version, and an IPv6 candidate needs a digit and two groups, so a word such as ``bad::``
    names nothing."""
    if not isinstance(alert_name, str) or not non_endpoint_source(source):
        return []
    text = alert_name[:MAX_ALERT_NAME_CHARS]
    matches = sorted([*_TITLE_IPV4.finditer(text), *_TITLE_IPV6.finditer(text)], key=lambda m: m.start())
    found: List[str] = []
    for match in matches:
        candidate = match.group(0)
        if ":" in candidate:
            # An IPv6 address in a title carries a digit and two groups (``fd00::1``); ``bad::`` and ``ab::`` are words.
            if not any(c.isdigit() for c in candidate) or sum(1 for g in candidate.split(":") if g) < 2:
                continue
        elif _VERSION_BEFORE.search(text[max(0, match.start() - 16) : match.start()]):
            continue
        ip = _context_ip(candidate)
        if ip and ip not in found:
            found.append(ip)
            if len(found) >= TITLE_IPS_MAX:
                break
    return found


def node_names_from_urls(urls: Iterable[Any]) -> FrozenSet[str]:
    """PB-8: the host names (lowercased, the full name and its first label) the given connector URLs name. Pure. A
    non-string, an unparsable URL and an IP-literal host name nothing."""
    names: Set[str] = set()
    for url in urls or ():
        if not isinstance(url, str) or not url.strip():
            continue
        try:
            host = urlsplit(url.strip()).hostname
        except ValueError:
            continue
        if not host:
            continue
        try:
            ipaddress.ip_address(host)
            continue  # an address names no host
        except ValueError:
            pass
        host = host.lower().rstrip(".")
        if host:
            names.add(host)
            names.add(host.split(".", 1)[0])
    return frozenset(names)


async def _deployment_node_names(session: Optional[AsyncSession]) -> FrozenSet[str]:
    """PB-8: the deployment's Graylog (both instances) and Wazuh manager host names (``DEPLOYMENT_NODE_CONNECTORS``' URLs, through the
    cached connector read). Best-effort: a connector that can't be read names nothing; no URL is ever logged."""
    if session is None:
        return frozenset()
    from app.connectors.utils import get_connector_info_from_db

    urls: List[Any] = []
    for name in DEPLOYMENT_NODE_CONNECTORS:
        try:
            info = await get_connector_info_from_db(name, session)
        except Exception as exc:
            logger.debug(f"playbook deployment node lookup best-effort failed: {exception_chain_names(exc)}")
            continue
        if isinstance(info, dict):
            urls.append(info.get("connector_url"))
    return node_names_from_urls(urls)


def context_entities(context: Any) -> List[Tuple[str, str, str]]:
    """The ``(type, value, field)`` entities an alert's stored event data carries: users, SHA256 hashes and a source IP.
    Pure. Placeholders and malformed values are dropped (a user must be account-shaped, and an Office 365 failed
    sign-in's ``UserId`` is never read); nothing is invented. Deduplicated case-insensitively, first field wins."""
    if not isinstance(context, dict):
        return []
    found: List[Tuple[str, str, str]] = []
    seen: Set[Tuple[str, str]] = set()

    def keep(entity_type: str, value: str, field: str) -> None:
        key = (entity_type, value.lower())
        if key not in seen:
            seen.add(key)
            found.append((entity_type, value, field))

    failed_sign_in = _o365_failed_sign_in(context)
    for field in _CONTEXT_USER_FIELDS:
        if field == _O365_USER_FIELD and failed_sign_in:
            continue
        user = _clean(context.get(field))
        if user and not _is_placeholder_user(user) and _is_account_shaped(user):
            keep("user", user, field)
    sha = _clean(context.get(_CONTEXT_HASH_FIELD))
    if sha and _SHA256.fullmatch(sha):
        keep("hash", sha.lower(), _CONTEXT_HASH_FIELD)
    hashes = context.get(_HASHES_FIELD)
    if isinstance(hashes, str) and len(hashes) <= 4 * CONTEXT_VALUE_MAX:
        match = _SHA256_PART.search(hashes)
        if match:
            keep("hash", match.group(1).lower(), _HASHES_FIELD)
    for field in _CONTEXT_IP_FIELDS:
        raw = _clean(context.get(field))
        ip = _context_ip(raw) if raw else None
        if ip:
            keep("ip", ip, field)
    return found


def alert_entity_values(alert: Any) -> Set[str]:
    """The lowercased entity values an alert carries — host asset names and recognised IOC values — i.e. the
    exact value set ``build_alert_context`` turns into entities. Pure. Used to tell which of a launch's
    entity values came from the alert (provenance) and which the analyst typed, without re-reading the alert."""
    values: Set[str] = set()
    for asset in getattr(alert, "assets", None) or []:
        if is_collector_agent(getattr(asset, "agent_id", None)):
            continue  # the Wazuh manager that received the event is never one of the alert's hosts
        name = _clean(getattr(asset, "asset_name", None))  # PB-10: as build_alert_context reads it
        if name:
            values.add(name.lower())
    for ioc in getattr(alert, "iocs", None) or []:
        entity = _ioc_entity(ioc)  # PB-10: only the IOCs build_alert_context turns into entities
        if entity is not None:
            values.add(entity[1].lower())
    return values


def _int_or_minus1(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else -1


def _asset_newest_key(asset: Any) -> Tuple[int, int]:
    """PB-12: an asset's place newest first: its event's context id, then its own id (-1 when either is missing, so
    assets with neither keep their stored order under Python's stable sort). Pure."""
    return (_int_or_minus1(getattr(asset, "alert_context_id", None)), _int_or_minus1(getattr(asset, "id", None)))


def _ioc_newest_key(ioc: Any) -> int:
    """PB-12: an alert IOC's place newest first: its id (-1 when missing, so IOCs without one keep their stored order
    under Python's stable sort). Pure."""
    return _int_or_minus1(getattr(ioc, "id", None))


async def _load_contexts(alert: Any, session: Optional[AsyncSession]) -> List[dict]:
    """The stored event data (``AlertContext.context``) of the alert's assets: one query, best-effort.

    Reads the newest ``CONTEXT_ROWS_MAX`` distinct ``alert_context_id`` of every asset (the collector's too: the context
    is the event's), by id, never through a lazy relationship (an ``AsyncSession`` raises ``MissingGreenlet`` on one).
    Any failure is an empty list; no value is ever logged."""
    if session is None:
        return []
    ids: Set[int] = set()
    for asset in getattr(alert, "assets", None) or []:
        context_id = getattr(asset, "alert_context_id", None)
        if isinstance(context_id, int) and not isinstance(context_id, bool):
            ids.add(context_id)
    if not ids:
        return []
    wanted = sorted(ids, reverse=True)[:CONTEXT_ROWS_MAX]
    try:
        from sqlalchemy import select as _select

        from app.incidents.models import AlertContext

        rows = (await session.execute(_select(AlertContext.id, AlertContext.context).where(AlertContext.id.in_(wanted)))).all()
        contexts: List[dict] = []
        for row in sorted(rows, key=lambda r: r[0] if isinstance(r[0], int) else 0, reverse=True):
            context = row[1]
            if isinstance(context, dict):
                contexts.append(context)
        return contexts
    except Exception as exc:
        logger.debug(f"playbook alert context read best-effort failed: {exception_chain_names(exc)}")
        return []


async def alert_context_values(alert: Any, session: Optional[AsyncSession]) -> Set[str]:
    """The lowercased entity values the alert's stored event data carries (``context_entities``). Best-effort: an empty
    set on any failure. Launch provenance only (audit metadata)."""
    values: Set[str] = set()
    try:
        # PB-8: the IPs an off-endpoint alert's title names are the alert's too.
        values |= {ip.lower() for ip in title_ips(getattr(alert, "alert_name", None), getattr(alert, "source", None))}
        for context in await _load_contexts(alert, session):
            for _entity_type, value, _field in context_entities(context):
                values.add(value.lower())
    except Exception as exc:
        logger.debug(f"playbook alert context values best-effort failed: {exception_chain_names(exc)}")
        return set()
    return values


async def resolve_launch_customer(
    alert_id: Optional[int],
    customer_code: Optional[str],
    user: User,
    session: AsyncSession,
) -> Tuple[Optional[str], Any]:
    """The customer a run launched from ``alert_id`` runs as, and the alert it loaded (``None`` without one).

    With an alert, the run runs as the alert's own customer (the alert is read as the user, and customer
    access to it is re-checked — ``get_alert_by_id`` only checks tag access). An alert the caller may not
    see — unknown, tag-invisible, or outside their customer access — is a **404** either way, so its
    existence is never disclosed (the same enumeration-safe convention as the run-status route). The body's
    ``customer_code`` and ``alert_id`` are independent client values, so a mismatch is a 400.

    Without an alert, the body's customer is kept only if the user may see it (**403** otherwise): it decides
    which customer's data the run reads and which hosts its actions may target. The loaded alert is returned
    so the launch gate can compute entity provenance without re-reading it."""
    if alert_id is None:
        if customer_code and not await customer_access_handler.check_customer_access(user, customer_code, session):
            raise HTTPException(status_code=403, detail="Access denied to the customer this run was launched for")
        return customer_code or None, None
    try:
        alert = await get_alert_by_id(alert_id, session, user=user)
    except HTTPException as exc:
        # A tag-invisible alert is a 403 from get_alert_by_id; disclose nothing beyond "not found".
        if exc.status_code == 403:
            raise HTTPException(status_code=404, detail="Alert not found") from None
        raise
    if not await customer_access_handler.check_customer_access(user, alert.customer_code, session):
        raise HTTPException(status_code=404, detail="Alert not found")
    if customer_code and customer_code != alert.customer_code:
        raise HTTPException(
            status_code=400,
            detail=f"Alert {alert_id} belongs to another customer than the one this run was launched for",
        )
    return alert.customer_code, alert


#: PB-10: the launch refusal for a change action's host the launcher may not act on. Fixed: it names no host and no tenant.
LAUNCH_TARGET_REFUSED = "Access denied to a host this playbook's change actions name"


async def check_launch_targets(
    graph: PlaybookGraph,
    entities: Dict[str, str],
    user: User,
    session: AsyncSession,
    customer_code: Optional[str] = None,
) -> None:
    """Refuse a launch whose change actions name a host the launcher may not act on (403, ``LAUNCH_TARGET_REFUSED``).

    A change action's host is checked at launch when it is known then (a literal, or an entity of the run); one bound
    to an upstream block's output is only known at run time. PB-10: each host is resolved with the playbooks' own
    ``require_host``, scoped to the run's customer (``customer_code``, the launch's resolved one) exactly as approval
    resolves it, never across every customer: a same-named host of another tenant never refuses (or admits) a launch.
    Only its access refusal (``HOST_ACCESS_REFUSED``) refuses here; a host not enrolled, or ambiguous, is left to the
    approval, which pins the host to the run's customer before anything runs (``executor._check_change_target``). Each
    name is resolved once (case-insensitively)."""
    ctx = NodeContext(user=user, session=session, customer_code=customer_code or None)
    checked: Set[str] = set()
    for node in graph.nodes:
        node_type = REGISTRY.get(node.type)
        if node_type is None or node_type.risk != "change":
            continue
        binding = (node.inputs or {}).get("hostname")
        if isinstance(binding, EntityRef):
            hostname = str((entities or {}).get(binding.entity) or "").strip()
        elif isinstance(binding, str):
            hostname = binding.strip()
        else:
            continue
        if not hostname or hostname.lower() in checked:
            continue
        checked.add(hostname.lower())
        verdict = await require_host(ctx, hostname)
        if isinstance(verdict, NodeResult) and verdict.status == "error" and verdict.error == HOST_ACCESS_REFUSED:
            raise HTTPException(status_code=403, detail=LAUNCH_TARGET_REFUSED)


async def _opened_at(alert_id: int, session: AsyncSession) -> Optional[str]:
    """When the alert was opened, ISO UTC, from its SLA clock; None when CoPilot didn't see it open (a clock backfilled
    for an older alert is approximate) or it can't be read. Best effort: it only labels the alert, never blocks it."""
    try:
        from sqlalchemy import select as _select

        from app.soc_management.models.sla import AlertSlaTracking

        stmt = _select(AlertSlaTracking.opened_at).where(AlertSlaTracking.alert_id == alert_id, AlertSlaTracking.tracked.is_(True))
        opened = (await session.execute(stmt)).scalar_one_or_none()
        return opened.strftime("%Y-%m-%dT%H:%M:%SZ") if opened else None
    except Exception:
        return None


async def build_alert_context(alert_id: int, user: User, session: AsyncSession) -> AlertContextOut:
    alert = await get_alert_by_id(alert_id, session, user=user)
    if not await customer_access_handler.check_customer_access(user, alert.customer_code, session):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {alert_id} - insufficient customer permissions")

    entities: List[AlertEntityOut] = []
    seen: Set[Tuple[str, str]] = set()  # one entity per distinct (type, value); first provenance wins

    def add(entity_type: str, value: str, source: str) -> None:
        text = (value or "").strip()
        if not text:
            return
        key = (entity_type, text.lower())
        if key in seen:
            return
        seen.add(key)
        entities.append(AlertEntityOut(type=entity_type, value=text, source=source))

    # Resolve the hosts' OS in one query, so the builder can default the collect/action catalogue
    # filter to the right platform (purely a convenience — the analyst can still pick any OS).
    host_names = [a.asset_name for a in (alert.assets or []) if a.asset_name]
    os_by_host: dict = {}
    # PB-8: which of the assets the customer has an agent for (from the same query); only trusted when the query ran.
    enrolled: Set[str] = set()
    enrolled_known = False
    if host_names:
        try:
            from sqlalchemy import func
            from sqlalchemy import select as _select

            from app.db.universal_models import Agents

            rows = (
                await session.execute(
                    _select(Agents.hostname, Agents.os).where(
                        func.lower(Agents.hostname).in_([h.lower() for h in host_names]),
                        Agents.customer_code == alert.customer_code,
                    ),
                )
            ).all()
            os_by_host = {(h or "").lower(): o for h, o in rows}
            enrolled = {(h or "").lower() for h, _o in rows}
            enrolled_known = True
        except Exception:
            os_by_host = {}  # best-effort: OS is only a catalogue-filter default, never block the context
            enrolled, enrolled_known = set(), False
    off_endpoint = asset_may_be_collector(alert.source)
    node_names: Optional[FrozenSet[str]] = None

    assets: List[AlertContextAsset] = []
    # PB-12: newest asset first, the order ``_load_contexts`` reads the event data in, so the first host and the first
    # user, hash and IP come from the same event on a merged alert (a repeat detection adds its host as another asset).
    for asset in sorted(alert.assets or [], key=_asset_newest_key, reverse=True):
        collector = is_collector_agent(asset.agent_id)
        name = (asset.asset_name or "").strip().lower()
        if not collector and off_endpoint and name:
            own_id = bool(str(asset.agent_id or "").strip() or str(getattr(asset, "velociraptor_id", None) or "").strip())
            if not own_id and enrolled_known and name not in enrolled:
                # PB-8: a syslog/network alert's asset no agent of the customer has: the server that received it.
                collector = True
            else:
                # PB-8: the deployment's own Graylog or Wazuh manager (read once, only when it can change the answer).
                if node_names is None:
                    node_names = await _deployment_node_names(session)
                collector = name in node_names or name.split(".", 1)[0] in node_names
        if not collector:  # the Wazuh manager that received the event is never the endpoint
            # PB-10: a host entity is trusted, so a name with a hidden character or past the length cap is dropped (the
            # asset is still listed below, as text).
            add("host", _clean(asset.asset_name) or "", "asset")
        assets.append(
            AlertContextAsset(
                hostname=asset.asset_name,
                agent_id=asset.agent_id,
                velociraptor_id=asset.velociraptor_id,
                os=os_by_host.get((asset.asset_name or "").lower()),
                role="collector" if collector else None,
            ),
        )

    dropped_iocs = 0
    # PB-12: newest IOC first, as the assets above: a merged alert adds each event's IOC after its asset, so the first
    # hash or IP is the newest event's, the same event as the first host (an IOC without an id keeps its stored order).
    for ioc in sorted(alert.iocs or [], key=_ioc_newest_key, reverse=True):
        entity = _ioc_entity(ioc)  # PB-10: shape-checked by type, dropped when it fails (counted, never sent)
        if entity is not None:
            add(entity[0], entity[1], f"ioc: {entity[2]}")
        elif ioc_was_dropped(ioc):
            dropped_iocs += 1

    # Users, hashes and a source IP from the event data itself (after the IOCs, so IOC provenance wins on a duplicate).
    from_context = 0
    for context in await _load_contexts(alert, session):
        for entity_type, value, field in context_entities(context):
            if from_context >= CONTEXT_ENTITIES_MAX:
                break
            before = len(entities)
            add(entity_type, value, f"context: {field}")
            from_context += len(entities) - before

    # PB-8: the IPs an off-endpoint alert's title names (after the IOCs and the event data, so their provenance wins).
    for ip in title_ips(alert.alert_name, alert.source):
        add("ip", ip, "title")

    return AlertContextOut(
        alert_id=alert.id,
        alert_name=alert.alert_name,
        source=alert.source,
        customer_code=alert.customer_code,
        status=alert.status,
        created=alert.alert_creation_time,
        severity=severity_of(alert),
        opened_at=await _opened_at(alert.id, session),
        entities=entities,
        assets=assets,
        dropped_iocs=dropped_iocs,
    )
