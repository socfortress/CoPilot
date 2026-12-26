"""A MinIO for the files that CoPilot keeps in memory (``app/threat_intel/services/kept_file.py``): a dict."""

import asyncio
from types import SimpleNamespace

from miniopy_async.error import S3Error

from app.threat_intel.services import kept_file

READ_IF_CHANGED = kept_file.KeptFile._read_if_changed  # conftest replaces it: here MinIO is fake, so the real one runs


class Minio:
    """The files, behind miniopy_async's client."""

    def __init__(self):
        self.files = {}
        self.reads = 0
        self.down = self.hangs = False

    async def session(self):
        if self.down:
            raise ConnectionRefusedError("minio:9000")
        if self.hangs:
            await asyncio.sleep(60)
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def bucket(self, name):
        await self.session()

    async def stat_object(self, bucket, name):
        if name not in self.files:
            raise S3Error("NoSuchBucket", "The specified bucket does not exist", name, "r", "h", SimpleNamespace())
        return SimpleNamespace(etag=str(len(self.files[name])) + self.files[name][-8:].hex())

    async def get_object(self, bucket, name):
        self.reads += 1

        async def read():
            return self.files[name]

        return SimpleNamespace(read=read, close=lambda: None)

    async def put_object(self, bucket, name, data, length, content_type):
        self.files[name] = data.read()
        assert len(self.files[name]) == length
        return await self.stat_object(bucket, name)


def fake_minio(monkeypatch) -> Minio:
    store = Minio()
    monkeypatch.setattr(kept_file.KeptFile, "_read_if_changed", READ_IF_CHANGED)
    monkeypatch.setattr(kept_file, "create_session", store.session)
    monkeypatch.setattr(kept_file, "create_bucket_if_not_exists", store.bucket)
    return store
