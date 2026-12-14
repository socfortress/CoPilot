"""The signed manifest of a SOCFortress Wazuh rules release ("socfortress-wazuh-rules/1").

Wazuh-Rules' ``tools/release.py`` builds it (its README, "Releases", lists the fields). These models are read only after
the signature checked out (``domain/bundle.py``). Fields CoPilot doesn't know are ignored, so a release may add some.

The patterns and limits here must match ``tools/release.py``'s (``LIMITS`` and its patterns): its CI refuses a release
a CoPilot would refuse, so no pack.yml can publish a release every CoPilot rejects. Change both together.
"""

from typing import Annotated
from typing import List
from typing import Literal
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StrictInt
from pydantic import StringConstraints

MANIFEST_FORMAT = "socfortress-wazuh-rules/1"
CHANNEL = "stable"
RULES_DIR = "etc/rules"
DECODERS_DIR = "etc/decoders"

# tools/release.py's LIMITS
SHORT_TEXT = 255
LONG_TEXT = 4096
BLOCK_TEXT = 65536
MAX_ITEMS = 10000

FILE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*\.xml$"  # Wazuh-Rules' tests/check_packs.py FILE_NAME
PACK_ID = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
HEX40 = r"^[0-9a-f]{40}$"
HEX64 = r"^[0-9a-f]{64}$"
UTC_TIME = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
DAY = r"^\d{4}-\d{2}-\d{2}$"
ID_RANGE = r"^\d{1,9}(?:-\d{1,9})?$"
KIND = r"^[a-z][a-z_]{0,31}$"
LOG_FORMAT = r"^[a-z0-9_-]{1,32}$"
VERSION = r"^\d{1,4}(?:\.\d{1,4}){1,3}$"

FileName = Annotated[str, StringConstraints(pattern=FILE_NAME, max_length=SHORT_TEXT)]
PackId = Annotated[str, StringConstraints(pattern=PACK_ID, max_length=64)]
Hash = Annotated[str, StringConstraints(pattern=HEX64)]
IdRange = Annotated[str, StringConstraints(pattern=ID_RANGE)]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=SHORT_TEXT)]
LongText = Annotated[str, StringConstraints(min_length=1, max_length=LONG_TEXT)]
BlockText = Annotated[str, StringConstraints(min_length=1, max_length=BLOCK_TEXT)]
Version = Annotated[str, StringConstraints(pattern=VERSION)]


class _Signed(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)


class Parents(_Signed):
    """The rule IDs (if_sid, if_matched_sid) and groups (if_group) a file's rules hang off, that the file doesn't define."""

    rules: List[StrictInt] = Field(max_length=MAX_ITEMS)
    groups: List[ShortText] = Field(max_length=MAX_ITEMS)


class EarlierName(_Signed):
    """A name the file had before (``replaces``) or a file that left (``removed``), with every content it had."""

    name: ShortText
    sha256_lf: List[Hash] = Field(max_length=MAX_ITEMS)


class ReleaseFile(_Signed):
    name: FileName
    path: ShortText
    dir: Literal["etc/rules", "etc/decoders"]
    pack: PackId
    sha256: Hash
    sha256_lf: Hash
    size: StrictInt = Field(ge=0)
    rule_ids: List[StrictInt] = Field(max_length=MAX_ITEMS)
    overwrites: List[StrictInt] = Field(max_length=MAX_ITEMS)
    level0: List[StrictInt] = Field(max_length=MAX_ITEMS)
    parents: Parents
    lists: List[ShortText] = Field(max_length=MAX_ITEMS)
    previous: List[Hash] = Field(max_length=MAX_ITEMS)
    replaces: List[EarlierName] = Field(max_length=MAX_ITEMS)


class Prerequisite(_Signed):
    kind: Annotated[str, StringConstraints(pattern=KIND)]
    text: LongText
    rules: Optional[List[IdRange]] = Field(default=None, max_length=MAX_ITEMS)
    snippet: Optional[BlockText] = None


class ReviewBy(_Signed):
    group: ShortText
    date: Annotated[str, StringConstraints(pattern=DAY)]


class Pack(_Signed):
    id: PackId
    title: ShortText
    summary: LongText
    folder: ShortText
    ranges: List[IdRange] = Field(max_length=MAX_ITEMS)
    files: List[FileName] = Field(max_length=MAX_ITEMS)
    decoders: List[FileName] = Field(max_length=MAX_ITEMS)
    prerequisites: List[Prerequisite] = Field(max_length=MAX_ITEMS)
    review_by: List[ReviewBy] = Field(max_length=MAX_ITEMS)
    changed_in: StrictInt = Field(ge=1)
    readme: Optional[ShortText] = None


class Sample(_Signed):
    name: ShortText
    pack: PackId
    rule: StrictInt = Field(ge=0)
    level: StrictInt = Field(ge=0, le=16)
    location: ShortText
    log_format: Annotated[str, StringConstraints(pattern=LOG_FORMAT)]
    event: BlockText


class Manifest(_Signed):
    format: Literal["socfortress-wazuh-rules/1"]
    key_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,64}$")]
    channel: Literal["stable"]
    sequence: StrictInt = Field(ge=1)
    commit: Annotated[str, StringConstraints(pattern=HEX40)]
    created_at: Annotated[str, StringConstraints(pattern=UTC_TIME)]
    wazuh_tested: List[Version] = Field(max_length=MAX_ITEMS)
    files: List[ReleaseFile] = Field(min_length=1, max_length=MAX_ITEMS)
    packs: List[Pack] = Field(min_length=1, max_length=MAX_ITEMS)
    removed: List[EarlierName] = Field(max_length=MAX_ITEMS)
    samples: List[Sample] = Field(max_length=MAX_ITEMS)
