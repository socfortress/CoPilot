"""DNS names in a customer's attack surface (#1468).

``NAME`` is the runner's shape for a name (``easm-runner/runner/names.py``; the contract test
compares the two): lower case letters, digits and hyphens, punycode for the rest, at least two
labels, a top label of letters (or punycode) and 253 characters at most. A seed domain must also
pass Customer Knowledge's domain checks, so a shared suffix (``co.uk``) or a public mail
provider's domain is never recorded as a customer's, and must be a name the internet could know: an
internal one (``corp.local``) has nothing to scan, and discovery would tell outside services about it
(``checked_seed_domain``). An excluded name only takes names away, so any name will do
(``checked_exclusion_name``).
"""

import re
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

import idna

from app.customer_knowledge.services.domains import BAD_DOMAIN
from app.customer_knowledge.services.domains import DomainProblem
from app.customer_knowledge.services.domains import checked_domain

NAME = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")

#: Last labels no host on the internet has: reserved and special-use names, and those internal
#: networks commonly use.
INTERNAL_TLDS = frozenset(
    {
        "alt",
        "arpa",
        "corp",
        "example",
        "home",
        "internal",
        "intranet",
        "invalid",
        "lan",
        "local",
        "localdomain",
        "localhost",
        "mail",
        "onion",
        "private",
        "test",
        "workgroup",
    },
)

INTERNAL_NAME = "this is an internal or reserved name, which nothing on the internet has: enter a public one"


def normalize(value: object) -> Optional[str]:
    """``value`` as the runner reads a name: lower case, without its final dot. None when it isn't
    one (a wildcard, an underscore, an address, a stray character)."""
    if not isinstance(value, str) or len(value) > 254:
        return None
    name = value.strip().lower()
    if name.endswith("."):
        name = name[:-1]
    return name if NAME.fullmatch(name) else None  # not match: ``$`` also takes a final newline


def under(name: str, domain: str) -> bool:
    """True when ``name`` is ``domain`` or a name below it."""
    return name == domain or name.endswith("." + domain)


def checked_seed_domain(value: object) -> str:
    """A seed domain or name as stored: lower case, IDNA encoded, without its final dot, not a shared
    suffix or a mail provider's domain, not an internal name, and a name the runner takes. Raises
    ``DomainProblem``."""
    if not isinstance(value, str):
        raise DomainProblem(BAD_DOMAIN)
    domain = checked_domain(value)
    if normalize(domain) != domain:
        raise DomainProblem(BAD_DOMAIN)
    if domain.rsplit(".", 1)[-1] in INTERNAL_TLDS:
        raise DomainProblem(INTERNAL_NAME)
    return domain


def checked_exclusion_name(value: object) -> str:
    """An excluded name as stored: any name in the runner's form, IDNA encoded. It stands for itself and
    everything under it. Raises ``DomainProblem``."""
    if not isinstance(value, str):
        raise DomainProblem(BAD_DOMAIN)
    try:
        name = normalize(idna.encode(value.strip().rstrip("."), uts46=True).decode("ascii"))
    except (idna.IDNAError, UnicodeError):
        name = None
    if name is None:
        raise DomainProblem(BAD_DOMAIN)
    return name


def _lineage(name: str) -> List[str]:
    """``name`` and every name above it."""
    labels = name.split(".")
    return [".".join(labels[at:]) for at in range(len(labels))]


def overlapping(claims: Sequence[Tuple[str, bool]], others: Iterable[Tuple[str, bool]]) -> List[bool]:
    """For each ``(name, whole)`` of ``claims``, whether any of ``others`` claims some of the same names.
    ``whole``: the name and everything under it, else that one name."""
    others = list(others)
    domains = {name for name, whole in others if whole}
    hosts = {name for name, whole in others if not whole}
    # Every name with another's claim at it or under it.
    above = {parent for name, _ in others for parent in _lineage(name)}
    return [any(parent in domains for parent in _lineage(name)) or (name in above if whole else name in hosts) for name, whole in claims]
