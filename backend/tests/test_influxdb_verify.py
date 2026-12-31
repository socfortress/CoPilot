"""Verifying the InfluxDB connector must not depend on what the checks have written (#1494).

Verification used to parse the check statuses into `InfluxDBAlert` with field names the model
doesn't have, so it failed for a working connection as soon as an hour held 30 statuses -- which
the checks CoPilot provisions write within minutes.

Here the real client talks to a local HTTP server that answers like InfluxDB 2.x.

Run with: cd backend && python -m pytest tests/test_influxdb_verify.py
"""

import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler
from http.server import HTTPServer
from unittest.mock import AsyncMock
from unittest.mock import patch

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.connectors.influxdb.utils import universal  # noqa: E402

TOKEN = "good-token"
HEADER = [
    "#datatype,string,long,dateTime:RFC3339,string,string,string,string",
    "#group,false,false,false,false,false,false,false",
    "#default,_result,,,,,,",
    ",result,table,time,message,checkID,checkName,level",
]


class FakeInfluxDB(BaseHTTPRequestHandler):
    statuses = 0

    def log_message(self, *args):
        pass

    def answer(self, status, body=b"", content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # /ping answers without a token, like the real one
        self.answer(204)

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers["Authorization"] != f"Token {TOKEN}":
            self.answer(401, json.dumps({"code": "unauthorized", "message": "unauthorized access"}).encode())
            return
        rows = [f",,0,2026-12-28T17:{i % 60:02}:00Z,cpu is fine,111f856f0360d000,CPU CHECK,ok" for i in range(self.statuses)]
        self.answer(200, ("\r\n".join(HEADER + rows) + "\r\n\r\n").encode() if rows else b"", "text/csv")


@pytest.fixture
def influxdb():
    server = HTTPServer(("127.0.0.1", 0), FakeInfluxDB)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def verify(url, token=TOKEN):
    attributes = {"connector_url": url, "connector_api_key": token, "connector_extra_data": "SOCFORTRESS,telegraf"}
    with patch.object(universal, "get_connector_info_from_db", AsyncMock(return_value=attributes)), patch.object(
        universal,
        "get_db_session",
    ):
        return asyncio.run(universal.verify_influxdb_credentials(attributes))


@pytest.mark.parametrize("statuses", [0, 1, 100])
def test_a_working_connection_verifies_whatever_the_checks_wrote(influxdb, monkeypatch, statuses):
    monkeypatch.setattr(FakeInfluxDB, "statuses", statuses)
    result = verify(influxdb)
    assert result == {"connectionSuccessful": True, "message": "InfluxDB connection successful"}


def test_a_wrong_token_does_not_verify(influxdb):
    result = verify(influxdb, token="wrong-token")
    assert result["connectionSuccessful"] is False
    assert "unauthorized" in result["message"].lower()


def test_an_unreachable_server_does_not_verify():
    assert verify("http://127.0.0.1:9")["connectionSuccessful"] is False
