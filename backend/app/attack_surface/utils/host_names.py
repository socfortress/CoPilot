"""A computer's own name (#1468), as an open port gives it away and as an agent has it.

A port's name is a scanned host's text, so it counts only in a host name's shape. Two names are one
computer's when their hosts are the same and neither's domain says otherwise: ``WEB01`` is
``web01.corp.example``, and ``web01.corp.example`` isn't ``web01.lab.example``.

A NetBIOS name ends after 15 characters, so one of exactly that length may be the beginning of a longer one. It may
as well be the whole name of another computer: ``same_name`` tells the two apart.
"""

import re
from typing import Any
from typing import Iterable
from typing import NamedTuple
from typing import Optional

#: Where a port's name was read. All but the last are the computer's own word for itself: a greeting says
#: whatever someone wrote there, often a public name.
NTLM = "ntlm"
SMB = "smb"
LDAP = "ldap"
RDP_CERTIFICATE = "rdp_certificate"
BANNER = "banner"
STATED = frozenset({NTLM, SMB, LDAP, RDP_CERTIFICATE})

NETBIOS_LENGTH = 15
MAX_LENGTH = 253

# Windows and Wazuh both take the underscore, which DNS doesn't.
_LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
_NAME = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")
#: What the end was left out of can end in a hyphen.
_CUT = re.compile(rf"[a-z0-9_][a-z0-9_-]{{{NETBIOS_LENGTH - 1}}}")
_ADDRESS = re.compile(r"[0-9]+(?:\.[0-9]+){3}")
#: What every computer calls itself.
_NOBODY = frozenset({"localhost", "localhost4", "localhost6"})


class HostName(NamedTuple):
    host: str
    #: ``''`` when it isn't known.
    domain: str

    def __str__(self) -> str:
        return f"{self.host}.{self.domain}" if self.domain else self.host


def clean(value: Any) -> str:
    """A name as it was given, less what isn't part of it: Nmap ends a NetBIOS name with the characters ``\\x00``."""
    return value.strip().removesuffix("\\x00").rstrip(".") if isinstance(value, str) else ""


def parse(value: Any) -> Optional[HostName]:
    """``value`` as a computer's name, or None when it can't be one: an address, a wildcard, a sentence."""
    name = clean(value).casefold()
    if len(name) > MAX_LENGTH or not (_NAME.fullmatch(name) or _CUT.fullmatch(name)) or _ADDRESS.fullmatch(name):
        return None
    host, _, domain = name.partition(".")
    return None if host in _NOBODY else HostName(host, domain)


def same_computer(one: HostName, other: HostName) -> bool:
    if one.domain and other.domain and one.domain != other.domain:
        return False
    return one.host == other.host or _begins(one, other) or _begins(other, one)


def same_name(one: HostName, other: HostName) -> bool:
    """The same computer, and nothing was left out of either name."""
    return one.host == other.host and same_computer(one, other)


def _begins(cut: HostName, whole: HostName) -> bool:
    """Whether ``cut`` is a NetBIOS name that the end of ``whole`` was left out of."""
    return not cut.domain and len(cut.host) == NETBIOS_LENGTH < len(whole.host) and whole.host.startswith(cut.host)


def any_same(name: HostName, names: Iterable[Optional[HostName]]) -> bool:
    return any(other is not None and same_computer(name, other) for other in names)
