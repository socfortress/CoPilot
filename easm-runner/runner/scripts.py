"""What each script did on a port, and what is kept of its output.

A script's **outcome** is one of:

- ``output``: it ran and returned something;
- ``empty``: it ran to the end and returned nothing (no anonymous FTP, no recursion);
- ``failed``: it stopped with an error, or returned one of the known failures below (nothing at
  all, for a script that this version of Nmap stops without a word);
- ``timeout``: it ran out of time (``--script-timeout`` or the host's), or never finished.

A script that never started on a port isn't listed. CoPilot reads ``failed`` and
``timeout`` as unknown, never as a safe answer or a change.

What is kept: the output text without control characters, at most 8 KB; and the
structured output, at most 6 levels, 500 values and 2 KB a string. ``ssl-cert`` and
``ssh-hostkey`` are normalised to the fingerprints and names CoPilot matches on, without
the certificate and keys themselves.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import re
from dataclasses import dataclass
from xml.etree.ElementTree import Element

from runner.nmap_xml import ScriptResult
from runner.nse_log import ScriptEvents
from runner.textutil import clean_text
from runner.textutil import int_or_none
from runner.textutil import text_or_none

OUTPUT_LIMIT = 8192
DATA_DEPTH = 6
DATA_ITEMS = 500
DATA_STRING = 2048
DATA_KEY = 128
MAX_SANS = 500


@dataclass(frozen=True)
class KnownFailure:
    script: str | None
    # Nmap versions the text means a failure on. None: every version.
    versions: tuple[str, ...] | None
    pattern: re.Pattern
    label: str


#: Versions whose RDP library loses the server's first answer, so neither RDP script gets past it
#: (nmap#3592; fixed upstream on 23 November 2026, in no release yet).
RDP_BUG = ("7.992", "7.993")

#: Output that means the script failed rather than found something. Checked in order,
#: on the output with its surrounding whitespace removed. Each was seen in the lab checks
#: of December 2026; add one when a new version or script shows another.
KNOWN_FAILURES = (
    KnownFailure("rdp-enum-encryption", RDP_BUG, re.compile(r"^attempt to call a table value$"), "nmap_bug"),
    # This one ends without a word, which tells nothing about the server.
    KnownFailure("rdp-ntlm-info", RDP_BUG, re.compile(r"^$"), "nmap_bug"),
    # Needs SMB1, which current Windows and Samba refuse.
    KnownFailure("smb-os-discovery", None, re.compile(r"^ERROR: Could not negotiate a connection"), "smb1_refused"),
    KnownFailure("ssl-date", None, re.compile(r"^ERROR: Unable to obtain data from the target"), "no_data"),
    # Any script that reports its own error, or a Lua error Nmap caught.
    KnownFailure(None, None, re.compile(r"^ERROR:"), "error_output"),
    KnownFailure(
        None,
        None,
        re.compile(r"^attempt to (call|index|perform arithmetic on|compare|concatenate|get length of) "),
        "script_error",
    ),
)

PEM_BLOCK = re.compile(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----\n?", re.DOTALL)
SSH_KEY_LINE = re.compile(r"^\s*[a-z0-9@.-]{3,64} AAAA[A-Za-z0-9+/=]{16,}\s*$", re.MULTILINE)
HEX = {32: re.compile(r"^[0-9a-f]{32}$"), 40: re.compile(r"^[0-9a-f]{40}$"), 64: re.compile(r"^[0-9a-f]{64}$")}
SSH_KEY_TYPE = re.compile(r"^[a-z0-9@.-]{3,64}$")


def known_failure(script_id: str, output: str, nmap_version: str | None) -> str | None:
    text = output.strip()
    for failure in KNOWN_FAILURES:
        if failure.script is not None and failure.script != script_id:
            continue
        if failure.versions is not None and nmap_version not in failure.versions:
            continue
        if failure.pattern.search(text):
            return failure.label
    return None


def has_output(result: ScriptResult) -> bool:
    return bool(result.output.strip()) or any(child.tag in ("elem", "table") for child in result.element)


def outcome(
    script_id: str,
    events: ScriptEvents | None,
    result: ScriptResult | None,
    nmap_version: str | None,
) -> tuple[str, str | None] | None:
    """(outcome, reason), or None when the script never started there. A failure wins over
    a timeout, and a timeout over an empty result."""
    if events is not None and events.threw:
        return "failed", "error"
    if events is not None and events.reason is not None:
        return "failed", clean_text(events.reason, 200) or "stopped"
    if events is not None and events.timed_out:
        return "timeout", None
    if result is not None or (events is not None and events.finished):
        label = known_failure(script_id, result.output if result is not None else "", nmap_version)
        if label:
            return "failed", label
        return ("output", None) if result is not None and has_output(result) else ("empty", None)
    if events is not None and events.started:
        # Started and never finished: the host, or the process, ran out of time.
        return "timeout", None
    return None


# --- Structured output ---------------------------------------------------------------


class _Budget:
    def __init__(self) -> None:
        self.items = DATA_ITEMS
        self.truncated = False


def _structure(node: Element, depth: int, budget: _Budget):
    keyed: dict = {}
    items: list = []
    for child in node:
        if child.tag not in ("elem", "table"):
            continue
        if budget.items <= 0 or depth >= DATA_DEPTH:
            budget.truncated = True
            break
        budget.items -= 1
        value = clean_text(child.text, DATA_STRING, multiline=True) if child.tag == "elem" else _structure(child, depth + 1, budget)
        key = child.get("key")
        if key is None:
            items.append(value)
        else:
            keyed[clean_text(key, DATA_KEY)] = value
    if keyed and items:
        keyed["_items"] = items
        return keyed
    return keyed if keyed else items


def structured(element: Element) -> tuple[object | None, bool]:
    """A script's <elem>/<table> output as JSON values, and whether it was cut short."""
    budget = _Budget()
    data = _structure(element, 0, budget)
    return (data if data not in ({}, []) else None), budget.truncated


def _child(element: Element, key: str) -> Element | None:
    for child in element:
        if child.get("key") == key:
            return child
    return None


def _elem_text(element: Element | None, key: str, limit: int) -> str | None:
    node = _child(element, key) if element is not None else None
    return text_or_none(node.text, limit) if node is not None and node.tag == "elem" else None


def _name_table(element: Element | None) -> dict[str, str]:
    names = {}
    if element is None:
        return names
    for child in list(element)[:32]:
        key = child.get("key")
        if child.tag == "elem" and key:
            value = text_or_none(child.text, 512)
            if value:
                names[clean_text(key, 64)] = value
    return names


def _hex(value: str | None, length: int) -> str | None:
    if not value:
        return None
    text = value.strip().lower().replace(":", "").replace(" ", "")
    return text if HEX[length].match(text) else None


def _pem_sha256(pem: str | None) -> str | None:
    if not pem:
        return None
    match = re.search(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", pem, re.DOTALL)
    if not match:
        return None
    try:
        der = base64.b64decode("".join(match.group(1).split()), validate=True)
    except (binascii.Error, ValueError):
        return None
    return hashlib.sha256(der).hexdigest()


def _sans(value: str | None) -> dict[str, list[str]]:
    sans: dict[str, list[str]] = {"dns": [], "ip": []}
    if not value:
        return sans
    for part in value.split(",")[:MAX_SANS]:
        kind, _, text = part.strip().partition(":")
        if kind == "DNS":
            name = text_or_none(text, 253)
            if name and name not in sans["dns"]:
                sans["dns"].append(name)
        elif kind == "IP Address":
            try:
                address = str(ipaddress.ip_address(text.strip()))
            except ValueError:
                continue
            if address not in sans["ip"]:
                sans["ip"].append(address)
    return sans


def ssl_cert(element: Element) -> dict:
    """The certificate's names, dates, key and fingerprints. Nmap 7.993 reports the SHA-256
    fingerprint itself; for earlier versions it is computed from the certificate."""
    pubkey = _child(element, "pubkey")
    validity = _child(element, "validity")
    san_value = None
    extensions = _child(element, "extensions")
    if extensions is not None:
        for extension in extensions:
            if _elem_text(extension, "name", 128) == "X509v3 Subject Alternative Name":
                san_value = _elem_text(extension, "value", 65536)
                break
    pem_node = _child(element, "pem")
    sha256 = _hex(_elem_text(element, "sha256", 128), 64) or _pem_sha256(pem_node.text if pem_node is not None else None)
    certificate = {
        "subject": _name_table(_child(element, "subject")),
        "issuer": _name_table(_child(element, "issuer")),
        "san": _sans(san_value),
        "not_before": _elem_text(validity, "notBefore", 64),
        "not_after": _elem_text(validity, "notAfter", 64),
        "sig_algo": _elem_text(element, "sig_algo", 128),
        "pubkey": {
            "type": _elem_text(pubkey, "type", 32),
            "bits": int_or_none(_elem_text(pubkey, "bits", 8), 0, 65536),
        },
        "md5": _hex(_elem_text(element, "md5", 128), 32),
        "sha1": _hex(_elem_text(element, "sha1", 128), 40),
        "sha256": sha256,
    }
    return certificate


def ssh_hostkey(element: Element) -> dict:
    """Each host key's type, size and fingerprints (MD5 as Nmap reports it, SHA-256 as
    OpenSSH prints it), without the key."""
    keys = []
    for table in list(element)[:16]:
        if table.tag != "table":
            continue
        key_type = _elem_text(table, "type", 64)
        key_text = _elem_text(table, "key", 16384)
        sha256 = None
        if key_text:
            try:
                blob = base64.b64decode(key_text, validate=True)
                sha256 = base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")
            except (binascii.Error, ValueError):
                sha256 = None
        keys.append(
            {
                "type": key_type if key_type and SSH_KEY_TYPE.match(key_type) else None,
                "bits": int_or_none(_elem_text(table, "bits", 8), 0, 65536),
                "md5": _hex(_elem_text(table, "fingerprint", 128), 32),
                "sha256": sha256,
            },
        )
    return {"keys": keys}


def _output_text(script_id: str, output: str) -> str:
    if script_id == "ssl-cert":
        output = PEM_BLOCK.sub("", output)
    elif script_id == "ssh-hostkey":
        output = SSH_KEY_LINE.sub("", output)
    return clean_text(output, OUTPUT_LIMIT, multiline=True).strip("\n")


def script_record(script_id: str, events: ScriptEvents | None, result: ScriptResult | None, nmap_version: str | None) -> dict | None:
    """One script's entry on a port or host, or None when it never started there."""
    decided = outcome(script_id, events, result, nmap_version)
    if decided is None:
        return None
    state, reason = decided
    record: dict = {"id": script_id, "outcome": state}
    if reason:
        record["reason"] = reason
    if result is None or state not in ("output", "failed"):
        return record
    text = _output_text(script_id, result.output)
    if text:
        record["output"] = text
    if state != "output":
        return record
    if script_id == "ssl-cert":
        record["data"] = ssl_cert(result.element)
    elif script_id == "ssh-hostkey":
        record["data"] = ssh_hostkey(result.element)
    else:
        data, truncated = structured(result.element)
        if data is not None:
            record["data"] = data
        if truncated:
            record["data_truncated"] = True
    return record
