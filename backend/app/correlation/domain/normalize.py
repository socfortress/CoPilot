"""Normalizing the identifiers sources disagree on: hosts, accounts, addresses, hashes, paths.

Every source spells the same machine and the same person its own way. One Windows host
reaches CoPilot as a Wazuh ``agent_name`` (``WS-0142``), a Sysmon ``Computer``
(``ws-0142.corp.example``), a machine account (``CORP\\WS-0142$``) and a Sophos endpoint
name (``ws-0142``); one person as ``CORP\\jdoe`` (Sysmon), ``jdoe`` (4624
``TargetUserName``) and ``jdoe@corp.example`` (Office 365). The joins in ``identity`` and
``linking`` compare only the forms produced here.

What is deliberately *not* done here is guessing. A UPN's local part is not the same account
as a sAMAccountName with the same text: on both customers measured, Office 365's
``LogonUserSid`` matched no Windows SID, so nothing in the events proves the two are one
directory. ``user_aliases`` therefore returns the local part as a separate, weaker alias
instead of folding it into the account.
"""

from __future__ import annotations

import html
import ipaddress
import re
from enum import Enum
from typing import Any
from typing import List
from typing import Optional
from typing import Tuple

#: Names too common to identify one machine: two hosts called ``localhost`` (or a value the
#: pipeline could not fill) are not the same host. Such a name still labels the alert's host;
#: it just never merges it with anything.
GENERIC_HOSTNAMES = frozenset(
    {
        "-",
        "localhost",
        "unknown",
        "none",
        "null",
        "n/a",
        "host",
        "hostname",
        "computer",
        "server",
        "desktop",
        "laptop",
        "pc",
        "workstation",
        "ubuntu",
        "debian",
        "kali",
        "centos",
        "fedora",
        "raspberrypi",
        "windows",
        "vm",
        "test",
    },
)

#: Accounts that are not a person: the principals Windows logs on every machine, and the
#: placeholders sources write when there is no account at all. Checked after the domain
#: prefix is stripped (``NT AUTHORITY\\SYSTEM`` -> ``system``).
_NON_PERSON = re.compile(r"^(system|local system|local service|network service|anonymous logon|-|n/a|none|null|dwm-\d+|umfd-\d+)$")

#: Accounts many people (or many machines) share. They are entities -- "Administrator logged
#: on" is worth showing -- but never evidence that two hosts are related.
SHARED_ACCOUNTS = frozenset(
    {
        "administrator",
        "admin",
        "root",
        "guest",
        "defaultaccount",
        "wdagutilityaccount",
        "user",
        "ubuntu",
        "ec2-user",
        "azureuser",
        "pi",
        "test",
        "support",
        "backup",
    },
)

#: MACs that are the same on every machine that has them: VPN adapters whose drivers ship
#: one fixed address. Merging on them would make every VPN user one device.
SHARED_MACS = frozenset(
    {
        "00:00:00:00:00:00",
        "00:05:9a:3c:7a:00",  # Cisco AnyConnect virtual adapter
        "00:09:0f:fe:00:01",  # FortiClient virtual adapter
    },
)

#: Digests that say nothing about which file it was: the empty file, and zeros written by
#: sources that had no hash to report.
_UNINFORMATIVE_DIGESTS = frozenset(
    {
        "d41d8cd98f00b204e9800998ecf8427e",  # md5("")
        "da39a3ee5e6b4b0d3255bfef95601890afd80709",  # sha1("")
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",  # sha256("")
    },
)
_HASH_LENGTHS = {32: "md5", 40: "sha1", 64: "sha256"}
_HEX = re.compile(r"^[0-9a-f]+$")
_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9_-]{1,63}\.)+[a-z0-9-]{2,63}$")


class AliasStrength(str, Enum):
    STRONG = "strong"  # the same account, as one directory spells it
    WEAK = "weak"  # probably the same person, by naming convention only


class IpScope(str, Enum):
    PRIVATE = "private"
    PUBLIC = "public"
    LOOPBACK = "loopback"
    LINK_LOCAL = "link_local"
    OTHER = "other"  # multicast, unspecified, reserved, shared (100.64/10)


def _text(value: Any) -> Optional[str]:
    if value is None or isinstance(value, (dict, list, tuple, set, bool)):
        return None
    text = html.unescape(str(value)).strip()
    return text or None


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip("[]"))
        return True
    except ValueError:
        return False


def normalize_host(value: Any) -> Optional[str]:
    """``CORP\\WS-0142$`` / ``ws-0142.corp.example`` / ``WS-0142`` -> ``ws-0142``.

    The first DNS label, lowercased, without a ``DOMAIN\\`` prefix or a machine account's
    trailing ``$``. An IP address is not a host name and gives None.
    """
    text = _text(value)
    if not text:
        return None
    text = text.lower().replace("/", "\\").rsplit("\\", 1)[-1].rstrip("$").strip()
    if not text or _is_ip(text):
        return None
    return text.split(".", 1)[0] or None


def is_mergeable_host(name: Optional[str]) -> bool:
    """Whether a normalized host name identifies one machine well enough to merge on."""
    return bool(name) and len(name) >= 3 and name not in GENERIC_HOSTNAMES


def normalize_user(value: Any) -> Optional[str]:
    """The account name a person is known by: ``CORP\\jdoe`` / ``jdoe`` -> ``jdoe``.

    A UPN keeps its domain (``jdoe@corp.example``); see ``user_aliases`` for why it is not
    reduced to ``jdoe``. Machine accounts and system principals give None: they are not
    users, and linking on them would join every event a machine logs.
    """
    text = _text(value)
    if not text:
        return None
    text = text.lower()
    if "@" not in text:
        text = text.replace("/", "\\").rsplit("\\", 1)[-1]
    text = text.strip()
    if not text or text.endswith("$") or _NON_PERSON.match(text):
        return None
    return text


def user_aliases(value: Any) -> List[Tuple[str, AliasStrength]]:
    """Every key one account value can be matched on, strongest first.

    ``jdoe@corp.example`` -> the UPN (strong) and ``jdoe`` (weak). Many tenants derive the
    UPN's local part from the sAMAccountName, but nothing in the events proves it: on the
    customers measured, a quarter of the distinct Office 365 users matched a Windows account
    that way.
    """
    user = normalize_user(value)
    if not user:
        return []
    if "@" not in user:
        return [(user, AliasStrength.STRONG)]
    aliases = [(user, AliasStrength.STRONG)]
    local = user.split("@", 1)[0]
    if local and not _NON_PERSON.match(local):
        aliases.append((local, AliasStrength.WEAK))
    return aliases


def is_shared_account(user: Optional[str]) -> bool:
    """Accounts that never relate two hosts: shared or built-in names (and no name at all)."""
    if not user:
        return True
    return user.split("@", 1)[0] in SHARED_ACCOUNTS


def normalize_ip(value: Any) -> Optional[str]:
    """A canonical address, or None.

    Accepts ``10.0.0.5``, an IPv4-mapped IPv6 address (returned as IPv4) and an IPv4
    ``host:port``.
    """
    text = _text(value)
    if not text:
        return None
    if text.count(":") == 1 and "." in text:
        text = text.split(":", 1)[0]
    try:
        address = ipaddress.ip_address(text.strip("[]"))
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    return str(address)


def ip_scope(ip: str) -> IpScope:
    address = ipaddress.ip_address(ip)
    if address.is_loopback:
        return IpScope.LOOPBACK
    if address.is_link_local:
        return IpScope.LINK_LOCAL
    if address.is_multicast or address.is_unspecified or address.is_reserved:
        return IpScope.OTHER
    if address.is_private:
        return IpScope.PRIVATE
    if address.is_global:
        return IpScope.PUBLIC
    return IpScope.OTHER


def normalize_mac(value: Any) -> Optional[str]:
    """``AA-BB-CC-DD-EE-FF`` / ``aabb.ccdd.eeff`` / ``AABBCCDDEEFF`` -> ``aa:bb:cc:dd:ee:ff``."""
    text = _text(value)
    if not text:
        return None
    digits = re.sub(r"[^0-9a-f]", "", text.lower())
    if len(digits) != 12:
        return None
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def is_mergeable_mac(mac: Optional[str]) -> bool:
    """A MAC that names one device: unicast, globally administered, not a known shared adapter.

    Locally administered addresses are out because they are the ones that move: Wi-Fi privacy
    addresses change per network, and container and hypervisor adapters reuse the same few.
    ``identity`` adds a second, data-driven check (a MAC seen with two host names is shared).
    """
    if not mac or mac in SHARED_MACS:
        return False
    first_octet = int(mac[:2], 16)
    return not (first_octet & 0x01 or first_octet & 0x02)


def normalize_hashes(value: Any) -> List[Tuple[str, str]]:
    """Every (algorithm, digest) in a value: a bare digest, or Sysmon's ``SHA256=..,MD5=..,IMPHASH=..``.

    IMPHASH is dropped: it identifies how a binary was linked, not which file it is, and
    unrelated binaries share one.
    """
    text = _text(value)
    if not text:
        return []
    found = []
    for part in re.split(r"[,;\s]+", text):
        algorithm, _, digest = part.rpartition("=")
        algorithm, digest = algorithm.strip().lower(), digest.strip().lower()
        if algorithm == "imphash" or not digest or not _HEX.match(digest) or set(digest) == {"0"}:
            continue
        kind = _HASH_LENGTHS.get(len(digest))
        if kind and algorithm in ("", kind) and digest not in _UNINFORMATIVE_DIGESTS:
            found.append((kind, digest))
    return found


def normalize_domain(value: Any) -> Optional[str]:
    text = _text(value)
    if not text:
        return None
    text = text.lower().rstrip(".")
    if _is_ip(text) or not _DOMAIN.match(text):
        return None
    return text


def normalize_path(value: Any) -> Optional[str]:
    """A process image as a stable signature.

    ``C:\\Users\\jdoe\\AppData\\Local\\App\\1.2.3\\app.exe`` -> ``c:\\users\\*\\appdata\\local\\app\\#\\app.exe``.

    Lowercased; escaped or doubled backslashes collapsed (the indexer stores some paths
    JSON-escaped twice); the profile folder replaced, so one program installed per user is
    one actor across the fleet and a person's name never becomes part of a key; version
    folders replaced, so an update does not make a known actor new again.
    """
    text = _text(value)
    if not text or text.lower() in ("<unknown process>", "-"):
        return None
    text = re.sub(r"\\+", r"\\", text.lower().replace("/", "\\"))
    text = re.sub(r"^([a-z]:\\users\\)[^\\]+", r"\1*", text)
    return re.sub(r"\\\d[\d.]*(?=\\)", r"\\#", text)
