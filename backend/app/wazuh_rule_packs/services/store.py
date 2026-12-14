"""
The Wazuh rule packs' objects in MinIO's ``wazuh-rule-packs`` bucket. No table: the release is a file, the rest is
small JSON.

- ``release/state.json``: the release this CoPilot holds (``StoredRelease``), pointing at its bundle;
- ``release/bundle-<sha256>.json``: that bundle, as fetched or uploaded, verified again whenever it is read;
- ``status.json``: the last check (``SyncCheck``);
- ``ignored.json``: pack id → the ``changed_in`` an admin dismissed its update at, and who.

The bundle is stored under its own hash and ``state.json`` is written after it, so a reader never pairs a release's
record with another release's bundle.
"""

import io
import json
from typing import Optional

from loguru import logger
from miniopy_async.error import S3Error
from pydantic import ValidationError

from app.data_store.data_store_operations import create_bucket_if_not_exists
from app.data_store.data_store_session import create_session
from app.wazuh_rule_packs.schema.packs import StoredRelease
from app.wazuh_rule_packs.schema.packs import SyncCheck

BUCKET = "wazuh-rule-packs"
STATE_OBJECT = "release/state.json"
STATUS_OBJECT = "status.json"
IGNORED_OBJECT = "ignored.json"
_MISSING = frozenset({"NoSuchKey", "NoSuchBucket"})


def bundle_object(bundle_sha256: str) -> str:
    return f"release/bundle-{bundle_sha256}.json"


async def read_object(name: str) -> Optional[bytes]:
    """One object, or None when it doesn't exist. Any other failure raises: an unreachable MinIO isn't "none"."""
    async with await create_session() as client:
        try:
            response = await client.get_object(BUCKET, name)
        except S3Error as e:
            if e.code in _MISSING:
                return None
            raise
        try:
            return await response.read()
        finally:
            response.close()


async def write_object(name: str, content: bytes, content_type: str = "application/json") -> None:
    await create_bucket_if_not_exists(BUCKET)
    async with await create_session() as client:
        await client.put_object(BUCKET, name, io.BytesIO(content), length=len(content), content_type=content_type)


async def delete_object(name: str) -> None:
    async with await create_session() as client:
        try:
            await client.remove_object(BUCKET, name)
        except S3Error as e:
            if e.code not in _MISSING:
                raise


def json_bytes(value) -> bytes:
    data = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return json.dumps(data, indent=2, sort_keys=True).encode("utf-8")


async def _read_model(name: str, model):
    raw = await read_object(name)
    if raw is None:
        return None
    try:
        return model.model_validate(json.loads(raw))
    except (ValueError, UnicodeDecodeError, ValidationError):
        logger.warning(f"Wazuh rule packs: {BUCKET}/{name} can't be read; it counts as none")
        return None


async def read_state() -> Optional[StoredRelease]:
    return await _read_model(STATE_OBJECT, StoredRelease)


async def read_last_check() -> Optional[SyncCheck]:
    return await _read_model(STATUS_OBJECT, SyncCheck)


async def read_bundle(state: StoredRelease) -> Optional[bytes]:
    return await read_object(bundle_object(state.bundle_sha256))


async def store_release(raw: bytes, state: StoredRelease, replaced: Optional[StoredRelease]) -> None:
    """The bundle, then the record pointing at it, then the replaced release's bundle is deleted (best effort)."""
    await write_object(bundle_object(state.bundle_sha256), raw)
    await write_object(STATE_OBJECT, json_bytes(state))
    if replaced is not None and replaced.bundle_sha256 != state.bundle_sha256:
        try:
            await delete_object(bundle_object(replaced.bundle_sha256))
        except Exception as e:  # noqa: BLE001 - an old bundle left behind is only space
            logger.warning(f"Wazuh rule packs: the replaced release's bundle wasn't deleted: {type(e).__name__}")


async def write_state(state: StoredRelease) -> None:
    await write_object(STATE_OBJECT, json_bytes(state))


async def record_check(check: SyncCheck) -> None:
    try:
        await write_object(STATUS_OBJECT, json_bytes(check))
    except Exception as e:  # noqa: BLE001 - the check's outcome is still returned and logged
        logger.error(f"Wazuh rule packs: the check couldn't be recorded in {BUCKET}/{STATUS_OBJECT}: {type(e).__name__}")


async def read_ignored() -> dict:
    """pack id → {"changed_in": int, "by": str, "at": str}; {} when there is none or it can't be read."""
    raw = await read_object(IGNORED_OBJECT)
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        logger.warning(f"Wazuh rule packs: {BUCKET}/{IGNORED_OBJECT} can't be read; no pack counts as dismissed")
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("changed_in"), int)}


async def write_ignored(ignored: dict) -> None:
    await write_object(IGNORED_OBJECT, json_bytes(ignored))
