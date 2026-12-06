"""The path rules for Talon's single-file collections (talon-analyst plan AP-6f): which file an automated
investigation may collect through Velociraptor's ``Generic.Collectors.File``
(``app/connectors/talon/services/talon_file_paths.py``).

Pinned here:
- every shared vector (``fixtures/talon_file_path_vectors.json``): ``check``'s code and canonical path,
  ``valid_glob`` and ``source_matches``; talon-analyst runs the same file, pinned by the same SHA-256;
- every deny-list entry is the one entry that denies some vector, and the list the UI shows
  (``files.ts``' ``NEVER_COLLECTED``) is the deny list;
- the collection spec is literal (single backslashes), and reads back as the path the way Velociraptor's
  ``parse_csv`` reads it (white space at the start of a field dropped); only a canonical path gets one;
- why: the manual route's VQL unescaping turned ``\\x0a`` in a Linux path into a second glob row;
- everything fails closed: an unknown OS, a value that isn't text, a path that isn't canonical, an
  invalid glob; and a refusal's reason never repeats the path;
- a pathological glob is matched quickly (no backtracking).

Run with: cd backend && python -m pytest tests/test_talon_file_paths.py
"""
import ast
import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path

import pytest

from app.connectors.talon.services import talon_file_paths as rules
from app.connectors.talon.services.talon_file_paths import FILE_DENIED
from app.connectors.talon.services.talon_file_paths import FILE_NOT_ALLOWED
from app.connectors.talon.services.talon_file_paths import FILE_PATH_REFUSED
from app.connectors.talon.services.talon_file_paths import MAX_GLOB
from app.connectors.talon.services.talon_file_paths import MAX_PATH
from app.connectors.talon.services.talon_file_paths import OS_NAMES
from app.connectors.talon.services.talon_file_paths import PathRefused
from app.connectors.talon.services.talon_file_paths import allowed
from app.connectors.talon.services.talon_file_paths import canonical_path
from app.connectors.talon.services.talon_file_paths import check
from app.connectors.talon.services.talon_file_paths import collection_spec
from app.connectors.talon.services.talon_file_paths import comparison_key
from app.connectors.talon.services.talon_file_paths import glob_matches
from app.connectors.talon.services.talon_file_paths import invalid_globs
from app.connectors.talon.services.talon_file_paths import is_denied
from app.connectors.talon.services.talon_file_paths import source_matches
from app.connectors.talon.services.talon_file_paths import spec_path
from app.connectors.talon.services.talon_file_paths import spec_rows
from app.connectors.talon.services.talon_file_paths import valid_glob
from app.connectors.velociraptor.utils.validation import vql_string_literal_value

BACKEND = Path(__file__).resolve().parents[1]
VECTORS_PATH = BACKEND / "tests" / "fixtures" / "talon_file_path_vectors.json"
MODULE_PATH = BACKEND / "app" / "connectors" / "talon" / "services" / "talon_file_paths.py"
#: talon-analyst keeps a byte-for-byte copy of the vectors file and pins this same SHA-256: change both
#: copies, and both pins, together.
VECTORS_SHA256 = "70b3f7cee5383cca82905b9e29a48cf033b5928d3f9d09c3fdc2ddf5e79f4e43"
#: The customer's AI Automation section: its words for single files, the deny list among them.
FILES_TS = BACKEND.parent / "frontend" / "src" / "components" / "customers" / "talonAutomation" / "files.ts"

RAW = VECTORS_PATH.read_bytes()
VECTORS = json.loads(RAW)
PATHS = VECTORS["paths"]
GLOBS = VECTORS["globs"]
SOURCES = VECTORS["sources"]
CANONICAL = [case for case in PATHS if case["canonical"] is not None]
CODES = (None, FILE_PATH_REFUSED, FILE_DENIED, FILE_NOT_ALLOWED)


def _ids(cases):
    return [case["id"] for case in cases]


# ── the shared vectors ────────────────────────────────────────────────────────


def test_the_vectors_file_is_pinned():
    # talon-analyst pins the same file with the same hash, so the two copies can't drift apart.
    assert hashlib.sha256(RAW).hexdigest() == VECTORS_SHA256


def test_the_vectors_file_is_ascii_json_in_one_layout():
    text = RAW.decode("ascii")
    assert json.dumps(VECTORS, ensure_ascii=True, indent=1) + "\n" == text
    assert VECTORS["version"] == 1
    assert isinstance(VECTORS["description"], str) and "\n" not in VECTORS["description"]
    assert set(VECTORS) == {"version", "description", "paths", "globs", "sources"}
    ids = _ids(PATHS) + _ids(GLOBS) + _ids(SOURCES)
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", case_id) for case_id in ids)
    for case in PATHS:
        assert list(case) == ["id", "os", "path", "globs", "code", "canonical"]
        assert case["os"] in OS_NAMES and case["code"] in CODES and isinstance(case["path"], str)
        assert isinstance(case["globs"], list) and all(isinstance(glob, str) for glob in case["globs"])
        assert (case["canonical"] is None) == (case["code"] == FILE_PATH_REFUSED)
    for case in GLOBS:
        assert list(case) == ["id", "os", "glob", "valid"]
        assert case["os"] in OS_NAMES and isinstance(case["glob"], str) and isinstance(case["valid"], bool)
    for case in SOURCES:
        assert list(case) == ["id", "os", "request", "source", "same"]
        assert case["os"] in OS_NAMES and isinstance(case["source"], str) and isinstance(case["same"], bool)


@pytest.mark.parametrize("case", PATHS, ids=_ids(PATHS))
def test_path_vector(case):
    os_name, path, code, canonical = case["os"], case["path"], case["code"], case["canonical"]
    assert check(os_name, path, case["globs"]) == (code, canonical)
    if code == FILE_PATH_REFUSED:
        with pytest.raises(PathRefused) as refused:
            canonical_path(os_name, path)
        assert refused.value.code == FILE_PATH_REFUSED
        assert refused.value.reason in rules._REASONS
        return
    assert canonical_path(os_name, path) == canonical
    assert canonical_path(os_name, canonical) == canonical
    assert is_denied(os_name, canonical) is (code == FILE_DENIED)
    if code != FILE_DENIED:
        assert allowed(os_name, case["globs"], canonical) is (code is None)


@pytest.mark.parametrize("case", GLOBS, ids=_ids(GLOBS))
def test_glob_vector(case):
    assert valid_glob(case["os"], case["glob"]) is case["valid"]
    assert invalid_globs(case["os"], [case["glob"]]) == ([] if case["valid"] else [case["glob"]])


@pytest.mark.parametrize("case", SOURCES, ids=_ids(SOURCES))
def test_source_vector(case):
    assert canonical_path(case["os"], case["request"]) == case["request"]
    assert source_matches(case["os"], case["request"], case["source"]) is case["same"]


@pytest.mark.parametrize("os_name", OS_NAMES)
def test_every_deny_entry_is_the_only_one_denying_some_vector(os_name):
    labels = [entry.label for entry in rules._DENY[os_name]]
    assert len(labels) == len(set(labels))
    alone = set()
    for case in PATHS:
        if case["os"] == os_name and case["code"] == FILE_DENIED:
            matched = rules._deny_matches(os_name, case["canonical"])
            assert matched, case["id"]
            if len(matched) == 1:
                alone.update(matched)
    assert set(labels) - alone == set()


def test_the_ui_lists_the_deny_list():
    literal = r'"(?:[^"\\]|\\.)*"'
    source = FILES_TS.read_text(encoding="utf-8")
    block = source[source.index("export const NEVER_COLLECTED:") :]
    block = block[block.index("> = {\n") : block.index("\n}\n")]
    shown = {
        key: [
            json.loads(text) for patterns in re.findall(r"patterns: \[(.*?)\]", body, re.DOTALL) for text in re.findall(literal, patterns)
        ]
        for key, body in re.findall(r"^\t(\w+): \[\n(.*?)\n\t\]", block, re.DOTALL | re.MULTILINE)
    }
    # Read whole: every string in the block is a pattern or a group's name.
    assert len(re.findall(literal, block)) == sum(map(len, shown.values())) + block.count("what: ")
    assert set(shown) == {"both", *OS_NAMES}
    for os_name in OS_NAMES:
        assert sorted(shown["both"] + shown[os_name]) == sorted(entry.label for entry in rules._DENY[os_name])


# ── the collection spec ───────────────────────────────────────────────────────


@pytest.mark.parametrize("case", CANONICAL, ids=_ids(CANONICAL))
def test_the_collection_spec_reads_back_as_the_path(case):
    os_name, canonical = case["os"], case["canonical"]
    spec, root = collection_spec(os_name, canonical)
    if os_name == "windows":
        assert root == canonical[:2] and canonical[2] == "\\"
        glob = canonical[3:]
    else:
        assert root == "/"
        glob = canonical[1:]
    assert spec == "Glob\n" + glob + "\n"
    assert spec_rows(spec) == [glob]
    assert spec_path(os_name, root, glob) == canonical


def test_the_collection_spec_is_literal():
    spec, root = collection_spec("windows", "C:\\Users\\bob\\x.exe")
    assert (spec, root) == ("Glob\nUsers\\bob\\x.exe\n", "C:")
    assert spec.count("\\") == 2  # single backslashes: nothing doubled, nothing escaped
    assert collection_spec("linux", "/home/bob/x") == ("Glob\nhome/bob/x\n", "/")
    # The review's Windows string is three names, collected as written.
    spec, root = collection_spec("windows", "C:\\Users\\bob\\a\\x0aetc\\x2fshadow")
    assert (spec_rows(spec), root) == (["Users\\bob\\a\\x0aetc\\x2fshadow"], "C:")


@pytest.mark.parametrize(
    "os_name,value",
    [
        ("windows", "C:/Users/bob/x.exe"),
        ("windows", "c:\\Users\\bob\\x.exe"),
        ("windows", "C:\\Users\\\\bob\\x.exe"),
        ("windows", "C:\\Users\\bob\\x.exe:hidden"),
        ("windows", "\\\\.\\C:\\Users\\bob\\x.exe"),
        ("linux", "/home//bob/x"),
        ("linux", "home/bob/x"),
        ("linux", "/home/bob/x/"),
        ("linux", "/home/bob/a\\x0aetc\\x2fshadow"),
        ("linux", "/ etc/shadow"),
        ("linux", None),
        ("linux", b"/home/bob/x"),
        ("macos", "/home/bob/x"),
    ],
)
def test_the_collection_spec_needs_a_canonical_path(os_name, value):
    with pytest.raises(PathRefused) as refused:
        collection_spec(os_name, value)
    assert refused.value.code == FILE_PATH_REFUSED


def test_spec_rows_reads_like_parse_csv():
    assert spec_rows("Glob\nhome/bob/x\n") == ["home/bob/x"]
    assert spec_rows("Glob\r\nhome/bob/x\r\n\r\nhome/bob/y") == ["home/bob/x", "home/bob/y"]
    # parse_csv sets TrimLeadingSpace (Go's unicode.IsSpace): Velociraptor would collect /etc/shadow ...
    assert spec_rows("Glob\n etc/shadow\n") == ["etc/shadow"]
    assert spec_rows("Glob\n\u00a0\u3000etc/shadow\n") == ["etc/shadow"]
    # ... so a path whose first segment starts with white space is refused, never checked as another file.
    assert check("linux", "/ etc/shadow", ["/**"]) == (FILE_PATH_REFUSED, None)
    assert check("windows", "C:\\ ProgramData\\ssh\\ssh_host_rsa_key", ["C:\\**"]) == (FILE_PATH_REFUSED, None)
    assert check("windows", "C:\\ProgramData\\ssh\\ssh_host_rsa_key", ["C:\\**"])[0] == FILE_DENIED


def test_the_white_space_parse_csv_drops_is_refused():
    """Go's ``unicode.IsSpace``: each character is Cc, Zl or Zp (refused anywhere) or Zs (refused at the
    start of the first segment), and every Zs character is one of them."""
    assert {unicodedata.category(character) for character in rules._GO_WHITE_SPACE} == {"Cc", "Zs", "Zl", "Zp"}
    zs = {chr(code) for code in range(0x110000) if unicodedata.category(chr(code)) == "Zs"}
    assert zs <= set(rules._GO_WHITE_SPACE)
    for character in rules._GO_WHITE_SPACE:
        assert check("linux", f"/{character}tmp/x", ["/**"]) == (FILE_PATH_REFUSED, None)
        assert check("windows", f"C:\\{character}Temp\\x", ["C:\\**"]) == (FILE_PATH_REFUSED, None)


@pytest.mark.parametrize("spec", ["", "glob\nx\n", " Glob\nx\n", "Glob,Other\nx,y\n", "Glob\nx,y\n", 'Glob\n"x\n', None, b"Glob\nx\n"])
def test_spec_rows_refuses_anything_but_one_glob_column(spec):
    with pytest.raises(PathRefused) as refused:
        spec_rows(spec)
    assert refused.value.code == FILE_PATH_REFUSED
    assert refused.value.reason in rules._REASONS


def test_the_manual_routes_unescaping_made_two_globs_of_one_path():
    """What the manual route used to build for a Linux file: its VQL unescaping read ``\\x0a`` as a new
    line and ``\\x2f`` as ``/``, so one requested path became two glob rows, the second ``etc/shadow``
    under the root. Hence a literal spec, and no backslash in a Linux path."""
    old = vql_string_literal_value("Glob\n/home/bob/a\\x0aetc\\x2fshadow\n")
    assert old.splitlines()[1:] == ["/home/bob/a", "etc/shadow"]
    assert check("linux", "/home/bob/a\\x0aetc\\x2fshadow", ["/**"]) == (FILE_PATH_REFUSED, None)


# ── fail closed ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("os_name", ["macos", "Windows", "LINUX", "", None, 1])
def test_an_unknown_os_is_refused(os_name):
    for call in (
        lambda: canonical_path(os_name, "/tmp/x"),
        lambda: comparison_key(os_name, "/tmp/x"),
        lambda: collection_spec(os_name, "/tmp/x"),
        lambda: spec_path(os_name, "/", "tmp/x"),
    ):
        with pytest.raises(PathRefused) as refused:
            call()
        assert refused.value.code == FILE_PATH_REFUSED
    assert check(os_name, "/tmp/x", ["/**"]) == (FILE_PATH_REFUSED, None)
    assert is_denied(os_name, "/tmp/x") is True
    assert valid_glob(os_name, "/**") is False
    assert glob_matches(os_name, "/**", "/tmp/x") is False
    assert allowed(os_name, ["/**"], "/tmp/x") is False
    assert invalid_globs(os_name, ["/**", "C:\\**"]) == ["/**", "C:\\**"]
    assert source_matches(os_name, "/tmp/x", "/tmp/x") is False


@pytest.mark.parametrize("value", [None, b"/tmp/x", 7, ["/tmp/x"]])
def test_a_value_that_is_not_text_is_refused(value):
    with pytest.raises(PathRefused):
        canonical_path("linux", value)
    assert check("linux", value, ["/**"]) == (FILE_PATH_REFUSED, None)
    assert is_denied("linux", value) is True
    assert valid_glob("linux", value) is False
    assert glob_matches("linux", "/**", value) is False
    assert source_matches("linux", "/tmp/x", value) is False
    assert source_matches("linux", value, "/tmp/x") is False


def test_a_path_that_is_not_canonical_fails_closed():
    assert is_denied("windows", "C:\\Temp\\x.exe") is False
    assert is_denied("windows", "C:/Temp/x.exe") is True
    assert is_denied("windows", "c:\\Temp\\x.exe") is True
    assert glob_matches("linux", "/tmp/*", "/tmp/x") is True
    assert glob_matches("linux", "/tmp/*", "/tmp//x") is False
    assert allowed("linux", ["/tmp/*"], "/tmp//x") is False
    assert source_matches("linux", "/tmp//x", "/tmp/x") is False
    with pytest.raises(PathRefused):
        comparison_key("windows", "c:\\Temp\\x.exe")


def test_comparison_key():
    assert comparison_key("windows", "C:\\Temp\\STRASSE.exe") == "c:\\temp\\strasse.exe"
    assert comparison_key("windows", "C:\\temp\\stra\u00dfe.EXE") == "c:\\temp\\strasse.exe"
    assert comparison_key("linux", "/tmp/X") == "/tmp/X"


def test_allowed_ignores_invalid_globs():
    path = "/tmp/x.sh"
    assert allowed("linux", None, path) is False
    assert allowed("linux", [], path) is False
    assert allowed("linux", ["/tmp/**.sh"], path) is False
    assert allowed("linux", ["/tmp/**.sh", None, 7, "/tmp/*.sh"], path) is True
    assert allowed("linux", ("/tmp/*.sh",), path) is True
    # A lone string, or the whole per-OS mapping, isn't a list of globs.
    assert allowed("linux", "/tmp/*.sh", path) is False
    assert allowed("linux", {"linux": ["/tmp/*.sh"]}, path) is False
    assert check("linux", path, ["/tmp/**.sh"]) == (FILE_NOT_ALLOWED, path)
    assert glob_matches("linux", "/tmp/**.sh", path) is False
    globs = ["/tmp/*.sh", "/tmp/**.sh", None, "C:\\**", "/tmp/[x]", "/tmp/" + "a" * MAX_GLOB]
    assert invalid_globs("linux", globs) == globs[1:]
    assert invalid_globs("linux", None) == []
    assert invalid_globs("linux", "/tmp/*.sh") == ["/tmp/*.sh"]


def test_a_lone_surrogate_is_refused():
    # Not in the shared vectors: not every JSON parser takes a lone surrogate escape.
    assert check("linux", "/tmp/a\ud800b", ["/**"]) == (FILE_PATH_REFUSED, None)
    assert check("windows", "C:\\Temp\\a\udfffb", ["C:\\**"]) == (FILE_PATH_REFUSED, None)
    assert valid_glob("linux", "/tmp/\ud800*") is False


MARKER = "zq7markerzq7"


@pytest.mark.parametrize(
    "os_name,path",
    [
        ("linux", f"/home/{MARKER}/a\\b"),
        ("linux", f"/home/{MARKER}/a\nb"),
        ("linux", f"{MARKER}/x"),
        ("linux", f"/{MARKER}/"),
        ("linux", f"/{MARKER}/../x"),
        ("linux", f"/{MARKER}/cafe\u0301"),
        ("linux", f"/ {MARKER}"),
        ("linux", "/" + MARKER * (MAX_PATH // len(MARKER) + 1)),
        ("windows", f"C:\\{MARKER}\\x.txt:hidden"),
        ("windows", f"\\\\server\\{MARKER}\\x"),
        ("windows", f"C:\\{MARKER}\\CON"),
        ("windows", f"C:\\{MARKER}\\PROGRA~1"),
        ("windows", f"C:\\GLOBALROOT\\{MARKER}"),
        ("windows", f"C:\\{MARKER}\\x."),
        ("windows", f"C:\\{MARKER}\\a|b"),
        ("windows", f"C:\\{MARKER}\\*"),
        ("macos", f"/{MARKER}"),
    ],
)
def test_a_refusal_never_repeats_the_path(os_name, path):
    with pytest.raises(PathRefused) as refused:
        canonical_path(os_name, path)
    error = refused.value
    assert isinstance(error, ValueError)
    assert error.code == FILE_PATH_REFUSED
    assert error.reason in rules._REASONS
    for text in (error.reason, str(error), repr(error), *map(str, error.args)):
        assert MARKER not in text


# ── performance ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "glob,path,expected",
    [
        ("/a/**/**/**/**/**/**/x", "/a/" + "b/" * 509 + "y", False),
        ("/a/**/**/**/**/**/**/x", "/a/" + "b/" * 509 + "x", True),
        ("/" + "/".join(["**", "*"] * 85) + "/x", "/a/" + "b/" * 509 + "y", False),
        ("/" + "*a" * 200 + "*b", "/" + "a" * 1020, False),
        ("/" + "*a" * 200 + "*b*", "/" + "a" * 1020, False),
        ("/*" + "?" * 500 + "b", "/" + "a" * 1020, False),
    ],
)
def test_a_pathological_glob_is_quick(glob, path, expected):
    assert valid_glob("linux", glob) and canonical_path("linux", path) == path
    started = time.perf_counter()
    assert glob_matches("linux", glob, path) is expected
    # A backtracking matcher takes hours on these; this one takes milliseconds.
    assert time.perf_counter() - started < 2.0


# ── purity ────────────────────────────────────────────────────────────────────


def test_the_module_is_pure():
    """The standard library only (and nothing that logs, prints or opens a file)."""
    tree = ast.parse(MODULE_PATH.read_text())
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported == {"csv", "io", "re", "typing", "unicodedata"}
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not names & {"print", "open", "logger", "logging", "eval", "exec"}
