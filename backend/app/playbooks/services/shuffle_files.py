"""The customer org's Shuffle files, read only (SB-26): the "Read a Shuffle file" block and the files listing the builder
browses to pick one. A report or an export a customer's Shuffle workflow saved can be read by a playbook; nothing is
ever uploaded, edited, deleted or shared (an upload would be a change with egress: a follow-up of its own, SB-26-UP).

What Shuffle's public source says (shuffle-shared ``files.go``; routes in ``main.go``, ``File`` in ``structs.go``):

- ``GET /api/v1/files`` (``HandleGetFiles``) answers ``{success, files, namespaces}`` for the caller's active org
  (``GetAllFiles(ctx, user.ActiveOrg.Id, "")``): every file at once (on OpenSearch at most 1000), sorted by
  ``updated_at``, deleted ones included; only an org admin may list (else 401 ``Need to be admin to list files``).
- ``GET /api/v1/files/{id}`` (``HandleGetFileMeta``) answers the bare ``File``: 401 for a badly formed id (not 36
  characters and not ``file_``-prefixed) or an org the caller isn't in, 400 when no such file. It doesn't look at the
  status and records no access time.
- ``GET /api/v1/files/{id}/content`` (``HandleGetFileContent``) answers the raw bytes (``Content-Disposition``,
  ``Content-Type``, usually ``Content-Length``), 401 unless the file is ``active``, 400 when no such file. When the
  stored object is missing Shuffle itself marks the file ``deleted`` (and answers 404 or 400): a read can change
  Shuffle's own record that way, CoPilot never writes anything.
- ``GetFile`` looks a file up by id alone, and both handlers accept it when ``file.OrgId`` is the caller's active org
  **or any org the caller's user belongs to** (``user.Orgs``). CoPilot's key belongs to every org, so **file ids are not
  scoped to an org on Shuffle's side**. Hence the two guards here: fetched data never chooses an id, but for an id read
  straight from a Shuffle block of the same run (SB-26B, owner option B: ``domain.taint.FILE_ID_INPUTS`` and
  ``file_id_source``, refused at /validate, at launch and in the engine), and the record is read first
  and the content asked for only when its own ``org_id`` is this org's, its id the one asked for and its status
  ``active`` (``run_read``); another org's file reads exactly as "no such file", and no content request is made.

Decisions:

- **Not an app run** (GETs only): no SB-3 record, no app-run cap; its own cap (``MAX_FILE_BLOCKS_PER_RUN``).
- **Never in a for-each** (``FILE_NOT_IN_FOREACH``): ids can't come from fetched data, and list items nearly always are.
- **Text only up to ``FILE_TEXT_MAX_BYTES``**, decoded with replacement and scrubbed (``domain.shuffle.file_text``, in a
  thread: the redaction regexes over 260 KB are CPU work) before the cut. The last ``FILE_SCRUB_MARGIN`` bytes read are
  context only, never returned, so a secret the stream stopped inside leaves no fragment however much scrubbing shrank
  the text before it. Text is UTF-8, UTF-16 with its byte-order mark, or UTF-8 with a few invalid bytes or a text
  content type (a Latin-1 CSV: ``content_lossy``, the bytes shown as replacement characters)
  (``domain.shuffle.text_encoding`` over the first ``FILE_SNIFF_BYTES``). Anything else (a NUL, mostly invalid UTF-8) is
  never returned: only its size and the SHA-256 computed while streaming (up to ``FILE_HASH_MAX_BYTES``), compared with
  Shuffle's own ``sha256_sum``.
- **One read per org at a time, ``FILE_READS_IN_PROCESS`` in the process** (SB-23's read slots, a kind of their own),
  waiting at most ``FILE_SLOT_WAIT_SECONDS`` (else ``FILE_READS_BUSY``, nothing asked).
- **No DB connection held while Shuffle is asked**: ``_tenant`` (SB-12) closes the block's session first; the routes
  close theirs in ``_shuffle_target``.
- **Shuffle's File record names no run**, only a ``workflow_id``: the block gives the workflow (its name from CoPilot's
  cached list) and ``execution_id: null``.
- The listing is one read (no read slot, like SB-17's and SB-28's browses), within ``FILES_LIST_DEADLINE_SECONDS``.

The routes have already checked the customer, resolved its org (SB-1's shared org refused before any call), closed the
DB session and asked Shuffle whether the org has sub-organizations (SB-14, ``read``). Both paths refuse a shared org
again for ``data`` (``require_unshared``), so ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` never reads another customer's files.
No id, name, value or content is logged.
"""
from __future__ import annotations

import asyncio
from typing import Any
from typing import Dict
from typing import Optional
from typing import Tuple

from loguru import logger

from app.playbooks.domain import shuffle as S
from app.playbooks.domain.nodes import NodeContext
from app.playbooks.domain.nodes import NodeResult
from app.playbooks.services.shuffle_blocks import _error
from app.playbooks.services.shuffle_blocks import _tenant
from app.playbooks.services.shuffle_client import ReadSlotBusy
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import holding_read_slot
from app.playbooks.services.shuffle_client import require_unshared
from app.playbooks.services.shuffle_datastore_browse import BrowseRefusal
from app.playbooks.services.shuffle_notifications import _workflow_names
from app.time_utils import now_utc

#: SB-23: the file reads' kind of read slot (``shuffle_client.read_slot``).
_FILES_KIND = "files"


# --- the listing (the browse route) -------------------------------------------------------------------------------------


async def read_files(target: ShuffleTarget, namespace: Optional[str], limit: int) -> Dict[str, Any]:
    """The org's files (1 to ``MAX_FILES_LIMIT``), newest first, projected and scrubbed
    (``domain.shuffle.project_files``), with ``namespace``, ``limit``, ``note`` and ``checked_at``. Raises
    ``BrowseRefusal`` (429: 503; over the cap, no files API, the listing refused: 502) or ``ShuffleError``."""
    limit = max(1, min(int(limit), S.MAX_FILES_LIMIT))
    require_unshared(target, "data")
    try:
        async with asyncio.timeout(S.FILES_LIST_DEADLINE_SECONDS):
            async with ShuffleClient(target) as client:
                raw = await client.list_files()
    except TimeoutError:
        logger.warning("Response Builder Shuffle files listing timed out")
        raise ShuffleError("timeout") from None
    except ShuffleError as exc:
        if exc.kind == "files_rate_limited":
            raise BrowseRefusal(
                503,
                S.FILES_RATE_LIMITED,
                S.DATASTORE_BROWSE_RATE_LIMITED_CODE,
                retry_after=S.BROWSE_RETRY_AFTER_SECONDS,
            ) from None
        if exc.over_cap:
            raise BrowseRefusal(502, S.FILES_TOO_LARGE, S.FILES_TOO_LARGE_CODE) from None
        if exc.kind == "files_unsupported":
            raise BrowseRefusal(502, S.FILES_UNSUPPORTED, S.FILES_UNSUPPORTED_CODE) from None
        if exc.kind == "files_refused":
            raise BrowseRefusal(502, S.FILES_LIST_REFUSED, S.FILES_REFUSED_CODE) from None
        raise
    listing = S.project_files(
        raw,
        target.org_id,
        S.target_secrets(target),
        limit,
        namespace=namespace,
        workflow_names=_workflow_names(target),
    )
    return {
        **listing,
        "namespace": namespace,
        "limit": limit,
        "note": S.FILES_ORDER_NOTE,
        "checked_at": now_utc().isoformat(),
    }


# --- the block ----------------------------------------------------------------------------------------------------------


def _failure_text(exc: ShuffleError) -> str:
    """A Shuffle failure as the block's fixed text."""
    if exc.kind == "files_rate_limited" or exc.status == 429:
        return S.FILE_RATE_LIMITED
    if exc.kind == "file_not_readable":
        return S.FILE_NOT_READABLE
    if exc.kind == "file_content_missing":
        return S.FILE_CHANGED
    return str(exc)


def _base(fid: str) -> Dict[str, Any]:
    """Every field the block's output declares, empty: what a file that couldn't be read leaves."""
    return {
        "found": False,
        "file_id": fid,
        "filename": None,
        "namespace": None,
        "status": None,
        "size": None,
        "content_type": None,
        "created_at": None,
        "updated_at": None,
        "workflow_id": None,
        "workflow_name": None,
        "execution_id": None,
        "description": None,
        "tags": [],
        "shuffle_md5": None,
        "shuffle_sha256": None,
        "is_text": None,
        "content": None,
        "content_truncated": False,
        "bytes_read": 0,
        "sha256": None,
        "hash_complete": False,
        "sha256_matches": None,
    }


def _shown(row: Dict[str, Any], fid: str) -> Dict[str, Any]:
    data = _base(fid)
    data.update(
        {
            "found": True,
            "filename": row["filename"],
            "namespace": row["namespace"],
            "status": row["status"],
            "size": row["size"],
            "content_type": row["content_type"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "workflow_id": row["workflow_id"],
            "workflow_name": row["workflow_name"],
            "description": row["description"],
            "tags": list(row["tags"]),
            "shuffle_md5": row["shuffle_md5"],
            "shuffle_sha256": row["shuffle_sha256"],
            "run_note": S.FILE_NO_RUN_NOTE,
        },
    )
    if row["truncated"]:
        data["details_truncated"] = True
    return data


def _not_found(fid: str) -> NodeResult:
    return NodeResult("", "", "empty", summary=S.FILE_NOT_FOUND, data=_base(fid))


def _name(row: Dict[str, Any]) -> str:
    return row["filename"] or row["id"]


async def _content(client: ShuffleClient, fid: str, row: Dict[str, Any], data: Dict[str, Any], secrets: Tuple[str, ...]) -> str:
    """Read the content of an active file of this org into ``data``; the block's summary."""
    read = await client.file_content(
        fid,
        keep=S.FILE_TEXT_MAX_BYTES + S.FILE_SCRUB_MARGIN,
        hash_max=S.FILE_HASH_MAX_BYTES,
        known_size=row["size"],
    )
    more = (not read.finished) or read.bytes_read > len(read.kept)
    sniff = read.kept[: S.FILE_SNIFF_BYTES]
    encoding = S.text_encoding(sniff, row["content_type"], final=not more and len(read.kept) <= S.FILE_SNIFF_BYTES)
    is_text = encoding is not None
    data["bytes_read"] = read.bytes_read
    data["sha256"] = read.sha256
    data["hash_complete"] = read.sha256 is not None
    if read.sha256 is None:
        data["hash_skipped_reason"] = S.FILE_HASH_SKIPPED
    if read.sha256 is not None and row["shuffle_sha256"]:
        data["sha256_matches"] = read.sha256 == row["shuffle_sha256"]
    data["is_text"] = is_text
    name = _name(row)
    size, mismatch = S.file_size_text(row["size"], read.bytes_read, read.finished)
    if mismatch:
        data["size_mismatch"] = True
    if encoding is None:
        data["content_unavailable_reason"] = S.FILE_BINARY_NOTE
        return f"Shuffle file {name}: not text, {size}; its content is not shown"
    text, cut = await asyncio.to_thread(S.file_text, read.kept, S.FILE_TEXT_MAX_BYTES, secrets, more, encoding)
    lossy = S.file_text_lossy(read.kept, encoding, more)
    data["content"] = text
    data["content_truncated"] = cut
    data["content_encoding"] = encoding
    data["content_lossy"] = lossy
    summary = f"Read Shuffle file {name} ({size})"
    return summary + (", first 256 KB" if cut else "") + (", some bytes not valid text" if lossy else "")


async def run_read(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Read one of the customer's Shuffle files (``shuffle_file_read``): its record, and its content when it is text.
    SB-26B: when a Shuffle block of this run gave the id (``ctx.file_id_from``, set by the engine), every result says
    which (``file_id_from``), errors included; the guards and their order are ``_read``'s, unchanged."""
    res = await _read(ctx, inputs)
    if ctx.file_id_from:
        res.data = {**(res.data if isinstance(res.data, dict) else {}), "file_id_from": ctx.file_id_from}
    return res


async def _read(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """The read itself: the id's shape first (nothing asked), then the tenant, a shared org refused, the record (this
    org's own, the id asked for), and the content only for an active file."""
    fid, problem = S.file_id(inputs.get("file_id"))
    if problem is not None or fid is None:
        return _error(problem or S.FILE_ID_INVALID)
    target, refusal = await _tenant(ctx)
    if refusal is not None:
        return refusal
    try:
        require_unshared(target, "data")
    except ShuffleError as exc:
        return _error(str(exc))
    secrets = S.target_secrets(target)
    try:
        async with holding_read_slot(
            _FILES_KIND,
            target,
            per_org=S.FILE_READS_AT_ONCE,
            in_process=S.FILE_READS_IN_PROCESS,
            wait=S.FILE_SLOT_WAIT_SECONDS,
        ):
            try:
                async with asyncio.timeout(S.FILE_READ_SECONDS):
                    async with ShuffleClient(target) as client:
                        meta = await client.file_meta(fid)
                        row = S.project_file(meta, target.org_id, secrets, _workflow_names(target)) if meta is not None else None
                        if row is None or row["id"] != fid:
                            # Another org's file (Shuffle answers for any org its key's user is in), or none: no content.
                            return _not_found(fid)
                        data = _shown(row, fid)
                        if not row["readable"]:
                            data["content_unavailable_reason"] = S.FILE_NOT_ACTIVE
                            summary = f"Shuffle file {_name(row)} is not active; its content was not read"
                        else:
                            summary = await _content(client, fid, row, data, secrets)
            except ShuffleError as exc:
                return _error(_failure_text(exc))
            except TimeoutError:
                return _error(S.TIMEOUT)
    except ReadSlotBusy:
        return _error(S.FILE_READS_BUSY)
    return NodeResult("", "", "ok", summary=S.clean(summary, S.FILE_SUMMARY_MAX), data=data)
