"""``POST /agent_data_store/upload`` stores a file in whichever bucket and under whichever name the caller says, so it can
write over any customer's files and CoPilot's own. It is an admin's alone, and each upload is in the audit log.

The harness is ``test_talon_service_account_files``': the real routes on an in-memory database, and no MinIO. Here a
dictionary takes its place.

Run with: cd backend && python -m pytest tests/test_data_store_upload.py
"""

import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest

from app.data_store import data_store_operations
from app.data_store.data_store_routes import UPLOAD_ADMIN_ONLY
from tests.test_talon_service_account_files import as_user
from tests.test_talon_service_account_files import call
from tests.test_talon_service_account_files import upload

#: A file of a case, which could be any customer's.
CASE_FILE = {"bucket_name": "copilot-cases", "object_name": "12/evidence.zip"}


class Storage:
    """MinIO's client, as far as an upload needs it."""

    def __init__(self, problem=None):
        self.opened = 0
        self.files = {}
        self.problem = problem

    async def create_session(self):
        self.opened += 1
        return self

    async def bucket_exists(self, bucket_name):
        return True

    async def fput_object(self, bucket_name, object_name, file_path, content_type):
        if self.problem:
            raise self.problem
        self.files[(bucket_name, object_name)] = Path(file_path).read_bytes()


def send(who, named=CASE_FILE, problem=None):
    """The answer to an upload by ``who``, and the storage after it."""
    storage = Storage(problem)

    async def scenario(client, _ctx):
        with patch.object(data_store_operations, "create_session", storage.create_session):
            return await client.post("/agent_data_store/upload", data=named, headers=as_user(who) if who else {}, **upload())

    return call(scenario), storage


@pytest.mark.parametrize(
    "who, status",
    [
        ("ana", 403),
        ("resp", 403),
        ("portal", 403),
        # A token from before the demotion still says admin.
        ("demoted", 403),
        (None, 401),
    ],
)
def test_nobody_but_an_admin_can_upload(who, status, audit_rows):
    answer, storage = send(who)
    assert answer.status_code == status, answer.text
    if who == "demoted":
        assert answer.json()["message"] == UPLOAD_ADMIN_ONLY
    assert (storage.opened, storage.files, audit_rows) == (0, {}, [])


def test_an_admins_upload_is_stored_and_in_the_audit_log(audit_rows):
    answer, storage = send("admin")
    assert answer.status_code == 200, answer.text
    assert storage.files == {("copilot-cases", "12/evidence.zip"): b"hello"}
    sha256 = hashlib.sha256(b"hello").hexdigest()
    what = {"bucket_name": "copilot-cases", "object_key": "12/evidence.zip", "file_name": "note.txt", "file_size": 5, "file_hash": sha256}
    assert answer.json() == {"success": True, "message": "File note.txt uploaded successfully", "content_type": "text/plain", **what}
    (row,) = audit_rows
    assert (row.action, row.result, row.actor_username, row.customer_code) == ("datastore.file_create", "success", "admin", None)
    assert (row.entity_type, row.entity_id, row.new_value) == ("stored_file", "12/evidence.zip", what)


def test_a_long_name_fits_the_audit_log(audit_rows):
    # A name in storage can be longer than the column, and a row that doesn't fit is lost.
    name = "12/" + "x" * 900
    answer, storage = send("admin", {**CASE_FILE, "object_name": name})
    assert answer.status_code == 200 and list(storage.files) == [("copilot-cases", name)]
    (row,) = audit_rows
    assert (row.entity_id, row.new_value["object_key"]) == (name[:256], name)


def test_an_upload_that_fails_is_not_in_the_audit_log(audit_rows):
    answer, storage = send("admin", problem=OSError("storage is full"))
    assert (answer.status_code, storage.files, audit_rows) == (500, {}, [])
