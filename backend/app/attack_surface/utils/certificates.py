"""One shape for a certificate (#1468), whoever read it: Nmap's ``ssl-cert`` on an address, or the web
probe on a name. The runner has cleaned and bounded every value (its ``scripts.py`` and
``pd_output.py``); all of them are the scanned host's text."""

from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import NamedTuple
from typing import Optional

from app.time_utils import to_naive_utc

#: Names kept of one certificate. How many it has is kept too.
MAX_NAMES = 100


class Certificate(NamedTuple):
    sha256: str
    not_after: Optional[datetime]
    #: The names it is for as it writes them, a wildcard among them, and the addresses.
    names: List[str]
    addresses: List[str]
    #: What a service stores of it.
    tls: Dict[str, Any]


def _time(value: Any) -> Optional[datetime]:
    """A certificate's date. Nmap leaves its zone, which is UTC, out."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    if moment is None:
        return None
    return (to_naive_utc(moment) if moment.tzinfo else moment).replace(microsecond=0)


def _certificate(
    sha256: str,
    subject: Optional[str],
    issuer: Optional[str],
    names: List[str],
    addresses: List[str],
    not_before: Any,
    not_after: Any,
    **more: Any,
) -> Certificate:
    issued = _time(not_before)
    listed = names + addresses
    tls = {
        "subject": subject,
        "issuer": issuer,
        "names": listed[:MAX_NAMES],
        "names_total": len(listed),
        "not_before": f"{issued.isoformat()}Z" if issued else None,
        **more,
    }
    known = {key: value for key, value in tls.items() if value is not None}
    return Certificate(sha256, _time(not_after), names, addresses, known)


def _called(names: Dict[str, str]) -> Optional[str]:
    """Whom a certificate says it is for or by: its common name, else its organisation."""
    return names.get("commonName") or names.get("organizationName") or names.get("organizationalUnitName")


def from_nmap(data: Any) -> Optional[Certificate]:
    """``ssl-cert``'s structured output."""
    if not isinstance(data, dict) or not data.get("sha256"):
        return None
    subject, issuer = data.get("subject") or {}, data.get("issuer") or {}
    san, key = data.get("san") or {}, data.get("pubkey") or {}
    return _certificate(
        data["sha256"],
        _called(subject),
        _called(issuer),
        list(san.get("dns") or []),
        list(san.get("ip") or []),
        data.get("not_before"),
        data.get("not_after"),
        key={name: key[name] for name in ("type", "bits") if key.get(name)} or None,
        signature=data.get("sig_algo"),
        self_signed=bool(subject) and subject == issuer or None,
    )


def from_probe(data: Any, version: Optional[str] = None) -> Optional[Certificate]:
    """The certificate of a ``web`` or ``tls`` record. ``version``: the TLS version it agreed on."""
    if not isinstance(data, dict) or not data.get("sha256"):
        return None

    def called(who: str) -> Optional[str]:
        return data.get(f"{who}_cn") or next(iter(data.get(f"{who}_org") or []), None) or data.get(f"{who}_dn")

    return _certificate(
        data["sha256"],
        called("subject"),
        called("issuer"),
        list(data.get("san") or []),
        [],
        data.get("not_before"),
        data.get("not_after"),
        self_signed=data.get("self_signed") or None,
        version=version,
    )
