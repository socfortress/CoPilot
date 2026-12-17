"""
What analysisd says loading the ruleset, read for a deploy's two checks (#1447, PR D): a logtest session's messages
before the files are written (the baseline) and after (the gate), and analysisd's log after the restart.

Wazuh writes each as ``WARNING: (7612): Rule ID '100001' is duplicated. Only the first occurrence will be considered.``
(verified on 4.14.7; the log's description is the text after the tag). A deploy fails on a message that wasn't there
before it and that drops or ignores a rule: 7612 (a duplicated ID, the later definition dropped) and every code whose
message ends "Rule 'N' will be ignored" (7604, 7607-7611, 7615, 7616, 7618-7620). 7617 (one parent of several not
found), 7613 (an overwrite with nothing to replace, loaded as new) and the rest are recorded, not failed on.

Without a baseline (logtest couldn't run before the write), a message counts when it names a rule the deploy wrote or
one whose parents it touched.

A rollback also compares with the messages its deployment found before writing (``Deployment.messages_before``): the
files it puts back bring their own messages back (a renamed file's earlier name, say, duplicating a stock rule's ID).
"""

import re
from dataclasses import dataclass
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

CODE = re.compile(r"\((\d{4})\):")
RULE_REF = re.compile(r"\b[Rr]ule(?: ID)? '(\d+)'")
DUPLICATED = 7612
IGNORED_CODES = frozenset({7604, 7607, 7608, 7609, 7610, 7611, 7615, 7616, 7618, 7619, 7620})
LEVELS = ("WARNING", "ERROR", "CRITICAL")


@dataclass(frozen=True)
class LoadMessage:
    text: str
    code: Optional[int]
    rules: Tuple[int, ...]

    @property
    def fails(self) -> bool:
        return self.code == DUPLICATED or self.code in IGNORED_CODES


def parse(text: str) -> LoadMessage:
    code = CODE.search(text)
    return LoadMessage(text=text, code=int(code.group(1)) if code else None, rules=tuple(int(r) for r in RULE_REF.findall(text)))


def key(text: str) -> str:
    """A message without its level and spacing, so logtest's and the log's copies of one compare equal."""
    code = CODE.search(text)
    return " ".join((text[code.start() :] if code else text).split())


def warnings(messages: Iterable[str]) -> List[str]:
    """The warnings and errors among MESSAGES that carry a code; informational lines (logtest's session token) are left
    out."""
    return [text.strip() for text in messages if text.strip().upper().startswith(LEVELS) and CODE.search(text)]


def problems(messages: Iterable[str], baseline: Optional[Iterable[str]], watched: Set[int]) -> Tuple[List[str], List[str]]:
    """(new warnings and errors, those of them a deploy fails on). New: not in BASELINE, or, without one, naming a rule
    in WATCHED."""
    known = {key(m) for m in baseline} if baseline is not None else None
    recorded: List[str] = []
    failing: List[str] = []
    for text in warnings(messages):
        message = parse(text)
        if known is not None:
            if key(text) in known:
                continue
        elif not set(message.rules) & watched:
            continue
        recorded.append(text)
        if message.fails:
            failing.append(text)
    return recorded, failing
