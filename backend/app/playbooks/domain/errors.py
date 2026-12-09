"""Fixed, truthful texts for a block that failed (R46). Pure: no I/O.

An upstream failure (a connector that can't be reached, a key that was refused, an answer CoPilot can't read) used to
reach the block card, the run row and the approval history verbatim: a connector's URL (admin-only configuration),
a Pydantic dump with its pydantic.dev link, an exception repr. Every such failure now reads as one fixed sentence per
failure class (``node_failure``), named after the block's app (``nodes.APPS`` labels), and the class name plus a code
location go to the log (never the message, the URL or a key).

``classify`` decides the class from the exception's *type* first (httpx, requests/urllib3, Elasticsearch, gRPC,
Pydantic, JSON), then from the *shape* of its message (the connector services return ``success=False`` dicts with a
text, and some routes wrap them in an ``HTTPException(500)``). A message is only matched, after its locations (URLs,
addresses, ``host=``/``port=``) are stripped so a host name can't steer the class: it is never relayed, logged or
stored. Anything unknown is ``internal`` ("This block failed; details are in the CoPilot log"), which is always true.
A database-driver error anywhere in the chain is ``internal`` too, so a MySQL outage never reads as an upstream one.

CoPilot's own refusals (an ``HTTPException`` 4xx whose detail is a fixed text the routes already wrote) pass through
unchanged when ``is_safe_text`` accepts them, else they read as ``REFUSED_FALLBACK``.
"""
from __future__ import annotations

import os
import re
import traceback
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

import httpx
import pydantic
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.playbooks.domain.sanitize import redact_secrets

#: Every failure class ``node_failure`` knows.
FAILURE_KINDS: Tuple[str, ...] = (
    "unreachable",
    "timeout",
    "auth",
    "sign_in",
    "rate_limited",
    "not_configured",
    "bad_request",
    "bad_response",
    "upstream_error",
    "unconfirmed",
    "refused",
    "internal",
)

INTERNAL_FAILURE = "This block failed; details are in the CoPilot log"
REFUSED_FALLBACK = "CoPilot refused this block's request"

#: kind -> text; ``{app}`` is the app's label (filled with ``str.replace``, never ``format``).
_TEMPLATES = {
    "unreachable": "{app} could not be reached",
    "timeout": "{app} did not answer in time",
    "auth": "{app} rejected CoPilot's credentials",
    "sign_in": "CoPilot could not sign in to {app}: it could not be reached or it rejected CoPilot's credentials",
    "rate_limited": "{app} is limiting CoPilot's requests; try again later",
    "not_configured": "{app} is not configured in CoPilot",
    "bad_request": "The request to {app} was not valid; check this block's inputs",
    "bad_response": "{app} answered, but CoPilot could not read the answer",
    "upstream_error": "{app} answered with an error",
    "unconfirmed": "{app} did not confirm the result; the action may have run, so check the endpoint before running it again",
}

#: For a block that changes an endpoint, these classes can't tell "never sent" from "sent, then the wait failed", so
#: they read as ``unconfirmed`` (the action may have run): an approver must never re-run a command that already ran.
UNCONFIRMED_ON_CHANGE: FrozenSet[str] = frozenset({"timeout", "upstream_error", "bad_response", "unreachable", "internal"})
#: Of those, the ones that still mean "never sent" when the block marked the failure ``ActionNotStarted``.
_NOT_STARTED_KINDS: FrozenSet[str] = frozenset({"unreachable"})
#: A flow id CoPilot may name in a text (talon-analyst's ``F.[A-Za-z0-9]{1,64}`` form).
_FLOW_ID = re.compile(r"F\.[A-Za-z0-9]{1,64}")

#: Longest text ``is_safe_text`` accepts, and the most of a message ``classify_message`` reads.
SAFE_TEXT_MAX = 500
MESSAGE_SCAN_MAX = 4000
#: How many links of an exception chain are read.
CHAIN_MAX = 6


def node_failure(kind: str, app_label: Optional[str], refusal: Optional[str] = None) -> str:
    """The fixed text for a failure class. Never raises.

    ``refused`` gives ``refusal`` when it is safe text, else ``REFUSED_FALLBACK``; ``internal``, an unknown kind or
    an empty label gives ``INTERNAL_FAILURE``."""
    try:
        if kind == "refused":
            return refusal if is_safe_text(refusal) else REFUSED_FALLBACK
        template = _TEMPLATES.get(kind)
        label = app_label.strip() if isinstance(app_label, str) else ""
        if template is None or not label:
            return INTERNAL_FAILURE
        return template.replace("{app}", label)
    except Exception:
        return INTERNAL_FAILURE


#: RB-7: the failure classes every later item of a for-each would meet too (the app is limiting CoPilot's requests, or
#: it isn't configured in CoPilot), so any loop stops after the item that met one.
LOOP_STOP_KINDS: Tuple[str, ...] = ("rate_limited", "not_configured")


def loop_stop_kind(error: object, app_label: Optional[str]) -> Optional[str]:
    """RB-7: the ``LOOP_STOP_KINDS`` class whose fixed text (``node_failure`` for ``app_label``) ``error`` is exactly,
    else ``None``. Pure; never raises.

    A block with no app label (a database or logic block) never stops a loop: every kind's text for it is
    ``INTERNAL_FAILURE``, so matching it would stop the loop on any internal failure."""
    try:
        if not isinstance(error, str) or not error:
            return None
        if not isinstance(app_label, str) or not app_label.strip():
            return None
        for kind in LOOP_STOP_KINDS:
            if error == node_failure(kind, app_label):
                return kind
        return None
    except Exception:
        return None


class ActionNotStarted(Exception):
    """Raised ``from`` a change block's failure *before* it dispatched anything to the endpoint (a host check, a
    connection that never opened). ``failure_for`` reads past it: the class and a refusal come from what it wraps."""

    def __init__(self) -> None:
        super().__init__("")


def is_flow_id(value: object) -> bool:
    """Whether ``value`` is a well-formed Velociraptor flow id (``F.`` and 1..64 letters or digits)."""
    return isinstance(value, str) and _FLOW_ID.fullmatch(value) is not None


def unconfirmed_text(app_label: Optional[str], flow_id: object = None) -> str:
    """``unconfirmed``'s text, naming the flow to check when ``flow_id`` is a well-formed Velociraptor flow id."""
    text = node_failure("unconfirmed", app_label)
    if text != INTERNAL_FAILURE and is_flow_id(flow_id):
        return text.replace("check the endpoint", f"check flow {flow_id} on the endpoint")
    return text


def known_failure_texts(labels: Iterable[str]) -> Set[str]:
    """Every text ``node_failure`` can give for these labels (every kind but ``refused``), plus the two fixed ones."""
    out = {INTERNAL_FAILURE, REFUSED_FALLBACK}
    for label in labels:
        for kind in FAILURE_KINDS:
            if kind != "refused":
                out.add(node_failure(kind, label))
    return out


# --- what a text may carry ----------------------------------------------------------------------------------------
#: A dotless ``host:port`` (a Docker service name, ``localhost:55000``); a few words that precede a number in an
#: error ("status:429", "code:503", "line:12") are not hosts.
_DOTLESS_HOST_PORT = r"\b(?!(?:status|code|http|https|error|errno|line|attempt|retry|retries)\b)[a-z][a-z0-9_-]{0,62}:\d{2,5}\b"
_LEAK_MARKERS = re.compile(
    r"://"
    r"|\bwww\."
    r"|\b(?:\d{1,3}\.){3}\d{1,3}:\d{1,5}\b"
    r"|\[[0-9a-f:.]{2,45}\]:\d{1,5}"
    r"|\b[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){1,10}:\d{2,5}\b"
    r"|" + _DOTLESS_HOST_PORT + r"|\b(?:\d{1,3}\.){3}\d{1,3}\b"
    r"|host='"
    r"|port=\d"
    r"|pydantic"
    r"|traceback"
    r"|most recent call"
    r"|errno"
    r"|object at 0x",
    re.IGNORECASE,
)
#: An exception repr (``ConnectError(``, ``ValueError(``...): case-sensitive.
_EXC_REPR = re.compile(r"\b[A-Z]\w{0,60}(?:Error|Exception|Timeout)\(")
_CC = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def has_leak_marker(text: object) -> bool:
    """Whether a text of any length carries a location, a dump or an exception repr (no length or redaction rule)."""
    if not isinstance(text, str):
        return False
    return bool(_LEAK_MARKERS.search(text) or _EXC_REPR.search(text))


def is_safe_text(text: object) -> bool:
    """A text CoPilot may show as a block's error: 1..500 characters, no control character, nothing
    ``redact_secrets`` would change, no URL, address, ``host=``/``port=``, dump or exception repr."""
    try:
        if not isinstance(text, str) or not text.strip() or len(text) > SAFE_TEXT_MAX:
            return False
        if _CC.search(text):
            return False
        if redact_secrets(text) != text:
            return False
        return not has_leak_marker(text)
    except Exception:
        return False


# --- exceptions -----------------------------------------------------------------------------------------------------
def exception_chain(exc: Optional[BaseException]) -> List[BaseException]:
    """``exc``, then its ``__cause__`` (or else ``__context__``), and so on: at most ``CHAIN_MAX`` links, cycle-safe."""
    out: List[BaseException] = []
    seen: Set[int] = set()
    cur = exc
    while cur is not None and len(out) < CHAIN_MAX and id(cur) not in seen:
        seen.add(id(cur))
        out.append(cur)
        cur = cur.__cause__ if cur.__cause__ is not None else cur.__context__
    return out


def exception_chain_names(exc: Optional[BaseException]) -> str:
    """The chain's class names, outermost first (``HTTPException<-ConnectError``): what the log may carry."""
    return "<-".join(type(e).__name__ for e in exception_chain(exc)) or "None"


def failure_location(exc: Optional[BaseException]) -> str:
    """Where it was raised, as ``file.py:line in function``: the innermost frame under ``app/``, else the innermost
    frame. Never a message."""
    try:
        tb = getattr(exc, "__traceback__", None)
        frames = [(f.f_code.co_filename, lineno, f.f_code.co_name) for f, lineno in traceback.walk_tb(tb)]
        if not frames:
            return "unknown location"
        ours = [fr for fr in frames if "/app/" in fr[0].replace("\\", "/")]
        filename, lineno, func = (ours or frames)[-1]
        return f"{os.path.basename(filename)}:{lineno} in {func}"
    except Exception:
        return "unknown location"


def _int(value: object) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _module(exc: BaseException) -> str:
    return getattr(type(exc), "__module__", "") or ""


def _mro_names(exc: BaseException) -> Set[str]:
    return {c.__name__ for c in type(exc).__mro__}


def _from(exc: BaseException, prefixes: Tuple[str, ...]) -> bool:
    module = _module(exc)
    return any(module == p or module.startswith(p + ".") for p in prefixes)


_SEARCH_MODULES = ("elasticsearch", "elasticsearch7", "elasticsearch8", "opensearchpy", "opensearch")


def http_status(exc: Optional[BaseException]) -> Optional[int]:
    """The HTTP status an *upstream* answered with (an httpx/requests ``.response``, an Elasticsearch error's int
    ``status_code``), anywhere in the chain. Never a starlette ``HTTPException``'s status: that one is CoPilot's."""
    for link in exception_chain(exc):
        if isinstance(link, StarletteHTTPException):
            continue
        try:
            code = _int(getattr(getattr(link, "response", None), "status_code", None))
            if code is None and _from(link, _SEARCH_MODULES):
                code = _int(getattr(link, "status_code", None))
        except Exception:
            code = None
        if code is not None:
            return code
    return None


def refusal_text(exc: Optional[BaseException]) -> Optional[str]:
    """CoPilot's own refusal: an ``HTTPException`` 4xx with a text detail (unchecked), else ``None``."""
    if isinstance(exc, StarletteHTTPException) and 400 <= int(exc.status_code or 0) < 500 and isinstance(exc.detail, str):
        return exc.detail
    return None


_DB_MODULES = ("sqlalchemy", "pymysql", "aiomysql", "asyncmy", "aiosqlite", "sqlite3", "MySQLdb")
#: Programming errors: their message is never read as an upstream's (a ``KeyError('timeout')`` is a bug).
_PROGRAMMING_ERRORS = (
    KeyError,
    AttributeError,
    TypeError,
    IndexError,
    NameError,
    AssertionError,
    NotImplementedError,
    ZeroDivisionError,
    RecursionError,
)
_CONNECT_TIMEOUTS = {"ConnectTimeout", "ConnectTimeoutError"}
_TIMEOUTS = {"ReadTimeout", "ReadTimeoutError", "ConnectionTimeout", "Timeout", "TimeoutError"}
_CONNECTION = {
    "ConnectionError",
    "NewConnectionError",
    "MaxRetryError",
    "ConnectionRefusedError",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "gaierror",
}
_REQUEST_SUFFIXES = ("Request", "Body", "Params", "Create", "Update")
_CERT_ALERT = re.compile(r"alert[ _](?:certificate[ _](?:expired|required|revoked)|bad[ _]certificate|unknown[ _]ca)")


def _status_kind(code: Optional[int]) -> Optional[str]:
    if code is None:
        return None
    if code in (401, 403, 407):
        return "auth"
    if code == 429:
        return "rate_limited"
    if code in (400, 422):
        return "bad_request"
    if 400 <= code < 600:
        return "upstream_error"
    return None


def _text_of(exc: BaseException) -> str:
    try:
        if isinstance(exc, StarletteHTTPException):
            return exc.detail if isinstance(exc.detail, str) else ""
        return str(exc)[:MESSAGE_SCAN_MAX]
    except Exception:
        return ""


def _typed_kind(link: BaseException) -> Optional[str]:
    """The class from the exception's type alone, or ``None``."""
    if isinstance(link, httpx.ConnectTimeout):
        return "unreachable"
    if isinstance(link, httpx.TimeoutException):
        return "timeout"
    if isinstance(link, httpx.HTTPStatusError):
        try:
            return _status_kind(_int(link.response.status_code)) or "upstream_error"
        except Exception:
            return "upstream_error"
    if isinstance(link, (httpx.DecodingError, httpx.TooManyRedirects)):
        return "bad_response"
    if isinstance(link, httpx.TransportError):
        return "unreachable"
    if isinstance(link, pydantic.ValidationError):
        title = str(getattr(link, "title", "") or "")
        return "bad_request" if title.endswith(_REQUEST_SUFFIXES) else "bad_response"
    names = _mro_names(link)
    if "JSONDecodeError" in names:
        return "bad_response"
    if names & _CONNECT_TIMEOUTS:
        return "unreachable"
    if names & _TIMEOUTS:
        return "timeout"
    if "SSLError" in names:
        return "auth" if _CERT_ALERT.search(_text_of(link).lower()) else "unreachable"
    if "HTTPError" in names and _from(link, ("requests", "urllib3")):
        try:
            code = _int(getattr(getattr(link, "response", None), "status_code", None))
        except Exception:
            code = None
        if code is not None:
            return _status_kind(code) or "upstream_error"
    if names & _CONNECTION:
        return "unreachable"
    if names & {"AuthenticationException", "AuthorizationException"}:
        return "auth"
    if "RequestError" in names and _from(link, _SEARCH_MODULES):
        return "bad_request"
    if "TransportError" in names and _from(link, _SEARCH_MODULES):
        try:
            code = _int(getattr(link, "status_code", None))
        except Exception:
            code = None
        if code is not None:
            return _status_kind(code)
    if any("RpcError" in n for n in names):
        if _CERT_ALERT.search(_text_of(link).lower()):
            return "auth"
        try:
            code_name = str(link.code().name)  # type: ignore[attr-defined]
        except Exception:
            code_name = ""
        return {
            "UNAVAILABLE": "unreachable",
            "DEADLINE_EXCEEDED": "timeout",
            "UNAUTHENTICATED": "auth",
            "PERMISSION_DENIED": "auth",
            "INVALID_ARGUMENT": "bad_request",
        }.get(code_name)
    return None


def classify(exc: Optional[BaseException]) -> Optional[str]:
    """The failure class of an exception, or ``None`` (unknown: ``internal``). A database-driver error anywhere in the
    chain is ``None``; then each link's type decides (a starlette ``HTTPException`` never does); then each link's
    message shape. Never raises."""
    try:
        chain = exception_chain(exc)
        if any(_from(link, _DB_MODULES) for link in chain):
            return None
        for link in chain:
            if isinstance(link, StarletteHTTPException):
                continue
            kind = _typed_kind(link)
            if kind:
                return kind
        # A bug anywhere in the chain is ours, even when a service wrapped its text in an HTTPException(500, f"...{e}").
        if any(isinstance(link, _PROGRAMMING_ERRORS) for link in chain):
            return None
        for link in chain:
            kind = classify_message(_text_of(link))
            if kind:
                return kind
    except Exception:
        return None
    return None


# --- message shapes -------------------------------------------------------------------------------------------------
_LOCATIONS = re.compile(
    r"[a-z][a-z0-9+.-]{0,20}://\S*"
    r"|\[[0-9a-f:.]{2,45}\](?::\d{1,5})?"
    r"|\bipv[46]:\S*"
    r"|host=(?:'[^']{0,300}'|\"[^\"]{0,300}\"|\S*)"
    r"|port=\d{1,5}"
    r"|\b\d{1,3}(?:\.\d{1,3}){3}(?::\d{1,5})?\b"
    r"|\b[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){1,10}:\d{1,5}\b"
    r"|" + _DOTLESS_HOST_PORT,
    re.IGNORECASE,
)

#: (kind, pattern), first match wins. Matched on the lowercased text with its locations stripped.
_MESSAGE_TABLE: Tuple[Tuple[str, "re.Pattern[str]"], ...] = tuple(
    (kind, re.compile(pattern))
    for kind, pattern in (
        ("not_configured", r"no .{0,40} connector found|please update the .{0,40} connector url|not configured|no license key"),
        ("sign_in", r"could not authenticate|failed to re-?authenticate"),
        ("auth", _CERT_ALERT.pattern),
        (
            "auth",
            r"returned http 40[13]|\b40[13]\b client error|unauthori[sz]ed|forbidden|auth_required|authenticationexception"
            r"|security_exception|unauthenticated|permission[_ ]denied",
        ),
        ("rate_limited", r"\b429\b|too many requests|rate.?limit"),
        ("unreachable", r"connect ?timeout|connection timed out"),
        ("timeout", r"read ?time ?out|timed out|deadline[_ ]exceeded|\btimeout\b"),
        (
            "unreachable",
            r"failed to reach|max retries exceeded|connection (?:refused|reset|aborted)|newconnectionerror|connecterror"
            r"|name or service not known|getaddrinfo|name resolution|no route to host|network is unreachable"
            r"|failed to (?:connect|establish)|certificate[_ ]verify[_ ]failed|handshake failed|\bunavailable\b|unreachable",
        ),
        ("bad_response", r"non-json|unexpected response shape|has no connection at|expecting value|jsondecodeerror|validation error"),
        (
            "bad_request",
            r"search_phase_execution_exception|parse_exception|failed to parse query|query_shard_exception|returned http 4(?:00|22)",
        ),
        ("upstream_error", r"graphql error|returned http [45]\d\d|\b5\d\d server error|internal server error|bad gateway"),
    )
)


def strip_locations(text: str) -> str:
    """``text`` with its URLs, addresses, ``host=``/``port=`` and ``ipv4:`` targets replaced by a space."""
    return _LOCATIONS.sub(" ", text)


def classify_message(text: object) -> Optional[str]:
    """The failure class a connector's message describes, or ``None``. The text is only matched: never returned,
    logged or stored."""
    if not isinstance(text, str) or not text:
        return None
    try:
        scan = strip_locations(text[:MESSAGE_SCAN_MAX]).lower()
        for kind, pattern in _MESSAGE_TABLE:
            if pattern.search(scan):
                return kind
    except Exception:
        return None
    return None


# --- the two entry points the engine uses ---------------------------------------------------------------------------
def _upstream_kind_below(chain: List[BaseException]) -> Optional[str]:
    """The typed class of an upstream error under a CoPilot ``HTTPException`` (Velociraptor's client raises its own 403
    over a gRPC ``PERMISSION_DENIED``), or ``None`` when nothing under it came from an upstream."""
    for link in chain:
        if isinstance(link, (StarletteHTTPException, ActionNotStarted)):
            continue
        kind = _typed_kind(link)
        if kind:
            return kind
    return None


def failure_for(exc: BaseException, app_label: Optional[str], *, change: bool = False) -> Tuple[str, str]:
    """``(kind, text)`` for an exception a block raised. Never raises.

    A 4xx ``HTTPException`` is CoPilot's refusal (its detail when safe, else ``REFUSED_FALLBACK``), unless an upstream
    error sits under it: then that error's class decides. Without an app label (a database or logic block, a session
    failure) the rest is ``internal``; otherwise the classified kind's fixed text. For a block that changes an endpoint
    (``change``), a class that can't tell "never sent" from "sent" reads ``unconfirmed``, unless the block marked the
    failure ``ActionNotStarted`` and the class still means "never sent"."""
    try:
        chain = exception_chain(exc)
        not_started = any(isinstance(link, ActionNotStarted) for link in chain)
        head_at = next((i for i, link in enumerate(chain) if not isinstance(link, ActionNotStarted)), None)
        if head_at is None:
            return "internal", INTERNAL_FAILURE
        head, below = chain[head_at], chain[head_at + 1 :]
        if isinstance(head, StarletteHTTPException) and 400 <= int(head.status_code or 0) < 500:
            upstream = _upstream_kind_below(below)
            if upstream is None:
                return "refused", node_failure("refused", app_label, refusal_text(head))
            kind = upstream
        else:
            kind = classify(head) or "internal"
        if not app_label:
            return "internal", INTERNAL_FAILURE
        if change and kind in UNCONFIRMED_ON_CHANGE and not (not_started and kind in _NOT_STARTED_KINDS):
            kind = "unconfirmed"
        return kind, node_failure(kind, app_label)
    except Exception:
        return "internal", INTERNAL_FAILURE


def failure_for_text_kind(text: object, app_label: Optional[str]) -> Tuple[Optional[str], object]:
    """``(kind, text)`` for an error text a block *returned*: kept (kind ``None``) when empty or safe, else the fixed
    text of the class its shape describes (``internal`` without a label or a class)."""
    if text is None or text == "":
        return None, text
    if is_safe_text(text):
        return None, text
    kind = classify_message(text) if isinstance(text, str) else None
    if not app_label:
        return "internal", INTERNAL_FAILURE
    kind = kind or "internal"
    return kind, node_failure(kind, app_label)


def failure_for_text(text: object, app_label: Optional[str]) -> object:
    """The text a block's returned error is shown as (see ``failure_for_text_kind``)."""
    return failure_for_text_kind(text, app_label)[1]
