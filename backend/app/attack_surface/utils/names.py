"""DNS names in a customer's attack surface (#1468).

``NAME`` is the runner's shape for a name (``easm-runner/runner/names.py``; the contract test
compares the two): lower case letters, digits and hyphens, punycode for the rest, at least two
labels, a top label of letters (or punycode) and 253 characters at most. A seed domain must also
pass Customer Knowledge's domain checks, so a shared suffix (``co.uk``) or a public mail
provider's domain is never recorded as a customer's (``checked_seed_domain``).
"""

import re
from typing import Optional

from app.customer_knowledge.services.domains import BAD_DOMAIN
from app.customer_knowledge.services.domains import DomainProblem
from app.customer_knowledge.services.domains import checked_domain

NAME = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")


def normalize(value: object) -> Optional[str]:
    """``value`` as the runner reads a name: lower case, without its final dot. None when it isn't
    one (a wildcard, an underscore, an address, a stray character)."""
    if not isinstance(value, str) or len(value) > 254:
        return None
    name = value.strip().lower()
    if name.endswith("."):
        name = name[:-1]
    return name if NAME.match(name) else None


def under(name: str, domain: str) -> bool:
    """True when ``name`` is ``domain`` or a name below it."""
    return name == domain or name.endswith("." + domain)


def checked_seed_domain(value: object) -> str:
    """A seed domain or name as stored: lower case, IDNA encoded, without its final dot, not a shared
    suffix or a mail provider's domain, and a name the runner takes. Raises ``DomainProblem``."""
    if not isinstance(value, str):
        raise DomainProblem(BAD_DOMAIN)
    domain = checked_domain(value)
    if normalize(domain) != domain:
        raise DomainProblem(BAD_DOMAIN)
    return domain
