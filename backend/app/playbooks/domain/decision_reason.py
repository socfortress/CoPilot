"""RB-10: the reason a person gives when denying or withdrawing a change action. Pure.

The reason is the decider's own words, stored as the decided block's ``error`` (``services.runs.deny_node`` /
``withdraw_node``) and audited with the decision. It is untrusted text: the run card binds it as plain text, no log line
carries more than its length, and no refusal ever repeats it.

``clean_decision_reason`` checks, in this order:

1. a value that isn't text is refused (``REASON_NOT_TEXT``);
2. a raw value longer than ``4 * DECISION_REASON_MAX`` characters is refused (``REASON_TOO_LONG``) before anything scans
   it, so a huge body costs nothing (a mostly-blank one whose trimmed text would fit is refused too: accepted);
3. CRLF and a lone CR are folded to a newline;
4. any control character but tab and newline (Cc), and any format (Cf), surrogate (Cs), line separator (Zl) or paragraph
   separator (Zp) character is refused (``REASON_HIDDEN_CHARS``). This comes **before** the trim, so a ``strip()`` can
   never silently drop an edge U+2028 or U+001F and accept a value that held one;
5. the text is trimmed; empty means no reason (``None``);
6. more than ``DECISION_REASON_MAX`` code points is refused (``REASON_TOO_LONG``).

Every message is a fixed text: none formats the value.
"""
from __future__ import annotations

import unicodedata
from typing import Any
from typing import Optional

#: The longest reason, in code points, after trimming.
DECISION_REASON_MAX = 500
#: The longest raw value looked at (before trimming): anything longer is refused unscanned.
_RAW_CAP = 4 * DECISION_REASON_MAX

REASON_NOT_TEXT = "A reason must be text"
REASON_TOO_LONG = f"A reason is at most {DECISION_REASON_MAX} characters"
REASON_HIDDEN_CHARS = (
    "A reason can't contain control or invisible characters, or line or paragraph separators (tabs and new lines are fine)"
)

_REFUSED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
_ALLOWED_CONTROLS = frozenset({"\t", "\n"})


def clean_decision_reason(value: Any) -> Optional[str]:
    """The reason as stored (trimmed, CRLF folded), or ``None`` for no reason. Raises ``ValueError`` with a fixed text
    (never the value) for anything refused. Pure."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(REASON_NOT_TEXT)
    if len(value) > _RAW_CAP:
        raise ValueError(REASON_TOO_LONG)
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    for ch in text:
        if ch not in _ALLOWED_CONTROLS and unicodedata.category(ch) in _REFUSED_CATEGORIES:
            raise ValueError(REASON_HIDDEN_CHARS)
    text = text.strip()
    if not text:
        return None
    if len(text) > DECISION_REASON_MAX:
        raise ValueError(REASON_TOO_LONG)
    return text
