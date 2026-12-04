r"""Which single file an automated investigation may collect from an endpoint (talon-analyst plan AP-6f).

Automation level 2 may collect one file per start through Velociraptor's ``Generic.Collectors.File``
(``talon_automation``). talon-analyst names the file, so CoPilot checks it here, and talon-analyst runs
the same rules before it asks: **both repos run the shared vectors**
(``backend/tests/fixtures/talon_file_path_vectors.json``, copied byte for byte, its SHA-256 pinned in
both test suites), so a rule changes in both repos together. Pure: the standard library only, no I/O,
no logging, and a refusal's ``reason`` is a fixed text that never contains the path.

``check`` answers, in this order:

1. ``FILE_PATH_REFUSED``: the path isn't exactly one file in canonical form (``canonical_path``).
   Nothing is resolved or normalised: a path that would need it is refused. On both systems: 1 to
   1,024 characters, already NFC; no control, format, surrogate, private-use or unassigned character
   and no line or paragraph separator (new lines, bidi overrides, zero-width characters); none of
   U+017F, U+212A, U+212B, U+0130 and U+0131 (Go's case mapping turns them into ASCII letters); no
   ``,`` or ``"`` (the spec is a CSV) and no glob character (``* ? [ ] { }``); and the first segment
   doesn't start with white space (the spec's CSV reader drops it, below). Linux: absolute, ``/``
   collapsed, no ``\`` and no ``.`` or ``..`` segment. Windows: ``/`` read as ``\``, a drive letter
   (upper-cased) and ``:\`` first (so no ``\\?\``, ``\\.\``, ``\??\`` or UNC path), ``\`` collapsed,
   no ``<``, ``>`` or ``|``, and no segment that is ``.`` or ``..``, ends in a dot or a space, has a
   ``:`` (a stream) or ``~`` and a digit (an 8.3 name), is a device name (``CON``, ``nul.txt``,
   ``COM1``...), or names the device namespace or a shadow copy (``GLOBALROOT``,
   ``HarddiskVolume...``, ``Device`` first). The case is kept; Windows compares ``comparison_key``
   (``str.casefold``).
2. ``FILE_DENIED``: the deny list (``is_denied``): credentials, keys, hives, memory, swap and crash
   dumps, Wi-Fi and VPN profiles, NTFS metadata and the agents' own configuration, by directory and by
   name, compared casefolded on both systems (a secrets filter only refuses more that way). On Linux
   ``/var/run`` and ``/var/lock`` are denied with ``/run``, whose aliases they are.
3. ``FILE_NOT_ALLOWED``: no valid glob of the admin's ``file_allow_globs`` for the OS matches
   (``allowed``). An invalid glob is ignored, so a policy without a valid one collects nothing.

**The collection spec is literal** (``collection_spec``): ``Root`` is the drive (``C:``) or ``/``, and
the ``collectionSpec`` CSV has one ``Glob`` row, the rest of the path, nothing doubled or escaped (the
manual route's VQL unescaping, ``vql_string_literal_value``, read ``\x0a`` in a path as a new line,
i.e. a second glob). Velociraptor reads the CSV with ``parse_csv``, which drops white space at the
start of a field (``TrimLeadingSpace``, Go's ``unicode.IsSpace``); ``spec_rows`` reads a spec the same
way, and ``collection_spec`` checks that its spec reads back as the path.

**After the flow** each upload's ``SourceFile`` must be the requested file (``source_matches``):
Velociraptor's glob compares a plain path component with ``strings.EqualFold`` on every OS, so on
Linux a request can also collect a name that differs only in case (the finisher then deletes the
flow; a case variant of a denied path is denied too, since the deny list is casefolded).

**Links are not seen here.** The rules check the path asked for, not what is at it. On Windows the
collection reads the raw NTFS (``talon_file_collections.FILE_ACCESSORS``), which follows no link. On
Linux the OS's API reads it, so a symbolic link at an allowed path is read as its target, under the
link's name. The finisher keeps nothing stored at another size than the one listed for the request
(``talon_file_collections.upload_matches``): that catches a link listed at its own size, as Windows
lists one, but not one listed (or padded) to its target's. talon-analyst's plan records what is left
(AP-6f, "Links on the endpoint"); closing it needs an artifact that skips links.

Every check fails closed: an unknown OS, a value that isn't text or a path that isn't canonical is
refused (``canonical_path``, ``comparison_key`` and ``collection_spec`` raise ``PathRefused``; the
predicates answer ``False``, and ``is_denied`` answers ``True``).
"""
import csv
import io
import re
import unicodedata
from typing import Any
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

FILE_PATH_REFUSED = "FILE_PATH_REFUSED"
FILE_DENIED = "FILE_DENIED"
FILE_NOT_ALLOWED = "FILE_NOT_ALLOWED"
#: The keys of ``talon_automation_policy.file_allow_globs``.
OS_NAMES = ("windows", "linux")
MAX_PATH = 1024
MAX_GLOB = 512


class PathRefused(ValueError):
    """A path (or spec) the rules refuse: ``code`` is one of the three codes, ``reason`` a fixed text
    that never contains the path."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


# ── fixed texts ───────────────────────────────────────────────────────────────
_UNKNOWN_OS = "the operating system is neither windows nor linux"
_NOT_TEXT = "the path is not text"
_EMPTY = "the path is empty"
_TOO_LONG = "the path is longer than 1024 characters"
_INVISIBLE = "the path has a control, format, surrogate, private-use or unassigned character, or a line or paragraph separator"
_GO_FOLDING = "the path has a character Go's case mapping turns into an ASCII letter (U+017F, U+212A, U+212B, U+0130, U+0131)"
_CSV_CHARACTER = "the path has a comma or a double quote"
_GLOB_CHARACTER = "the path has a glob character (* ? [ ] { })"
_LINUX_CHARACTER = "a Linux path may not have a backslash"
_WINDOWS_CHARACTER = "a Windows path may not have <, > or |"
_NOT_NFC = "the path is not in Unicode normalization form NFC"
_NO_DRIVE = "a Windows path must start with a drive letter, a colon and a backslash"
_NOT_ABSOLUTE = "a Linux path must start with /"
_TRAILING_SEPARATOR = "the path ends with a separator: a directory, not a file"
_DOT_SEGMENT = "the path has a . or .. segment"
_LEADING_WHITE_SPACE = "the path's first segment starts with white space, which Velociraptor's CSV reader drops"
_TRAILING_DOT_OR_SPACE = "a Windows path segment may not end with a dot or a space"
_STREAM = "a Windows path segment may not have a colon (an alternate data stream)"
_SHORT_NAME = "a Windows path segment may not have ~ followed by a digit (an 8.3 short name)"
_DEVICE_NAME = "a Windows path segment may not be a reserved device name"
_DEVICE_NAMESPACE = "a Windows path may not name GLOBALROOT, a HarddiskVolume or the Device namespace"
_NOT_CANONICAL = "the path is not in canonical form"
_BAD_SPEC = "the collection spec is not a one-column CSV headed Glob"
_NOT_READ_BACK = "Velociraptor would not read the path back from the collection spec"
#: Every refusal's text (the tests check a refusal never says anything else).
_REASONS = frozenset(
    {
        _UNKNOWN_OS,
        _NOT_TEXT,
        _EMPTY,
        _TOO_LONG,
        _INVISIBLE,
        _GO_FOLDING,
        _CSV_CHARACTER,
        _GLOB_CHARACTER,
        _LINUX_CHARACTER,
        _WINDOWS_CHARACTER,
        _NOT_NFC,
        _NO_DRIVE,
        _NOT_ABSOLUTE,
        _TRAILING_SEPARATOR,
        _DOT_SEGMENT,
        _LEADING_WHITE_SPACE,
        _TRAILING_DOT_OR_SPACE,
        _STREAM,
        _SHORT_NAME,
        _DEVICE_NAME,
        _DEVICE_NAMESPACE,
        _NOT_CANONICAL,
        _BAD_SPEC,
        _NOT_READ_BACK,
    },
)

# ── characters ────────────────────────────────────────────────────────────────
#: Cc, Cf, Cs, Co, Cn, Zl, Zp: new lines, tabs, bidi overrides, zero-width characters, lone surrogates,
#: private-use and unassigned characters.
_REFUSED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
#: ſ, the Kelvin and Angstrom signs, İ and ı: Go's case folding and mapping (Velociraptor's
#: ``strings.EqualFold``) put them on ASCII letters, Python's ``casefold`` not always.
_GO_FOLDS_TO_ASCII = frozenset("\u017f\u212a\u212b\u0130\u0131")
_CSV_CHARACTERS = frozenset(',"')
_GLOB_CHARACTERS = frozenset("*?[]{}")
_WILDCARDS = frozenset("*?")
_OS_CHARACTERS = {"windows": (frozenset("<>|"), _WINDOWS_CHARACTER), "linux": (frozenset("\\"), _LINUX_CHARACTER)}
_ASCII_LETTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
_SEPARATORS = {"windows": "\\", "linux": "/"}
#: What Go's ``unicode.IsSpace`` (the White_Space property) calls white space, which ``parse_csv``
#: drops at the start of a field. Past the category refusals only the Zs characters are left.
_GO_WHITE_SPACE = (
    "\t\n\v\f\r \x85\xa0"  # Latin-1
    "\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
)

# ── Windows segments ──────────────────────────────────────────────────────────
_SHORT_NAME_RE = re.compile(r"~[0-9]")
#: Reserved device names: a segment whose part before its first dot, trailing spaces stripped,
#: casefolds to one of these.
_DEVICE_NAMES = frozenset(
    ["con", "prn", "aux", "nul", "conin$", "conout$"]
    + [prefix + digit for prefix in ("com", "lpt") for digit in "0123456789\u00b9\u00b2\u00b3"],
)
#: The device namespace and shadow copies, anywhere in a casefolded segment (``device``: the first).
_NAMESPACE_WORDS = ("globalroot", "harddiskvolumeshadowcopy", "harddiskvolume")


def _character_refusal(os_name: str, text: str, wildcards: bool) -> Optional[str]:
    """The reason ``text`` (a path, or a glob with ``wildcards``) has a refused character, or None."""
    os_characters, os_reason = _OS_CHARACTERS[os_name]
    for character in text:
        if unicodedata.category(character) in _REFUSED_CATEGORIES:
            return _INVISIBLE
        if character in _GO_FOLDS_TO_ASCII:
            return _GO_FOLDING
        if character in _CSV_CHARACTERS:
            return _CSV_CHARACTER
        if character in _GLOB_CHARACTERS and not (wildcards and character in _WILDCARDS):
            return _GLOB_CHARACTER
        if character in os_characters:
            return os_reason
    # After the categories: no surrogate or unassigned character reaches the normalisation.
    if unicodedata.normalize("NFC", text) != text:
        return _NOT_NFC
    return None


def _split(os_name: str, text: str) -> Tuple[str, List[str]]:
    """The root (the upper-cased drive, ``C:``, or ``/``) and the segments of an absolute path or glob,
    separators collapsed; refused without its root, ending in a separator, or with a ``.``/``..``."""
    separator = _SEPARATORS[os_name]
    if os_name == "windows":
        text = text.replace("/", "\\")
        if len(text) < 3 or text[0] not in _ASCII_LETTERS or text[1] != ":" or text[2] != "\\":
            raise PathRefused(FILE_PATH_REFUSED, _NO_DRIVE)
        root, rest = text[0].upper() + ":", text[3:]
    else:
        if not text.startswith("/"):
            raise PathRefused(FILE_PATH_REFUSED, _NOT_ABSOLUTE)
        root, rest = "/", text[1:]
    if text.endswith(separator):
        raise PathRefused(FILE_PATH_REFUSED, _TRAILING_SEPARATOR)
    segments = [segment for segment in rest.split(separator) if segment]
    if any(segment in (".", "..") for segment in segments):
        raise PathRefused(FILE_PATH_REFUSED, _DOT_SEGMENT)
    return root, segments


def _join(os_name: str, root: str, segments: Sequence[str]) -> str:
    if os_name == "windows":
        return root + "\\" + "\\".join(segments)
    return "/" + "/".join(segments)


def _windows_segment_refusal(index: int, segment: str) -> Optional[str]:
    if segment.endswith((".", " ")):
        return _TRAILING_DOT_OR_SPACE
    if ":" in segment:
        return _STREAM
    if _SHORT_NAME_RE.search(segment):
        return _SHORT_NAME
    if segment.split(".", 1)[0].rstrip(" ").casefold() in _DEVICE_NAMES:
        return _DEVICE_NAME
    folded = segment.casefold()
    if any(word in folded for word in _NAMESPACE_WORDS) or (index == 0 and folded == "device"):
        return _DEVICE_NAMESPACE
    return None


def _parse_path(os_name: str, path: Any) -> Tuple[str, List[str]]:
    """The root and segments of an acceptable path; ``PathRefused`` (``FILE_PATH_REFUSED``) otherwise."""
    if os_name not in OS_NAMES:
        raise PathRefused(FILE_PATH_REFUSED, _UNKNOWN_OS)
    if not isinstance(path, str):
        raise PathRefused(FILE_PATH_REFUSED, _NOT_TEXT)
    if not path:
        raise PathRefused(FILE_PATH_REFUSED, _EMPTY)
    if len(path) > MAX_PATH:
        raise PathRefused(FILE_PATH_REFUSED, _TOO_LONG)
    reason = _character_refusal(os_name, path, wildcards=False)
    if reason is not None:
        raise PathRefused(FILE_PATH_REFUSED, reason)
    root, segments = _split(os_name, path)
    if segments[0][0] in _GO_WHITE_SPACE:
        raise PathRefused(FILE_PATH_REFUSED, _LEADING_WHITE_SPACE)
    if os_name == "windows":
        for index, segment in enumerate(segments):
            reason = _windows_segment_refusal(index, segment)
            if reason is not None:
                raise PathRefused(FILE_PATH_REFUSED, reason)
    return root, segments


def _canonical_parts(os_name: str, canonical: Any) -> Tuple[str, List[str]]:
    """The root and segments of a path already in canonical form; ``PathRefused`` otherwise."""
    root, segments = _parse_path(os_name, canonical)
    if _join(os_name, root, segments) != canonical:
        raise PathRefused(FILE_PATH_REFUSED, _NOT_CANONICAL)
    return root, segments


def canonical_path(os_name: str, path: str) -> str:
    """The canonical form of ``path`` on ``os_name``: separators collapsed (and ``/`` read as ``\\`` on
    Windows), the drive letter upper-cased, the case otherwise kept. ``PathRefused`` with
    ``FILE_PATH_REFUSED`` for anything the rules refuse; nothing is resolved or normalised."""
    root, segments = _parse_path(os_name, path)
    return _join(os_name, root, segments)


def comparison_key(os_name: str, canonical: str) -> str:
    """What two canonical paths are compared by: ``str.casefold()`` on Windows, the path itself on
    Linux. ``PathRefused`` for a path that isn't canonical (or an unknown OS)."""
    _canonical_parts(os_name, canonical)
    return canonical.casefold() if os_name == "windows" else canonical


# ── the deny list ─────────────────────────────────────────────────────────────
#: The kinds of entry, matched on the casefolded segments after the drive or ``/`` (the last one the
#: file name):
_DIR = "dir"  # its segments appear consecutively anywhere, the last segment included
_ROOTED_DIR = "rooted dir"  # the path starts with its segments
_ROOTED_NAME = "rooted name"  # the path is the drive and this one segment
_NAME = "name"  # the file name matches the pattern (``*``: any run of characters)
_DIR_NAME = "dir+name"  # the file name matches and its directory ends with the entry's segments


class _Entry(NamedTuple):
    kind: str
    label: str  # as written here
    dirs: Tuple[str, ...]  # casefolded
    name: Optional[re.Pattern[str]]  # casefolded


def _name_pattern(pattern: str) -> re.Pattern[str]:
    """``*`` is any run of characters, the empty one included; nothing else is special."""
    return re.compile(".*".join(re.escape(part) for part in pattern.casefold().split("*")), re.DOTALL)


def _entry(kind: str, separator: str, dirs: str = "", name: str = "") -> _Entry:
    label = separator.join(part for part in (dirs, name) if part)
    folded_dirs = tuple(dirs.casefold().split(separator)) if dirs else ()
    return _Entry(kind, label, folded_dirs, _name_pattern(name) if name else None)


def _entries(kind: str, separator: str, texts: Sequence[str]) -> Tuple[_Entry, ...]:
    if kind in (_NAME, _ROOTED_NAME):
        return tuple(_entry(kind, separator, name=text) for text in texts)
    return tuple(_entry(kind, separator, dirs=text) for text in texts)


_BROWSER_STORES = ("Login Data*", "Cookies*", "Web Data*", "Local State", "key3.db", "key4.db", "logins.json")
_KEYS = ("*.kdbx", "*.pfx", "*.p12", "*.pem", "*.key", "*.ppk", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.keytab")
_OTHER_CREDENTIALS = (
    "*.ovpn",
    ".netrc",
    "_netrc",
    ".pgpass",
    ".git-credentials",
    "client.keys",
    "*.writeback.yaml",
    "client.config.yaml",
)
_HOME_SECRETS = (".ssh", ".gnupg", ".aws", ".azure", "gcloud", ".kube", ".docker")
_DUMPS = ("*.dmp", "*.mdmp", "*.hdmp")

_DENY = {
    "windows": (
        _entries(
            _DIR,
            "\\",
            (
                r"Windows\System32\config",
                r"Windows\NTDS",
                r"Microsoft\Protect",
                r"Microsoft\Credentials",
                r"Microsoft\Vault",
                r"Microsoft\Crypto",
                r"Microsoft\Wlansvc\Profiles",
                r"ProgramData\ssh",
                *_HOME_SECRETS,
                r"Program Files\Velociraptor",
                r"Program Files\ossec-agent",
                r"Program Files (x86)\ossec-agent",
            ),
        )
        # Raw NTFS metadata, readable with the ntfs accessor.
        + _entries(_ROOTED_DIR, "\\", ("$Extend",))
        + _entries(
            _ROOTED_NAME,
            "\\",
            ("$MFT", "$MFTMirr", "$LogFile", "$Volume", "$AttrDef", "$Bitmap", "$Boot", "$BadClus", "$Secure", "$UpCase"),
        )
        + _entries(
            _NAME,
            "\\",
            (
                # hives
                "NTUSER.DAT*",
                "UsrClass.dat*",
                "SAM",
                "SECURITY",
                "SYSTEM",
                "NTDS.dit",
                # memory and dumps
                "pagefile.sys",
                "hiberfil.sys",
                "swapfile.sys",
                *_DUMPS,
                *_BROWSER_STORES,
                *_KEYS,
                *_OTHER_CREDENTIALS,
                # answer files
                "unattend.xml",
                "autounattend.xml",
                "sysprep.xml",
                "sysprep.inf",
            ),
        )
    ),
    "linux": (
        # /var/run and /var/lock are links to /run and /run/lock.
        _entries(_ROOTED_DIR, "/", ("proc", "sys", "dev", "run", "var/run", "var/lock"))
        + _entries(
            _DIR,
            "/",
            (
                "etc/sudoers.d",
                "etc/ssl/private",
                "etc/pki/tls/private",
                "var/lib/sss",
                "var/ossec/etc",
                "etc/velociraptor",
                # Wi-Fi and VPN secrets
                "etc/NetworkManager/system-connections",
                "etc/wpa_supplicant",
                # crash dumps
                "var/crash",
                "var/lib/systemd/coredump",
                "var/lib/apport/coredump",
                *_HOME_SECRETS,
            ),
        )
        + (
            _entry(_DIR_NAME, "/", "etc", "shadow*"),
            _entry(_DIR_NAME, "/", "etc", "gshadow*"),
            _entry(_DIR_NAME, "/", "etc/security", "opasswd"),
            _entry(_DIR_NAME, "/", "etc", "sudoers"),
            _entry(_DIR_NAME, "/", "etc/ssh", "ssh_host_*"),
        )
        + _entries(
            _NAME,
            "/",
            # swap files and memory dumps, then the shared names
            ("swapfile", "swap.img", "core", *_DUMPS, *_BROWSER_STORES, *_KEYS, *_OTHER_CREDENTIALS),
        )
    ),
}


def _entry_matches(entry: _Entry, segments: Sequence[str]) -> bool:
    """``segments``: casefolded, the file name last."""
    if entry.kind == _DIR:
        width = len(entry.dirs)
        return any(tuple(segments[start : start + width]) == entry.dirs for start in range(len(segments) - width + 1))
    if entry.kind == _ROOTED_DIR:
        return tuple(segments[: len(entry.dirs)]) == entry.dirs
    if entry.kind == _ROOTED_NAME:
        return len(segments) == 1 and entry.name.fullmatch(segments[0]) is not None
    if entry.kind == _NAME:
        return entry.name.fullmatch(segments[-1]) is not None
    parents = segments[:-1]
    return (
        entry.name.fullmatch(segments[-1]) is not None
        and len(parents) >= len(entry.dirs)
        and tuple(parents[len(parents) - len(entry.dirs) :]) == entry.dirs
    )


def _deny_matches(os_name: str, canonical: str) -> List[str]:
    """The deny entries (as written) that match a canonical path; ``PathRefused`` for any other."""
    _root, segments = _canonical_parts(os_name, canonical)
    folded = [segment.casefold() for segment in segments]
    return [entry.label for entry in _DENY[os_name] if _entry_matches(entry, folded)]


def is_denied(os_name: str, canonical: str) -> bool:
    """Whether the deny list refuses a canonical path (``FILE_DENIED``), compared casefolded on both
    systems. Fails closed: ``True`` for anything that isn't a canonical path of a known OS."""
    try:
        return bool(_deny_matches(os_name, canonical))
    except PathRefused:
        return True


# ── the admin's allow globs ───────────────────────────────────────────────────


def _glob_parts(os_name: str, glob: Any) -> Optional[Tuple[str, List[str]]]:
    """The root and segments of a valid glob, None for an invalid one."""
    if os_name not in OS_NAMES or not isinstance(glob, str) or not 1 <= len(glob) <= MAX_GLOB:
        return None
    if _character_refusal(os_name, glob, wildcards=True) is not None:
        return None
    try:
        root, segments = _split(os_name, glob)
    except PathRefused:
        return None
    for segment in segments:
        if "**" in segment and segment != "**":
            return None
        if os_name == "windows" and (":" in segment or _SHORT_NAME_RE.search(segment)):
            return None
    return root, segments


def valid_glob(os_name: str, glob: str) -> bool:
    """1 to 512 characters, NFC, the paths' character rules but for ``*`` and ``?``, absolute in the
    paths' canonical form (a drive and ``/`` read as ``\\`` on Windows, separators collapsed), no
    trailing separator, no ``.``/``..`` segment, on Windows no ``:`` past the drive or ``~`` and a
    digit, and ``**`` only as a whole segment."""
    return _glob_parts(os_name, glob) is not None


def _glob_list(globs: Any) -> Optional[List[Any]]:
    """The stored globs as a list: None (no globs) is empty; anything but a list or tuple (a lone
    string, a mapping) isn't a list of globs."""
    if globs is None:
        return []
    if isinstance(globs, (list, tuple)):
        return list(globs)
    return None


def invalid_globs(os_name: str, globs: Any) -> List[Any]:
    """The stored globs ``valid_glob`` refuses, in order (for a data check): ``allowed`` ignores them.
    A value that isn't a list of globs is returned whole, as the one invalid entry."""
    entries = _glob_list(globs)
    if entries is None:
        return [globs]
    return [glob for glob in entries if not valid_glob(os_name, glob)]


def _piece(piece: str) -> re.Pattern[str]:
    """A glob piece without ``*``: ``?`` is one character. Fixed length, no quantifier: no backtracking."""
    return re.compile("".join("." if character == "?" else re.escape(character) for character in piece), re.DOTALL)


def _wildcard_matches(pattern: str, text: str) -> bool:
    """One glob segment against one path segment: ``*`` is any run of characters (the empty one
    included), ``?`` exactly one, anything else itself.

    The pattern is cut at its stars: the first piece must start the text, the last must end it, and
    each piece between them is found leftmost after the previous one (always the best choice for
    fixed-length pieces), so it takes at most about ``len(pattern) * len(text)`` steps however many
    stars there are.
    """
    pieces = pattern.split("*")
    if len(pieces) == 1:
        return len(pattern) == len(text) and _piece(pattern).fullmatch(text) is not None
    head, tail = pieces[0], pieces[-1]
    start, end = len(head), len(text) - len(tail)
    if start > end or _piece(head).match(text) is None or _piece(tail).match(text, end) is None:
        return False
    for piece in pieces[1:-1]:
        if piece:
            found = _piece(piece).search(text, start, end)
            if found is None:
                return False
            start = found.end()
    return True


def _segments_match(pattern: Sequence[str], segments: Sequence[str]) -> bool:
    """A glob's segments against a path's: ``**`` is zero or more whole segments, any other glob
    segment exactly one (``_wildcard_matches``).

    The glob positions reachable after each path segment are kept as a set (at most one entry per glob
    segment), so each pair of segments is compared at most once: no backtracking, however many
    ``**`` there are.
    """

    def closure(positions: Set[int]) -> Set[int]:
        reached: Set[int] = set()
        todo = list(positions)
        while todo:
            index = todo.pop()
            if index not in reached:
                reached.add(index)
                if index < len(pattern) and pattern[index] == "**":
                    todo.append(index + 1)  # ** matching no segment
        return reached

    positions = closure({0})
    for segment in segments:
        following: Set[int] = set()
        for index in positions:
            if index == len(pattern):
                continue
            if pattern[index] == "**":
                following.add(index)  # ** matching this segment too
            elif _wildcard_matches(pattern[index], segment):
                following.add(index + 1)
        positions = closure(following)
        if not positions:
            return False
    return len(pattern) in positions


def glob_matches(os_name: str, glob: str, canonical: str) -> bool:
    """Whether a valid glob matches a canonical path, segment by segment: casefolded on Windows (both
    sides), case-sensitive on Linux. ``False`` for an invalid glob or a path that isn't canonical."""
    parts = _glob_parts(os_name, glob)
    if parts is None:
        return False
    try:
        path_root, path_segments = _canonical_parts(os_name, canonical)
    except PathRefused:
        return False
    glob_root, glob_segments = parts
    if os_name == "windows":
        glob_root, path_root = glob_root.casefold(), path_root.casefold()
        glob_segments = [segment.casefold() for segment in glob_segments]
        path_segments = [segment.casefold() for segment in path_segments]
    return glob_root == path_root and _segments_match(glob_segments, path_segments)


def allowed(os_name: str, globs: Any, canonical: str) -> bool:
    """Whether any valid glob of ``globs`` (the admin's list for the OS) matches a canonical path.
    Invalid globs are ignored, and None, an empty list or anything but a list allows nothing."""
    entries = _glob_list(globs)
    return bool(entries) and any(glob_matches(os_name, glob, canonical) for glob in entries)


def check(os_name: str, path: str, globs: Any) -> Tuple[Optional[str], Optional[str]]:
    """``(None, canonical)`` when the file may be collected, else the first refusal:
    ``(FILE_PATH_REFUSED, None)``, ``(FILE_DENIED, canonical)`` or ``(FILE_NOT_ALLOWED, canonical)``."""
    try:
        canonical = canonical_path(os_name, path)
    except PathRefused:
        return FILE_PATH_REFUSED, None
    if is_denied(os_name, canonical):
        return FILE_DENIED, canonical
    if not allowed(os_name, globs, canonical):
        return FILE_NOT_ALLOWED, canonical
    return None, canonical


# ── the collection spec ───────────────────────────────────────────────────────


def spec_rows(spec: str) -> List[str]:
    """The ``Glob`` values of a ``collectionSpec``, read the way Velociraptor's ``parse_csv`` reads
    them: a CSV whose first row is exactly ``Glob``, one field per row (blank rows skipped), and white
    space at the start of a value dropped (``TrimLeadingSpace``). ``PathRefused`` otherwise."""
    if not isinstance(spec, str):
        raise PathRefused(FILE_PATH_REFUSED, _BAD_SPEC)
    try:
        rows = list(csv.reader(io.StringIO(spec), strict=True))
    except csv.Error:
        raise PathRefused(FILE_PATH_REFUSED, _BAD_SPEC) from None
    if not rows or rows[0] != ["Glob"]:
        raise PathRefused(FILE_PATH_REFUSED, _BAD_SPEC)
    values = []
    for row in rows[1:]:
        if not row:
            continue
        if len(row) > 1:
            raise PathRefused(FILE_PATH_REFUSED, _BAD_SPEC)
        values.append(row[0].lstrip(_GO_WHITE_SPACE))
    return values


def collection_spec(os_name: str, canonical: str) -> Tuple[str, str]:
    """``(collectionSpec, Root)`` for ``Generic.Collectors.File``, which globs ``pathspec(Root) + Glob``.
    Built literally: ``C:\\Users\\bob\\x.exe`` is ``Root`` ``C:`` and the one ``Glob`` row
    ``Users\\bob\\x.exe`` (single backslashes, nothing escaped); ``/home/bob/x`` is ``/`` and
    ``home/bob/x``. Only a canonical path is accepted (``PathRefused`` otherwise), and the spec must read
    back as the path. The deny list and the globs are ``check``'s: call it first."""
    root, segments = _canonical_parts(os_name, canonical)
    glob = _SEPARATORS[os_name].join(segments)
    spec = "Glob\n" + glob + "\n"
    if spec_rows(spec) != [glob] or spec_path(os_name, root, glob) != canonical:
        raise PathRefused(FILE_PATH_REFUSED, _NOT_READ_BACK)
    return spec, root


def spec_path(os_name: str, root: str, glob_value: str) -> str:
    """The canonical path ``Root`` and a ``Glob`` value name (``canonical_path`` applied, so
    ``PathRefused`` if that is refused)."""
    if os_name not in OS_NAMES:
        raise PathRefused(FILE_PATH_REFUSED, _UNKNOWN_OS)
    if not isinstance(root, str) or not isinstance(glob_value, str):
        raise PathRefused(FILE_PATH_REFUSED, _NOT_TEXT)
    separator = _SEPARATORS[os_name]
    joined = root + glob_value if root.endswith(separator) else root + separator + glob_value
    return canonical_path(os_name, joined)


def source_matches(os_name: str, requested_canonical: str, source: str) -> bool:
    """Whether an upload's ``SourceFile`` is the requested file. Windows: a ``\\\\.\\`` or ``\\\\?\\`` prefix
    before a drive letter and ``:`` is dropped, then the source must pass ``canonical_path`` and have
    the request's ``comparison_key``. Linux: the source must pass ``canonical_path`` and be the
    request exactly. ``False`` for a request that isn't canonical."""
    try:
        _canonical_parts(os_name, requested_canonical)
        if not isinstance(source, str):
            return False
        if (
            os_name == "windows"
            and source[:4] in ("\\\\.\\", "\\\\?\\")
            and len(source) > 5
            and source[4] in _ASCII_LETTERS
            and source[5] == ":"
        ):
            source = source[4:]
        found = canonical_path(os_name, source)
        return comparison_key(os_name, found) == comparison_key(os_name, requested_canonical)
    except PathRefused:
        return False
