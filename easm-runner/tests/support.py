"""Constants and helpers shared by the tests.

The runner starts fakes in place of Nmap and ProjectDiscovery's tools
(``tests/fakes/``), which answer from a JSON "world" each test writes. Addresses are
documentation ones (RFC 5737, RFC 3849) and names are example ones, which the tests'
settings treat as public.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from runner.settings import DEFAULT_USER_AGENT
from runner.settings import PD_TOOLS
from runner.settings import Settings
from runner.toolchain import Toolchain

TESTS = Path(__file__).resolve().parent
FIXTURES = TESTS / "fixtures"
FAKES = TESTS / "fakes"
TOKEN = "t" * 40
DOCUMENTATION_NETWORKS = ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
FINAL = ("completed", "partial", "failed", "cancelled")


def nmap_command(*, raw: bool = False) -> tuple[str, ...]:
    return (sys.executable, str(FAKES / "fake_nmap.py"), *(["--fake-raw"] if raw else []))


def tool_command(tool: str) -> tuple[str, ...]:
    return (sys.executable, str(FAKES / "fake_pd.py"), tool)


def make_settings(tmp_path: Path, **changes) -> Settings:
    values = {
        "token": TOKEN,
        "nmap_cmd": nmap_command(),
        "nmap_raw_cmd": nmap_command(raw=True),
        "tool_cmds": {tool: tool_command(tool) for tool in PD_TOOLS},
        "tools_manifest": tmp_path / "tools.json",
        "work_dir": tmp_path / "work",
        "max_concurrent": 2,
        "packet_budget": 300,
        "scan_timeout": 60,
        "discover_timeout": 60,
        "probe_timeout": 60,
        "job_ttl": 3600,
        "max_jobs": 50,
        "user_agent": DEFAULT_USER_AGENT,
        "public_addresses": ("203.0.113.250",),
        "resolvers": (),
        "extra_env": {
            "FAKE_NMAP_WORLD": str(tmp_path / "nmap-world.json"),
            "FAKE_PD_WORLD": str(tmp_path / "pd-world.json"),
            "FAKE_RECORD_DIR": str(tmp_path / "calls"),
        },
        "test_public_networks": DOCUMENTATION_NETWORKS,
    }
    values.update(changes)
    return Settings(**values)


def make_toolchain(settings: Settings, version: str = "7.993") -> Toolchain:
    return Toolchain(
        nmap_cmd=settings.nmap_cmd,
        nmap_raw_cmd=settings.nmap_raw_cmd,
        nmap_version=version,
        raw_mode="capability",
        tools=dict(settings.tool_cmds),
        tool_versions={tool: "1.0.0" for tool in PD_TOOLS},
    )


def write_world(settings: Settings, kind: str, world: dict) -> None:
    """The fakes' plan: ``kind`` is "nmap" or "pd"."""
    Path(settings.extra_env[f"FAKE_{kind.upper()}_WORLD"]).write_text(json.dumps(world))


def calls(settings: Settings, prefix: str) -> list[dict]:
    """Each recorded invocation of a fake whose file name starts with `prefix`, in order."""
    folder = Path(settings.extra_env["FAKE_RECORD_DIR"])
    if not folder.is_dir():
        return []
    paths = sorted(folder.glob(f"{prefix}-*.json"), key=lambda path: int(path.stem.split("-")[1]))
    return [json.loads(path.read_text()) for path in paths]


def wait_for(client: TestClient, job_id: str, statuses=FINAL, timeout: float = 30) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        response = client.get(f"/v1/jobs/{job_id}")
        assert response.status_code == 200, response.text
        body = response.json()
        if body["status"] in statuses:
            return body
        if time.monotonic() > deadline:
            raise AssertionError(f"job stayed {body['status']}")
        time.sleep(0.05)


def result(client: TestClient, job_id: str) -> tuple[dict, list[dict]]:
    response = client.get(f"/v1/jobs/{job_id}/result")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    lines = [json.loads(line) for line in response.text.splitlines()]
    return lines[0], lines[1:]


def start(client: TestClient, body: dict) -> dict:
    response = client.post("/v1/jobs", json=body)
    assert response.status_code == 202, response.text
    return response.json()


def run_job(client: TestClient, body: dict, timeout: float = 30) -> tuple[dict, dict, list[dict]]:
    """Start a job, wait for it to end, and read its result (when it has one)."""
    job = start(client, body)
    status = wait_for(client, job["job_id"], timeout=timeout)
    if status["status"] in ("completed", "partial"):
        summary, records = result(client, job["job_id"])
        return status, summary, records
    return status, {}, []


def scan(profile: str = "daily", targets=("192.0.2.10",), **fields) -> dict:
    return {"kind": "scan", "profile": profile, "targets": list(targets), **fields}
