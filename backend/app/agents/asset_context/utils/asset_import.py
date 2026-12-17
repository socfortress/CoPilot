"""Reading an asset list (#1430): one customer's agents described in a CSV, and the template that starts
one. Pure: no FastAPI, no database.

A row names an agent by its host name, and by its agent ID where two of the customer's agents share the
name. Its other cells are what to set on that agent. An empty cell changes nothing, and services and tags
are only added, so an import never clears anything. Several services, or tags, share a cell: one per
line, or else separated by semicolons (a cell with line breaks is split only at them, so a name can hold a
semicolon). A tag is a label or ``key=value``.

What spreadsheets write, and so what is read:

- UTF-8, with or without its byte order mark (Excel's "CSV UTF-8"), and UTF-16 with one (Excel's "Unicode
  Text"). Anything else is read as Windows-1252, what Excel's plain "CSV" writes on Western Windows.
- A comma, a semicolon (Excel's separator where the comma is the decimal one), a tab or a vertical bar
  between cells: whichever names the most columns in the first line, or the one a ``sep=`` line before it
  names.
- Windows, Unix and old Mac line breaks, and line breaks inside quoted cells. Lines are numbered as the
  file counts them, the header being line 1 (2 after a ``sep=`` line). A quote left open is refused
  rather than read to the end of the file, which would make the rows after it one cell.
- A cell CoPilot guarded against running as a formula (``app/csv_utils.py``: a leading apostrophe) reads
  without the apostrophe, so a template sent back unchanged changes nothing.
- Excel reads an agent ID such as ``014`` as a number and writes it back as ``14``: IDs made of digits
  compare as numbers.

Every refusal is a fixed text; a row's names the column, never repeats the value.
"""

import codecs
import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.agents.asset_context.utils import text
from app.agents.asset_context.utils.bulk import CRITICALITY
from app.agents.asset_context.utils.bulk import Changes
from app.agents.asset_context.utils.bulk import Held
from app.agents.asset_context.utils.bulk import TagPair
from app.agents.asset_context.utils.bulk import fold_tag
from app.agents.asset_context.utils.criticality import CRITICALITY_LEVELS
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.csv_utils import csv_cell

#: The largest file read, and the most rows in it.
MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
#: As long as an edit may name them (``schema/bulk.py:AgentToEdit``).
HOSTNAME_MAX = 256
AGENT_ID_MAX = 256

#: Between two services, or two tags, in one cell, unless they are one per line.
ITEM_SEPARATOR = ";"

HOSTNAME = "hostname"
AGENT_ID = "agent_id"
SERVICES = "services"
TAGS = "tags"
COLUMNS: Tuple[str, ...] = (HOSTNAME, AGENT_ID, CRITICALITY, "role", SERVICES, "owner", "business_unit", TAGS)
#: The template's: every column but the tags, which the customer's portal users never see, so that a
#: template can be sent to the customer to fill in.
TEMPLATE_COLUMNS: Tuple[str, ...] = tuple(column for column in COLUMNS if column != TAGS)
#: The fields set as one line of text, and their longest value.
TEXT_FIELDS: Dict[str, int] = {"role": text.ROLE_MAX, "owner": text.NAME_MAX, "business_unit": text.NAME_MAX}
#: The longest column name the review repeats from a file's first line.
IGNORED_MAX = 64

# The file as a whole: a 400.
TOO_BIG = f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB: split it"
NOT_TEXT = "The file isn't text CoPilot can read: save it as CSV UTF-8"
NO_HEADER = "The first line must name the columns, hostname among them"
TOO_MANY_ROWS = f"The file has more than {MAX_ROWS:,} rows: split it"
TWICE = "The first line names the {column} column twice"
NOT_CSV = "Line {line} can't be read as CSV: check its quotes"

# A row, left out with its line.
NO_HOSTNAME = "no_hostname"
BAD_VALUE = "bad_value"
EXTRA_CELLS = "extra_cells"
NO_HOSTNAME_TEXT = "No host name"
EXTRA_CELLS_TEXT = "More cells than the first line has columns: a value holds the separator but isn't in quotes"
BAD_LEVEL_TEXT = "must be " + ", ".join(CRITICALITY_LEVELS[:-1]) + f" or {CRITICALITY_LEVELS[-1]}"
CLEARS_TEXT = "an import never clears a level: leave the cell empty to keep the agent's"
TOO_MANY_TAGS_TEXT = f"at most {text.TAGS_MAX} tags"

# A row that doesn't name one agent of the customer, left out with its line.
NOT_FOUND = "not_found"
AMBIGUOUS = "ambiguous"
DUPLICATE = "duplicate"
NOT_FOUND_TEXT = "No agent of this customer has this host name"
NOT_FOUND_ID_TEXT = "No agent of this customer has this host name and agent ID"
AMBIGUOUS_TEXT = "Several of this customer's agents have this host name: add an agent_id column to say which"
AMBIGUOUS_ID_TEXT = "Several of this customer's agents have this host name and agent ID"
DUPLICATE_TEXT = "Lines {lines} name the same agent: keep one row for it"
#: The most lines a duplicate's message names.
DUPLICATE_LINES_SHOWN = 5

_SEPARATORS = (",", ";", "\t", "|")
#: What ``csv_cell`` puts an apostrophe before.
_GUARDED = ("=", "+", "-", "@", "\t", "\r")
#: What a person may write for a level they mean to clear (an import never does).
_NOT_SET = frozenset({"notset", "none", "unset"})
_FIRST_LINE = re.compile(r"([^\r\n]*)(?:\r\n|\r|\n|$)")
_SEP_LINE = re.compile(r"sep=(.)", re.IGNORECASE)
_LINES = re.compile(r"\r\n|\r|\n")


class ListProblem(ValueError):
    """The file as a whole can't be read. Its text is one of the fixed texts above."""


class _CellProblem(ValueError):
    """A value that can't be saved, as ``column: why``."""


@dataclass(frozen=True)
class Problem:
    """A row left out, and why."""

    line: int
    #: As the row writes it, unsafe characters dropped.
    hostname: Optional[str]
    reason: str
    message: str


@dataclass(frozen=True)
class Row:
    line: int
    hostname: Optional[str] = None
    agent_id: Optional[str] = None
    changes: Changes = field(default_factory=Changes)
    problem: Optional[Problem] = None

    @property
    def asks(self) -> bool:
        """Whether one of its cells sets something."""
        return bool(self.changes.fields or self.changes.add_services or self.changes.add_tags)


@dataclass(frozen=True)
class AssetList:
    #: The columns read, as the template names them, in the file's order.
    columns: Tuple[str, ...]
    #: What the first line names that isn't a column: left alone.
    ignored: Tuple[str, ...]
    #: Every row that isn't blank.
    rows: Tuple[Row, ...]


def column_key(name: str) -> str:
    """How a column is recognised: its letters and digits, case aside (``Business Unit`` is
    ``business_unit``)."""
    return "".join(ch for ch in name.casefold() if ch.isalnum())


_KNOWN: Dict[str, str] = {
    **{column_key(column): column for column in COLUMNS},
    "host": HOSTNAME,
    "hostedservices": SERVICES,
    "service": SERVICES,
    "tag": TAGS,
}


def host_key(hostname: Optional[str]) -> str:
    """Host names match ignoring case and spacing."""
    return " ".join((hostname or "").split()).casefold()


def same_agent_id(written: str, stored: str) -> bool:
    """Whether a row's agent ID is the agent's. Excel turns ``014`` into ``14``, so IDs made of digits
    compare as numbers."""
    if written == stored:
        return True
    digits = all(value.isascii() and value.isdigit() for value in (written, stored))
    return digits and int(written) == int(stored)


# ── reading ──────────────────────────────────────────────────────────────────────────────────────


def read_asset_list(data: bytes, *, only_missing: bool = False) -> AssetList:
    """The file's rows, each with what it asks of its agent or why it is left out. Raises ``ListProblem``
    when the file as a whole can't be read."""
    if len(data) > MAX_BYTES:
        raise ListProblem(TOO_BIG)
    content = _decoded(data)
    first = _FIRST_LINE.match(content)
    named = _SEP_LINE.fullmatch(first.group(1).strip(" "))
    if named:
        if named.group(1) not in _SEPARATORS:
            raise ListProblem(NO_HEADER)
        separator, skipped, content = named.group(1), 1, content[first.end() :]
    else:
        separator, skipped = _separator(first.group(1)), 0
    reader = csv.reader(io.StringIO(content, newline=""), delimiter=separator, strict=True)
    consumed = 0
    try:
        header = next(reader, None) or []
        columns, ignored = _columns(header)
        rows: List[Row] = []
        consumed = reader.line_num
        for cells in reader:
            line = skipped + consumed + 1
            consumed = reader.line_num
            if not any(cell.strip() for cell in cells):
                continue
            if len(rows) == MAX_ROWS:
                raise ListProblem(TOO_MANY_ROWS)
            rows.append(_row(line, cells, columns, len(header), only_missing))
    except csv.Error:
        raise ListProblem(NOT_CSV.format(line=skipped + consumed + 1)) from None
    return AssetList(columns=tuple(column for _index, column in columns), ignored=tuple(ignored), rows=tuple(rows))


def _decoded(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF8):
        tries = [("utf-8", data[len(codecs.BOM_UTF8) :])]
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        tries = [("utf-16", data)]
    else:
        tries = [("utf-8", data), ("cp1252", data)]
    for encoding, raw in tries:
        try:
            decoded = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        # UTF-16 without its mark, or not text at all.
        if "\x00" in decoded:
            raise ListProblem(NOT_TEXT)
        return decoded
    raise ListProblem(NOT_TEXT)


def _separator(header: str) -> str:
    """The separator by which the first line names the most columns, hostname among them."""
    best, most = None, 0
    for separator in _SEPARATORS:
        known = {_KNOWN.get(column_key(name)) for name in next(csv.reader([header], delimiter=separator), [])} - {None}
        if HOSTNAME in known and len(known) > most:
            best, most = separator, len(known)
    if best is None:
        raise ListProblem(NO_HEADER)
    return best


def _columns(header: Sequence[str]) -> Tuple[List[Tuple[int, str]], List[str]]:
    """The columns read, by their place in a row, and the names left alone."""
    columns: List[Tuple[int, str]] = []
    ignored: List[str] = []
    for index, name in enumerate(header):
        column = _KNOWN.get(column_key(name))
        if column is None:
            shown = text.reported(name, IGNORED_MAX)
            if shown:
                ignored.append(shown)
        elif column in (known for _index, known in columns):
            raise ListProblem(TWICE.format(column=column))
        else:
            columns.append((index, column))
    if HOSTNAME not in (column for _index, column in columns):
        raise ListProblem(NO_HEADER)
    return columns, ignored


def _unguarded(cell: str) -> str:
    """A cell as it was before ``csv_cell`` guarded it."""
    return cell[1:] if cell[:1] == "'" and cell[1:2] in _GUARDED else cell


def _row(line: int, cells: Sequence[str], columns: List[Tuple[int, str]], width: int, only_missing: bool) -> Row:
    cell = {column: _unguarded(cells[index]) if index < len(cells) else "" for index, column in columns}
    shown = text.reported(cell[HOSTNAME], HOSTNAME_MAX) or None
    try:
        hostname = _text(HOSTNAME, cell[HOSTNAME], HOSTNAME_MAX)
        if any(extra.strip() for extra in cells[width:]):
            return Row(line, hostname, problem=Problem(line, hostname, EXTRA_CELLS, EXTRA_CELLS_TEXT))
        agent_id = _text(AGENT_ID, cell.get(AGENT_ID, ""), AGENT_ID_MAX)
        changes = _changes(cell, only_missing)
    except _CellProblem as e:
        return Row(line, shown, problem=Problem(line, shown, BAD_VALUE, str(e)))
    row = Row(line, hostname, agent_id, changes)
    if row.asks and hostname is None:
        return Row(line, problem=Problem(line, None, NO_HOSTNAME, NO_HOSTNAME_TEXT))
    return row


def _changes(cell: Dict[str, str], only_missing: bool) -> Changes:
    """What a row asks of its agent: only what its cells hold."""
    fields: Dict[str, Optional[str]] = {}
    level = cell.get(CRITICALITY, "").strip()
    if level:
        fields[CRITICALITY] = _level(level)
    for name, limit in TEXT_FIELDS.items():
        value = _text(name, cell.get(name, ""), limit)
        if value is not None:
            fields[name] = value
    return Changes(
        fields=fields,
        add_services=_services(cell.get(SERVICES, "")),
        add_tags=_tags(cell.get(TAGS, "")),
        only_missing=only_missing,
        # A level a rule gave, written back as it was, stays the rule's (#1434).
        keep_rule_level=True,
    )


def _level(value: str) -> str:
    level = normalize_criticality(value)
    if level is None:
        raise _CellProblem(f"{CRITICALITY}: {CLEARS_TEXT if column_key(value) in _NOT_SET else BAD_LEVEL_TEXT}")
    return level


def _text(column: str, value: str, limit: int) -> Optional[str]:
    try:
        return text.one_line(value, limit)
    except text.TextProblem as e:
        raise _CellProblem(f"{column}: {e}") from None


def _items(value: str) -> List[str]:
    """A cell's services or tags: one per line, or else separated by semicolons."""
    parts = _LINES.split(value) if _LINES.search(value) else value.split(ITEM_SEPARATOR)
    return [item for item in parts if item.strip()]


def _services(value: str) -> Tuple[str, ...]:
    try:
        return tuple(text.service_list(_items(value)))
    except text.TextProblem as e:
        raise _CellProblem(f"{SERVICES}: {e}") from None


def _tags(value: str) -> Tuple[TagPair, ...]:
    """Each tag once, ignoring case; a value is what follows the first ``=``."""
    kept: Dict[TagPair, TagPair] = {}
    try:
        for item in _items(value):
            key, _, tag_value = item.partition("=")
            pair = (text.tag_key(key), text.tag_value(tag_value))
            kept.setdefault(fold_tag(*pair), pair)
    except text.TextProblem as e:
        raise _CellProblem(f"{TAGS}: {e}") from None
    if len(kept) > text.TAGS_MAX:
        raise _CellProblem(f"{TAGS}: {TOO_MANY_TAGS_TEXT}")
    return tuple(kept.values())


# ── matching ─────────────────────────────────────────────────────────────────────────────────────


def match_rows(rows: Iterable[Row], agents: Iterable[Any]) -> Tuple[List[Tuple[Row, Any]], List[Problem]]:
    """Each row that sets something, with the one agent it names, in the agents' order; and the rows left
    out, by line. ``agents`` are the customer's (anything with ``id``, ``agent_id`` and ``hostname``).

    A row names the agents with its host name, ignoring case and spacing, narrowed by its agent ID when
    it has one. None, or several, and it is left out; so is every row naming an agent another row names,
    since which one is meant can't be told."""
    by_host: Dict[str, List[Any]] = defaultdict(list)
    for agent in agents:
        by_host[host_key(agent.hostname)].append(agent)
    named: Dict[int, List[Tuple[Row, Any]]] = defaultdict(list)
    problems: List[Problem] = []
    for row in rows:
        if row.problem is not None:
            problems.append(row.problem)
            continue
        if not row.asks:
            continue
        candidates = by_host.get(host_key(row.hostname), [])
        if row.agent_id is not None:
            candidates = [agent for agent in candidates if same_agent_id(row.agent_id, agent.agent_id)]
        if len(candidates) == 1:
            named[candidates[0].id].append((row, candidates[0]))
        elif candidates:
            problems.append(Problem(row.line, row.hostname, AMBIGUOUS, AMBIGUOUS_ID_TEXT if row.agent_id else AMBIGUOUS_TEXT))
        else:
            problems.append(Problem(row.line, row.hostname, NOT_FOUND, NOT_FOUND_ID_TEXT if row.agent_id else NOT_FOUND_TEXT))
    matched: List[Tuple[Row, Any]] = []
    for agent_id in sorted(named):
        pairs = named[agent_id]
        if len(pairs) == 1:
            matched.append(pairs[0])
            continue
        lines = [str(row.line) for row, _agent in pairs]
        shown = ", ".join(lines[:DUPLICATE_LINES_SHOWN]) + (
            f" and {len(lines) - DUPLICATE_LINES_SHOWN} more" if len(lines) > DUPLICATE_LINES_SHOWN else ""
        )
        problems.extend(Problem(row.line, row.hostname, DUPLICATE, DUPLICATE_TEXT.format(lines=shown)) for row, _agent in pairs)
    return matched, sorted(problems, key=lambda problem: problem.line)


# ── the template ─────────────────────────────────────────────────────────────────────────────────


def template(agents: Iterable[Held]) -> bytes:
    """The customer's agents as an asset list to fill in, with what each holds now, tags aside. Every cell
    is guarded against a spreadsheet running it as a formula (a host name is what its endpoint reported),
    and the file starts with UTF-8's byte order mark, by which Excel knows its encoding."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(TEMPLATE_COLUMNS)
    for agent in sorted(agents, key=lambda held: (host_key(held.hostname), held.agent_id, held.row_id)):
        joined = "\n" if any(ITEM_SEPARATOR in name for name in agent.services) else f"{ITEM_SEPARATOR} "
        services = joined.join(agent.services)
        values = (agent.hostname, agent.agent_id, agent.criticality, agent.role, services, agent.owner, agent.business_unit)
        writer.writerow([csv_cell(value) for value in values])
    return codecs.BOM_UTF8 + out.getvalue().encode("utf-8")
