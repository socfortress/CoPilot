"""DNS names: the shape the runner accepts, and how names relate to each other.

A name is lowercase letters, digits and hyphens (punycode for the rest), at least two
labels, 253 characters at most. Names the tools report are held to the same shape, so a
name with a wildcard, an underscore (a service record, never a host) or a stray character
from a passive source is dropped, never passed on.
"""

from __future__ import annotations

import re

NAME = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")


def normalize(value: object) -> str | None:
    """`value` as a lowercase name without its final dot, or None when it isn't one."""
    if not isinstance(value, str) or len(value) > 254:
        return None
    name = value.strip().lower()
    if name.endswith("."):
        name = name[:-1]
    return name if NAME.match(name) else None


def under(name: str, domain: str) -> bool:
    """True when `name` is `domain` or a name below it."""
    return name == domain or name.endswith("." + domain)


def parent(name: str) -> str | None:
    """The name one label up, when that is still a name of two labels or more."""
    _, _, rest = name.partition(".")
    return rest if rest.count(".") >= 1 else None
