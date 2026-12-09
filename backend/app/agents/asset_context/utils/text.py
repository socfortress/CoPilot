"""Checking what an analyst types into an agent's asset context (#1410). Pure.

The rules are Customer Knowledge's (``customer_knowledge/services/customer_knowledge.py``), as
talon-analyst is meant to read both: no control or invisible characters and no angle brackets, so a
value can't hide what it says or break out of the block a reader renders it in. A single-line field is
one line with its whitespace collapsed; notes keep their line breaks and tabs.

Every refusal is a fixed text that never repeats the value. The validation handler names the field
before it (``role: can be at most 64 characters``).
"""

import unicodedata
from typing import Any
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

ROLE_MAX = 64
SERVICE_MAX = 64
SERVICES_MAX = 32
#: An owner or a business unit.
NAME_MAX = 128
NOTES_MAX = 4000
TAG_KEY_MAX = 64
TAG_VALUE_MAX = 128
#: The most tags an agent holds.
TAGS_MAX = 50

#: Control and invisible characters: format (zero-width, bidi), surrogates, private use, separators.
_UNSAFE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Zl", "Zp"})
#: Ordinary whitespace: collapsed in a single-line field, kept (as line breaks and tabs) in notes.
_ORDINARY_WHITESPACE = "\t\n\r"

UNSAFE = "can't hold angle brackets, control or invisible characters"
NOT_TEXT = "must be text"
EQUALS_IN_KEY = "a tag's key can't hold '=': write key=value as a key and a value"
EMPTY_KEY = "a tag needs a key"
TOO_MANY_SERVICES = f"at most {SERVICES_MAX} services"
#: The most tag filters one request takes: the Agents page's and the vulnerabilities' (#1434).
MAX_TAG_FILTERS = 10
BAD_TAG_FILTER = f"a tag filter is key or key=value, a key of at most {TAG_KEY_MAX} characters and a value of at most {TAG_VALUE_MAX}"
TOO_MANY_TAG_FILTERS = f"at most {MAX_TAG_FILTERS} tag filters"


class TextProblem(ValueError):
    """A value that can't be saved. Its text is one of the fixed texts above."""


def too_long(limit: int) -> str:
    return f"can be at most {limit} characters"


def _unsafe(text: str) -> bool:
    return any(ch in "<>" or (unicodedata.category(ch) in _UNSAFE_CATEGORIES and ch not in _ORDINARY_WHITESPACE) for ch in text)


def one_line(value: Any, limit: int) -> Optional[str]:
    """``value`` as one clean line, or None when there's nothing in it."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise TextProblem(NOT_TEXT)
    if _unsafe(value):
        raise TextProblem(UNSAFE)
    text = " ".join(value.split())
    if len(text) > limit:
        raise TextProblem(too_long(limit))
    return text or None


def reported(value: Any, limit: int) -> str:
    """What an endpoint reported, as one clean line: unsafe characters dropped rather than refused, cut at
    ``limit``."""
    return " ".join("".join(ch for ch in str(value) if not _unsafe(ch)).split())[:limit]


def notes_text(value: Any) -> Optional[str]:
    """Notes with their line breaks (as ``\\n``) and tabs, trimmed, or None when there's nothing in them."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise TextProblem(NOT_TEXT)
    if _unsafe(value):
        raise TextProblem(UNSAFE)
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > NOTES_MAX:
        raise TextProblem(too_long(NOTES_MAX))
    return text or None


def service_list(values: Optional[Iterable[Any]]) -> List[str]:
    """The services as clean lines, blanks dropped, each once (case-insensitively, the first spelling
    kept), in the order given."""
    kept: List[str] = []
    seen = set()
    for value in values or []:
        text = one_line(value, SERVICE_MAX)
        if text is None or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        kept.append(text)
    if len(kept) > SERVICES_MAX:
        raise TextProblem(TOO_MANY_SERVICES)
    return kept


def tag_key(value: Any) -> str:
    text = one_line(value, TAG_KEY_MAX)
    if text is None:
        raise TextProblem(EMPTY_KEY)
    if "=" in text:
        raise TextProblem(EQUALS_IN_KEY)
    return text


def tag_value(value: Any) -> str:
    """'' for a plain label."""
    return one_line(value, TAG_VALUE_MAX) or ""


def tag_filter(raw: Any) -> Tuple[str, str]:
    """A tag filter's key and value ('' for a key alone), trimmed. The value is what follows the first
    ``=``. Raises ``ValueError`` with ``BAD_TAG_FILTER``."""
    key, _, value = str(raw).partition("=")
    key, value = key.strip(), value.strip()
    if not key or len(key) > TAG_KEY_MAX or len(value) > TAG_VALUE_MAX:
        raise ValueError(BAD_TAG_FILTER)
    return key, value


def tag_filters(requested: Optional[Iterable[Any]]) -> List[str]:
    """The tag filters asked for, each ``key`` or ``key=value`` trimmed, the blank ones left out. Raises
    ``ValueError`` with a fixed text."""
    wanted = [raw for raw in requested or [] if str(raw).strip()]
    if len(wanted) > MAX_TAG_FILTERS:
        raise ValueError(TOO_MANY_TAG_FILTERS)
    return [f"{key}={value}" if value else key for key, value in map(tag_filter, wanted)]
