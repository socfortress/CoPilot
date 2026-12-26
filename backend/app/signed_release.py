"""Signed releases SOCFortress publishes for CoPilots to pull: the trust list, the signature check and a capped GET.

Shared by the Sysmon default sync (``app/active_response/services/sysmon_default_sync.py``) and the Wazuh rule packs
(``app/wazuh_rule_packs/``). Both trust a release because of its signature, never because of where it came from:
SOCFortress signs the exact bytes of a manifest with Ed25519 (RFC 8032, no prehash), and a CoPilot checks that signature
against public keys shipped in this repository, with a key that has not expired, before it reads anything of the
manifest. The manifest must then name the key that verified it (each caller checks that, with its own words).

The GET alone (``fetch``) also gets CISA's list of known exploited vulnerabilities, which nobody signs
(``app/threat_intel/services/kev_list.py``).

Nothing here words a message for an admin: every refusal is an exception with the facts, and each caller says it in
its own terms (the Sysmon sync's messages are pinned by its tests).
"""

import base64
import binascii
import json
import re
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone
from pathlib import Path
from typing import AsyncIterator
from typing import List
from typing import Optional
from typing import Tuple

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from loguru import logger

KEY_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
_UTC_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})


def parse_utc(value: object) -> Optional[datetime]:
    """A YYYY-MM-DDTHH:MM:SSZ text as an aware UTC time, or None."""
    if not isinstance(value, str) or not _UTC_RE.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, _UTC_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(_UTC_FORMAT)


# --------------------------------------------------------------------------------------------------------------------
# Trusted release keys
# --------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TrustedKey:
    key_id: str
    public_key: Ed25519PublicKey
    not_after: Optional[datetime] = None

    def trusted_at(self, moment: datetime) -> bool:
        return self.not_after is None or moment <= self.not_after


def parse_trusted_key(entry: object) -> TrustedKey:
    """One entry of a trust list: {"key_id", "public_key" (base64 of the raw 32 bytes), "not_after"?}. ValueError if not."""
    if not isinstance(entry, dict):
        raise ValueError("an entry is not an object")
    key_id = entry.get("key_id")
    if not isinstance(key_id, str) or not KEY_ID_RE.fullmatch(key_id):
        raise ValueError(f"key_id {key_id!r} is not 1-64 of A-Z, a-z, 0-9, '.', '_', '-'")
    try:
        raw = base64.b64decode(str(entry.get("public_key", "")).encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        raise ValueError(f"{key_id}: public_key is not base64")
    if len(raw) != 32:
        raise ValueError(f"{key_id}: public_key is not a raw 32-byte Ed25519 public key")
    not_after = None
    if entry.get("not_after") is not None:
        not_after = parse_utc(entry["not_after"])
        if not_after is None:
            raise ValueError(f"{key_id}: not_after is not YYYY-MM-DDTHH:MM:SSZ")
    return TrustedKey(key_id=key_id, public_key=Ed25519PublicKey.from_public_bytes(raw), not_after=not_after)


def load_trusted_keys(path: Path, label: str) -> List[TrustedKey]:
    """
    The release keys in a trust list file ({"keys": [...]}). An entry that cannot be read is left out, and logged under
    LABEL: a broken entry never widens trust. An empty list means "not configured": the caller fetches nothing.
    """
    try:
        document = json.loads(path.read_bytes())
    except (OSError, ValueError) as e:
        logger.error(f"{label}: could not read the trusted release keys ({path.name}): {e}")
        return []
    entries = document.get("keys") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        logger.error(f"{label}: {path.name} has no 'keys' list")
        return []
    keys: List[TrustedKey] = []
    for entry in entries:
        try:
            key = parse_trusted_key(entry)
        except ValueError as e:
            logger.error(f"{label}: a trusted release key was left out: {e}")
            continue
        if any(existing.key_id == key.key_id for existing in keys):
            logger.error(f"{label}: trusted release key {key.key_id!r} is listed twice; the first one is used")
            continue
        keys.append(key)
    return keys


def verifies(key: TrustedKey, signature: bytes, message: bytes) -> bool:
    try:
        key.public_key.verify(signature, message)
    except InvalidSignature:
        return False
    return True


class UntrustedSignature(Exception):
    """No trusted, unexpired key verifies the signature. ``expired`` is a key past its not_after that does."""

    def __init__(self, expired: Optional[TrustedKey], trusted_key_ids: List[str]):
        super().__init__("the signature verifies with no trusted, unexpired release key")
        self.expired = expired
        self.trusted_key_ids = trusted_key_ids


def find_signer(keys: List[TrustedKey], signature: bytes, message: bytes, moment: datetime) -> TrustedKey:
    """The trusted, unexpired key the signature over MESSAGE verifies with. KEYS must not be empty (the caller says
    "not configured" first). Nothing of the message is read here: call this before parsing the manifest."""
    for key in keys:
        if key.trusted_at(moment) and verifies(key, signature, message):
            return key
    expired = next((key for key in keys if not key.trusted_at(moment) and verifies(key, signature, message)), None)
    raise UntrustedSignature(expired, [key.key_id for key in keys if key.trusted_at(moment)])


# --------------------------------------------------------------------------------------------------------------------
# A capped GET that follows redirects only within its origin
# --------------------------------------------------------------------------------------------------------------------


class FetchRefused(Exception):
    """An answer a release fetch refuses. ``kind`` is one of the constants below."""

    COMPRESSED = "compressed"  # a Content-Encoding other than identity: httpx would inflate it with no output limit
    TOO_LARGE = "too_large"  # more than max_bytes, declared or read
    NO_LOCATION = "no_location"  # a redirect without a Location
    OFF_ORIGIN = "off_origin"  # a redirect to another scheme, host or port
    TOO_MANY_REDIRECTS = "too_many_redirects"

    def __init__(
        self,
        kind: str,
        *,
        status: Optional[int] = None,
        location: Optional[httpx.URL] = None,
        origin_host: Optional[str] = None,
    ):
        super().__init__(kind)
        self.kind = kind
        self.status = status
        self.location = location
        self.origin_host = origin_host


def origin(url: httpx.URL) -> Tuple[str, str, int]:
    return url.scheme, url.host, url.port or (443 if url.scheme == "https" else 80)


async def _raw(response: httpx.Response) -> AsyncIterator[bytes]:
    """The raw bytes. A response already read into memory (an in-process transport's) is its content."""
    if response.is_stream_consumed:
        yield response.content
        return
    async for chunk in response.aiter_raw():
        yield chunk


async def read_capped(response: httpx.Response, max_bytes: int) -> bytes:
    """The body as sent, at most MAX_BYTES, and only in identity encoding."""
    encodings = [t.strip().lower() for v in response.headers.get_list("content-encoding") for t in v.split(",")]
    if any(e not in ("", "identity") for e in encodings):
        raise FetchRefused(FetchRefused.COMPRESSED)
    declared = response.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise FetchRefused(FetchRefused.TOO_LARGE)
    body = bytearray()
    async for chunk in _raw(response):
        body.extend(chunk)
        if len(body) > max_bytes:
            raise FetchRefused(FetchRefused.TOO_LARGE)
    return bytes(body)


async def fetch(
    url: str,
    headers: dict,
    *,
    timeout: httpx.Timeout,
    max_bytes: int,
    max_redirects: int,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> Tuple[int, bytes, httpx.Headers]:
    """
    GET URL: (status, body, headers), the body read (capped) only for a 200. Redirects are followed only within the
    URL's own scheme, host and port, so what the headers carry never goes anywhere else. The caller sets the deadline
    for the whole fetch (asyncio.timeout): TIMEOUT only bounds each phase.
    """
    target = httpx.URL(url)
    start = origin(target)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, transport=transport) as client:
        for _ in range(max_redirects + 1):
            async with client.stream("GET", target, headers=headers) as response:
                if response.status_code in REDIRECT_CODES:
                    location = response.headers.get("location")
                    if not location:
                        raise FetchRefused(FetchRefused.NO_LOCATION, status=response.status_code)
                    following = response.url.join(location)
                    if origin(following) != start:
                        raise FetchRefused(FetchRefused.OFF_ORIGIN, location=following, origin_host=target.host)
                    target = following
                    continue
                if response.status_code != 200:
                    return response.status_code, b"", response.headers
                return 200, await read_capped(response, max_bytes), response.headers
    raise FetchRefused(FetchRefused.TOO_MANY_REDIRECTS)
