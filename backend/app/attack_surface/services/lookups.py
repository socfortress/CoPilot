"""What the internet's own records say about a seed (#1468): who a range is registered to, and which
Entra tenant a domain belongs to. Hints for the admin who declares it; nothing waits on them.

What leaves CoPilot, and where to:

- **A range** goes to ARIN's RDAP service, which answers for its own space and redirects to the registry
  responsible for the rest. A redirect is followed only to a registry on ``REGISTRIES``, over https.
- **A domain** goes to Microsoft's sign-in service, whose OpenID document names the domain's tenant.

Plain GETs with the seed's value and nothing else: no customer, and nothing about this CoPilot. The
host's proxy settings apply, since nothing secret is sent. ``ATTACK_SURFACE_LOOKUPS_ENABLED=false`` makes
no request.

Bounded: one deadline a lookup, bodies read raw and capped (an encoded one is refused, never inflated).
Answers are outside text: each field is checked or cleaned, and a registrant is kept only when its
record says it is an organisation, not a person.

``TRANSPORT`` is for the unit tests (an ``httpx.MockTransport``); it is None in a deployment.
"""

import ipaddress
import json
import os
import re
from typing import Any
from typing import Dict
from typing import NamedTuple
from typing import Optional

import anyio
import httpx

from app.agents.asset_context.utils.text import reported
from app.connectors.talon.utils import capped_body

ENABLED_ENV = "ATTACK_SURFACE_LOOKUPS_ENABLED"
TIMEOUT_SECONDS = 8.0
MAX_BODY_BYTES = 512 * 1024
MAX_REDIRECTS = 3
FIELD_MAX = 200

ARIN = "https://rdap.arin.net/registry/ip/"
#: The five regional registries, and Brazil's, which LACNIC hands its own ranges to.
REGISTRIES = {
    "rdap.arin.net": "ARIN",
    "rdap.db.ripe.net": "RIPE NCC",
    "rdap.apnic.net": "APNIC",
    "rdap.lacnic.net": "LACNIC",
    "rdap.afrinic.net": "AFRINIC",
    "rdap.registro.br": "NIC.br",
}
ENTRA = "https://login.microsoftonline.com/{domain}/.well-known/openid-configuration"
#: The tenant in the document's token endpoint, on whichever of Microsoft's clouds.
_TENANT = re.compile(r"https://[a-z0-9.-]+/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/")

TRANSPORT: Optional[httpx.AsyncBaseTransport] = None


class LookupFailed(Exception):
    """No usable answer. The text is fixed, plus at most a status code or an exception's class name."""


class _Answer(NamedTuple):
    status: int
    location: Optional[str]
    document: Dict[str, Any]


def lookups_enabled() -> bool:
    """On unless ``ATTACK_SURFACE_LOOKUPS_ENABLED`` says otherwise (``false``, ``0``, ``no``, ``off``)."""
    return os.getenv(ENABLED_ENV, "").strip().lower() not in ("false", "0", "no", "off")


async def _get(client: httpx.AsyncClient, url: str) -> _Answer:
    headers = {"Accept": "application/rdap+json, application/json", "Accept-Encoding": "identity"}
    async with client.stream("GET", url, headers=headers) as response:
        try:
            body = await capped_body.read_capped(response, MAX_BODY_BYTES)
        except capped_body.EncodedBody:
            raise LookupFailed("the answer was compressed") from None
    if body is None:
        raise LookupFailed("the answer was too large")
    try:
        document = json.loads(body)
    except (ValueError, RecursionError):  # a redirect or an error page: its status is all that counts
        document = None
    return _Answer(response.status_code, response.headers.get("location"), document if isinstance(document, dict) else {})


async def _bounded(lookup: Any, value: str) -> Any:
    """``lookup`` within the deadline, with every failure a ``LookupFailed``."""
    try:
        with anyio.fail_after(TIMEOUT_SECONDS):
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False, transport=TRANSPORT) as client:
                return await lookup(client, value)
    except LookupFailed:
        raise
    except Exception as e:  # noqa: BLE001 - a timeout, a transport error, a malformed answer
        raise LookupFailed(f"no answer ({type(e).__name__})") from None


def _next_registry(url: httpx.URL, location: Optional[str]) -> httpx.URL:
    """Where a registry's redirect leads, when that is another registry."""
    target = url.join(location or "")
    if target.scheme != "https" or target.host not in REGISTRIES or target.port is not None or target.userinfo:
        raise LookupFailed("a redirect led away from the registries")
    return target


def _text(value: Any) -> Optional[str]:
    return reported(value, FIELD_MAX) or None if isinstance(value, str) else None


def _address(value: Any) -> Optional[str]:
    try:
        return str(ipaddress.ip_address(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def _organisation(entities: Any) -> Optional[str]:
    """The registrant's name, when its vCard says it is an organisation. Registries list people and
    maintainer accounts as registrants too."""
    for entity in entities if isinstance(entities, list) else []:
        if not isinstance(entity, dict) or "registrant" not in (entity.get("roles") or []):
            continue
        card = entity.get("vcardArray")
        lines = card[1] if isinstance(card, list) and len(card) > 1 and isinstance(card[1], list) else []
        fields = {line[0]: line[3] for line in lines if isinstance(line, list) and len(line) > 3 and isinstance(line[0], str)}
        if fields.get("kind") == "org" and _text(fields.get("fn")):
            return _text(fields["fn"])
    return None


async def _registration(client: httpx.AsyncClient, network: str) -> Optional[Dict[str, Any]]:
    url = httpx.URL(ARIN + network)
    for _ in range(MAX_REDIRECTS + 1):
        answer = await _get(client, url)
        if 300 <= answer.status < 400:
            url = _next_registry(url, answer.location)
            continue
        if answer.status == 404:
            return None
        found = answer.document
        if answer.status != 200 or found.get("objectClassName") != "ip network":
            raise LookupFailed(f"a registry answered {answer.status}")
        return {
            "registry": REGISTRIES[url.host],
            "handle": _text(found.get("handle")),
            "name": _text(found.get("name")),
            "organisation": _organisation(found.get("entities")),
            "country": _text(found.get("country")),
            "start": _address(found.get("startAddress")),
            "end": _address(found.get("endAddress")),
        }
    raise LookupFailed("too many redirects")


async def _entra_tenant(client: httpx.AsyncClient, domain: str) -> Optional[str]:
    answer = await _get(client, ENTRA.format(domain=domain))
    if answer.status == 400 and answer.document.get("error") == "invalid_tenant":
        return None
    tenant = _TENANT.match(str(answer.document.get("token_endpoint")))
    if answer.status != 200 or tenant is None:
        raise LookupFailed(f"Microsoft answered {answer.status}")
    return tenant.group(1)


async def registration(network: str) -> Optional[Dict[str, Any]]:
    """Who a canonical range is registered to (``schema.Registration``), or None when no registry knows
    it. Raises ``LookupFailed``."""
    return await _bounded(_registration, network)


async def entra_tenant(domain: str) -> Optional[str]:
    """The id of a canonical domain's Entra tenant, or None when it has none. Raises ``LookupFailed``."""
    return await _bounded(_entra_tenant, domain)
