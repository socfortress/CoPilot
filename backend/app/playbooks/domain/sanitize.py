"""Sanitize playbook output before it reaches a CoPilot comment (roadmap §1.5).

Node summaries and write-back bodies can carry attacker-influenced text (event fields, intel strings,
alert comments, collection output) and secrets read from endpoints, and an alert comment is visible to
the customer in their portal. Everything here is **pure** (no I/O) so it can be tested exhaustively:

* ``redact_secrets`` replaces secret-looking values (PEM private keys, AWS key ids, JWTs, bearer tokens,
  ``password=``-style pairs, credentials inside URLs/connection strings, well-known token formats) with
  ``[REDACTED]``. Keys and URL schemes are kept so the reader still sees *what* was redacted.
* ``escape_markdown`` neutralises Markdown and HTML so untrusted text renders literally. Escaping is
  deliberately **minimal and context-aware**: comments render as plain text in both UIs today, so every
  escape is visible to the reader — IPs, domains, hashes, Windows paths, ``snake_case`` names, ``#tag`` and
  ``-foo`` stay byte-identical; only what could actually form Markdown/HTML structure is escaped.
* ``clamp`` caps a length with an ellipsis marker, never leaving a dangling escape or a partial entity.

Redaction runs on text whose control/format characters were stripped first, so a zero-width character
can't split a secret past the patterns. Inside ``_render`` a redacted span is a NUL sentinel while
escaping runs (NUL can't be forged: the strip step removes every Cc character), so the marker itself shows
as ``[REDACTED]`` rather than ``\\[REDACTED\\]`` — and any punctuation right after it is escaped, so an
attacker can't turn the marker into a link (``[REDACTED](url)``) or a reference definition.
"""
from __future__ import annotations

import re
import string
import unicodedata
from dataclasses import dataclass
from typing import Callable
from typing import Dict
from typing import List
from typing import Tuple

REDACTED = "[REDACTED]"
_SENTINEL = "\x00"
#: Inputs are pre-truncated to this many characters before any regex runs (bounded work per value).
MAX_SANITIZE_INPUT = 65536
#: The most characters a sanitized (untrusted) comment body may have.
COMMENT_BODY_MAX = 8000
#: Alert-comment prefixes CoPilot machine-reads (``incidents/services/velo_sigma.py`` — first match wins
#: when an exclusion draft is built). A playbook comment must never start with one, or a crafted body
#: (``Full Event Payload:{...}``) would become the event an exclusion rule is drafted from. Copied here
#: because ``domain/`` stays pure; a test pins it against velo_sigma so drift fails loudly.
RESERVED_COMMENT_PREFIXES = ("Velociraptor Sigma", "Full Event Payload:", "Exclusion rule created from this alert:")
_RESERVED_LOWER = tuple(p.lower() for p in RESERVED_COMMENT_PREFIXES)

_ASCII_PUNCT = frozenset(string.punctuation)
_ENTITY_START = re.compile(r"&(?:#[0-9]{1,8}|#[xX][0-9A-Fa-f]{1,8}|[A-Za-z][A-Za-z0-9]{1,31});")

#: Characters that render as blank and are not Cf (Hangul fillers, combining grapheme joiner, braille blank).
_FILLERS = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u3164\uffa0\u2800")
#: Bidi/format characters dropped even from trusted (analyst-typed) text — keeps ZWJ/ZWNJ for emoji/scripts.
_TRUSTED_DROP = frozenset("\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u061c\ufeff")


@dataclass(frozen=True)
class Sanitized:
    """A sanitized text plus what was done to it (for the node result / audit row)."""

    text: str
    redactions: int = 0
    escaped: bool = False
    truncated: bool = False

    def as_dict(self) -> Dict[str, object]:
        return {"text": self.text, "redactions": self.redactions, "escaped": self.escaped, "truncated": self.truncated}


def _is_tag_char(ch: str) -> bool:
    return 0xE0000 <= ord(ch) <= 0xE007F


def strip_unsafe_chars(text: object, *, strict: bool = True) -> str:
    """Remove characters that hide or reorder text.

    ``strict`` (untrusted text): every line break/tab becomes a space, every non-ASCII space a space, and
    every control (Cc), format (Cf — bidi overrides/isolates, zero-width, BOM, the TAG block, soft hyphen),
    surrogate (Cs) and blank filler character is dropped. Non-strict (analyst-typed text): newlines and tabs
    are kept, other controls, surrogates, bidi marks/overrides, BOM and TAG characters are dropped, ZWJ/ZWNJ
    kept.
    """
    s = str(text if text is not None else "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\u2028", "\n").replace("\u2029", "\n").replace("\u0085", "\n")
    out: List[str] = []
    for ch in s:
        cat = unicodedata.category(ch)
        if strict:
            if ch in "\n\t\x0b\x0c" or cat == "Zs":
                out.append(" ")
            elif cat in ("Cc", "Cf", "Cs") or ch in _FILLERS or _is_tag_char(ch):
                continue
            else:
                out.append(ch)
        else:
            if ch in "\n\t":
                out.append(ch)
            elif cat in ("Cc", "Cs") or ch in _TRUSTED_DROP or _is_tag_char(ch):
                continue
            else:
                out.append(ch)
    return "".join(out)


def _single_line(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


# --- secret patterns ---------------------------------------------------------------------------
# Every quantifier is bounded (no catastrophic backtracking); keys and schemes are kept, values replaced.


def _whole(marker: str) -> Callable[["re.Match[str]"], str]:
    return lambda m: marker


def _keep1(marker: str) -> Callable[["re.Match[str]"], str]:
    return lambda m: m.group(1) + marker


def _keep12(marker: str) -> Callable[["re.Match[str]"], str]:
    return lambda m: m.group(1) + m.group(2) + marker


def _userinfo(marker: str) -> Callable[["re.Match[str]"], str]:
    return lambda m: m.group(1) + marker + "@"


def _looks_secret(value: str) -> bool:
    """Whether an unquoted value after ``key: `` looks like a credential rather than a word of prose."""
    v = value.rstrip(".!?:)]}")
    if not v:
        return False
    if any(ch.isdigit() for ch in v) or any(not ch.isalnum() for ch in v):
        return True
    return len(v) >= 16 and v.lower() != v and v.upper() != v


def _keep12_secretish(marker: str) -> Callable[["re.Match[str]"], str]:
    def repl(m: "re.Match[str]") -> str:
        sep, value = m.group(2), m.group(3)
        prose_form = ":" in sep and sep[-1:].isspace() and value[:1] not in ('"', "'", "{")
        if prose_form and not _looks_secret(value):
            return m.group(0)
        return m.group(1) + sep + marker

    return repl


_PATTERNS: List[Tuple["re.Pattern[str]", Callable[[str], Callable[["re.Match[str]"], str]]]] = [
    # (a) PEM / PGP private keys (a BEGIN with no END is redacted to the end of the text).
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----|\Z)",
            re.S,
        ),
        _whole,
    ),
    # (b) credentials embedded in a URI / connection URL: scheme://user:PASSWORD@host
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]{1,20}://[^\s:/@]{1,256}:)[^\s@/]{1,256}@"), _userinfo),
    # (c) JWTs (including alg-none with an empty signature)
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,4096}\.eyJ[A-Za-z0-9_-]{8,4096}\.[A-Za-z0-9_-]{0,4096}"), _whole),
    # (d) AWS access key ids
    (re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA|ANVA|AIPA)[0-9A-Z]{16}\b"), _whole),
    # (e) well-known token formats (GitHub, Slack, Google API, Stripe live, SOCFortress WAF service tokens)
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b"), _whole),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,255}"), _whole),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,255}"), _whole),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}"), _whole),
    (re.compile(r"\b[sr]k_live_[0-9A-Za-z]{16,255}"), _whole),
    (re.compile(r"\bwafst_[A-Za-z0-9_-]{16,255}"), _whole),
    # (f) Authorization header values, plain (``Authorization: Bearer x``) or JSON (``"authorization": "Basic x"``)
    (
        re.compile(
            r"(?i)\b(authorization[\"']?\s{0,3}[:=]\s{0,3}[\"']?(?:bearer|basic|digest|ntlm|negotiate)\s{1,3})"
            r"[A-Za-z0-9._~+/=-]{4,4096}",
        ),
        _keep1,
    ),
    # (g) a standalone bearer token
    (re.compile(r"(?i)\b(bearer\s{1,3})[A-Za-z0-9._~+/-]{16,4096}=*"), _keep1),
    # (h) command-line secret flags: --password x, -Password "x", --token=x
    (
        re.compile(
            r"(?i)(?<![\w-])(--?(?:password|passwd|pwd|token|secret|api-?key)(?:\s{1,3}|=))"
            r"(\"[^\"\n]{0,512}\"|'[^'\n]{0,512}'|[^\s\"'\x00]{1,512})",
        ),
        _keep1,
    ),
    # (j) a connection-string password, whose value runs to the next ``;`` and may hold spaces
    # (``Server=db;Password=p@ss w0rd;``) or be ODBC brace-quoted (``PWD={a;b;c}``). Only in a connection
    # string: right after a ``;``, or first on its line and followed by another ``Key=`` pair.
    (
        re.compile(
            r"(?im)(?:(?<=;)|(?<=;\s)|(?<=;\s\s))((?:password|pwd|accountkey)\s{0,3}=\s{0,3})"
            r"(\{[^}\n]{0,512}\}|[^;\n\x00{][^;\n\x00]{0,511})(?=;|[ \t]*$)",
        ),
        _keep1,
    ),
    (
        re.compile(
            r"(?im)^(\s{0,3}(?:password|pwd|accountkey)\s{0,3}=\s{0,3})"
            r"(\{[^}\n]{0,512}\}|[^;\n\x00{][^;\n\x00]{0,511})(?=;\s{0,3}[A-Za-z][\w ]{0,40}=)",
        ),
        _keep1,
    ),
    # (i) key/value pairs: password=, "token": "...", aws_secret_access_key=, AccountKey=, x-api-key: ...
    # After ``key: `` (a colon then a space) an unquoted value must *look* like a secret (a digit or a
    # symbol, or long and mixed-case), so prose such as "Password: reset by the user" or "Token: expired"
    # is left alone (``_keep12_secretish``). ``=`` pairs and quoted/braced values are always redacted.
    (
        re.compile(
            r"(?i)(?<![\w.-])((?:[\w.-]{0,40}[_.-])?(?:password|passwd|passphrase|pwd|secret|token|api[_-]?key|apikey|access[_-]?key"
            r"|account[_-]?key|private[_-]?key)(?:[_.-][\w.-]{0,40})?)(\s{0,3}[\"']?\s{0,3}[:=]\s{0,3})"
            r"(\"(?:[^\"\\\n]|\\.){0,512}\"|'[^'\n]{0,512}'|\{[^}\n]{0,512}\}|[^\s\"',;&<>\x00]{1,512})",
        ),
        _keep12_secretish,
    ),
]


def _redact(text: str, marker: str = _SENTINEL) -> Tuple[str, int]:
    """Apply every secret pattern in order; return the text and how many values were replaced. With the
    default sentinel marker a later pattern can't match an already-redacted value (no double count)."""
    count = 0
    for pattern, make in _PATTERNS:
        repl = make(marker)
        hits = [0]

        def counted(m: "re.Match[str]", repl=repl, hits=hits) -> str:
            out = repl(m)
            if out != m.group(0):
                hits[0] += 1
            return out

        text = pattern.sub(counted, text)
        count += hits[0]
    return text, count


def redact_secrets(text: object) -> str:
    """Replace secret-looking substrings with ``[REDACTED]`` (idempotent)."""
    s = str(text if text is not None else "").replace(_SENTINEL, "")
    return _redact(s)[0].replace(_SENTINEL, REDACTED)


#: ``incident_management_alerttag.tag`` as the Tag alert block writes it.
TAG_MAX = 50
TAG_EMPTY = "No tag given"
TAG_SECRET = "Refused: the tag looks like it contains a secret"
TAG_TOO_LONG = f"Tag is longer than {TAG_MAX} characters"


def normalize_tag(text: object) -> Tuple[str, str]:
    """``(tag, "")`` as the Tag alert block writes it, or ``("", reason)`` when the block refuses it.

    Control/format characters stripped (strict), whitespace runs collapsed, edges trimmed. Tags are shared
    across the whole deployment, so a secret-looking tag is refused rather than redacted. One definition for
    the block and for the pick list (D14), so a picked tag is written exactly as it was offered."""
    tag = re.sub(r"\s+", " ", strip_unsafe_chars(str(text if text is not None else ""), strict=True)).strip()
    if not tag:
        return "", TAG_EMPTY
    if redact_secrets(tag) != tag:
        return "", TAG_SECRET
    if len(tag) > TAG_MAX:
        return "", TAG_TOO_LONG
    return tag, ""


def _count_redactions(text: str) -> Tuple[str, int]:
    s = text.replace(_SENTINEL, "")
    out, n = _redact(s)
    return out.replace(_SENTINEL, REDACTED), n


# --- markdown / HTML escaping ------------------------------------------------------------------


def _escape_core(s: str) -> str:
    out: List[str] = []
    n = len(s)
    for i, ch in enumerate(s):
        prev = s[i - 1] if i else ""
        nxt = s[i + 1] if i + 1 < n else ""
        if ch == _SENTINEL:
            out.append(ch)
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif ch == "&":
            out.append("&amp;" if _ENTITY_START.match(s, i) else "&")
        elif ch in _ASCII_PUNCT and prev == _SENTINEL:
            # Right after a redaction marker: ``[REDACTED](`` would be a link, ``[REDACTED]:`` a definition.
            out.append("\\" + ch)
        elif ch in "*`[]|":
            out.append("\\" + ch)
        elif ch in "_~":
            out.append(ch if (prev.isalnum() and nxt.isalnum()) else "\\" + ch)
        elif ch == "\\":
            out.append("\\\\" if (not nxt or nxt in _ASCII_PUNCT) else ch)
        else:
            out.append(ch)
    r = "".join(out)
    # Block structure only forms at the start of a line (the text is a single line by now).
    if re.match(r"#{1,6}(?=\s|$)", r) or re.match(r"[-+](?=\s|$|-)", r):
        r = "\\" + r
    else:
        m = re.match(r"\d{1,9}(?=[.)](?:\s|$))", r)
        if m:
            r = r[: m.end()] + "\\" + r[m.end() :]
    return r


def escape_markdown(text: object) -> str:
    """Render untrusted text literally: strip hidden characters, collapse it to one line, and escape what
    could form Markdown or HTML structure (links, images, emphasis, code, tables, headings, lists, tags)."""
    return _escape_core(_single_line(strip_unsafe_chars(str(text if text is not None else ""), strict=True)))


def defang_links(s: str) -> str:
    """``http(s)://`` → ``hxxp(s)://``, ``ftp://`` → ``fxp://`` — no clickable or auto-linked URL."""
    s = re.sub(r"(?i)\b(h)tt(ps?)://", r"\1xx\2://", s)
    return re.sub(r"(?i)\b(f)tp://", r"\1xp://", s)


def clamp(text: str, n: int, marker: str = "…") -> str:
    """Cap ``text`` at ``n`` characters (marker included). Never leaves a dangling escape backslash or a
    partial HTML entity at the cut."""
    if n <= 0:
        return ""
    if len(text) <= n:
        return text
    cut = text[: max(0, n - len(marker))]
    cut = re.sub(r"&[#A-Za-z0-9]{0,32}$", "", cut)
    trailing = len(cut) - len(cut.rstrip("\\"))
    if trailing % 2:
        cut = cut[:-1]
    return cut + marker


def neutralize_reserved_prefix(text: str) -> str:
    """Prefix a body that starts like a machine-read CoPilot comment, so nothing parses it as one."""
    stripped = text.lstrip()
    if stripped.lower().startswith(_RESERVED_LOWER):
        return "Playbook: " + stripped
    return text


def _render(text: object) -> Tuple[str, int]:
    s = str(text if text is not None else "")[:MAX_SANITIZE_INPUT]
    s = _single_line(strip_unsafe_chars(s, strict=True))
    s, count = _redact(s)
    s = defang_links(_escape_core(s))
    return s.replace(_SENTINEL, REDACTED), count


def render_untrusted(text: object, *, limit: int) -> Sanitized:
    """Untrusted text → one inert, redacted, defanged line of at most ``limit`` characters."""
    s, count = _render(text)
    out = clamp(s, limit)
    return Sanitized(text=out, redactions=count, escaped=True, truncated=len(out) != len(s))


def sanitize_comment_body(text: object, *, untrusted: bool) -> Sanitized:
    """The body a write-back node posts. Untrusted (bound to fetched/endpoint data, or of unknown
    provenance): stripped, collapsed to one line, redacted, escaped, defanged and capped. Trusted (an
    analyst-typed literal): keeps its Markdown and line breaks, but bidi/control characters are stripped,
    secrets still redacted and the length capped. Either way it can't start like a machine-read CoPilot
    comment."""
    if untrusted:
        s, count = _render(text)
        s = neutralize_reserved_prefix(s)
        out = clamp(s, COMMENT_BODY_MAX)
        return Sanitized(text=out, redactions=count, escaped=True, truncated=len(out) != len(s))
    s = strip_unsafe_chars(str(text if text is not None else "")[:MAX_SANITIZE_INPUT], strict=False).strip()
    s, count = _count_redactions(s)
    s = neutralize_reserved_prefix(s)
    out = clamp(s, COMMENT_BODY_MAX)
    return Sanitized(text=out, redactions=count, escaped=False, truncated=len(out) != len(s))
