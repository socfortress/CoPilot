"""The runner's API end to end: real processes, with fakes in place of Nmap and the tools."""

import json
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

from runner.main import create_app
from tests.support import TOKEN
from tests.support import calls
from tests.support import result
from tests.support import run_job
from tests.support import scan
from tests.support import start
from tests.support import wait_for
from tests.support import write_world

CERT_ELEMS = (
    '<table key="subject"><elem key="commonName">www.example.com</elem></table>'
    '<table key="extensions"><table><elem key="name">X509v3 Subject Alternative Name</elem>'
    '<elem key="value">DNS:www.example.com, DNS:example.com</elem></table></table>'
    '<table key="validity"><elem key="notBefore">2026-12-17T22:45:03</elem><elem key="notAfter">2028-01-19T22:45:03</elem></table>'
    '<elem key="sha256">428faa06cae80e15f57f063eca1726970e6d14ad06f4fcee35dbeebc77ed6105</elem>'
)

DAILY_WORLD = {
    "version": "7.993",
    "hosts": {
        "192.0.2.10": {
            "tcp": {
                "22": {
                    "service": {"name": "ssh", "product": "OpenSSH", "version": "9.6p1", "cpe": ["cpe:/a:openbsd:openssh:9.6p1"]},
                    "scripts": {"banner": {"output": "SSH-2.0-OpenSSH_9.6p1"}, "ssh2-enum-algos": {"log": "timeout"}},
                },
                "80": {
                    "service": {"name": "http", "product": "nginx"},
                    "scripts": {"http-title": {"output": "Welcome", "elems": '<elem key="title">Welcome</elem>'}, "http-methods": {}},
                },
                "443": {
                    "service": {"name": "http", "product": "nginx", "tunnel": "ssl"},
                    "scripts": {
                        "http-title": {"output": "Welcome"},
                        "ssl-cert": {"output": "Subject: commonName=www.example.com", "elems": CERT_ELEMS},
                        "ssl-date": {"log": "threw"},
                    },
                },
                "3389": {
                    "service": {"name": "ms-wbt-server"},
                    # Neither gets past the server's first answer on 7.993, and only one of them says so.
                    "scripts": {"rdp-enum-encryption": {"output": "attempt to call a table value"}, "rdp-ntlm-info": {}},
                },
            },
            "host_scripts": {
                "smb-os-discovery": {"output": "\n  ERROR: Could not negotiate a connection:SMB: Failed to receive bytes: ERROR\n"},
            },
        },
        "192.0.2.11": {"timeout": ["top_ports", "must_not_miss"]},
        "192.0.2.12": {"missing": True},
        "192.0.2.13": {"tcp": {"9200": {"service": {"name": "http", "product": "Elasticsearch REST API"}}}},
        "2001:db8::10": {"no_route": True},
        "2001:db8::11": {
            "tcp": {
                "443": {
                    "service": {"name": "https", "tunnel": "ssl"},
                    "scripts": {"ssl-cert": {"output": "Subject: commonName=v6.example.com"}},
                },
            },
        },
    },
}
DAILY_TARGETS = ["192.0.2.10", "192.0.2.11", "192.0.2.12", "192.0.2.13", "2001:db8::10", "2001:db8::11"]


def by_address(records):
    return {record["address"]: record for record in records if record["type"] == "host"}


def scripts(port_record):
    return {script["id"]: script for script in port_record["scripts"]}


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pid: int, timeout: float = 10) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return False


def wait_until(condition, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition never held")
        time.sleep(0.05)


# --- Access ------------------------------------------------------------------------------


def test_every_v1_route_needs_the_token(make_client, settings):
    client = make_client(settings, authorized=False)
    assert client.get("/healthz").json() == {"status": "ok"}
    for method, path in (("get", "/v1/health"), ("post", "/v1/jobs"), ("get", "/v1/jobs/" + "a" * 32), ("delete", "/v1/jobs/" + "a" * 32)):
        response = getattr(client, method)(path)
        assert response.status_code == 401
        assert response.json() == {"detail": "Missing or wrong bearer token.", "code": "unauthorized"}
    wrong = client.get("/v1/health", headers={"Authorization": "Bearer " + "x" * 40})
    assert wrong.status_code == 401
    basic = client.get("/v1/health", headers={"Authorization": f"Basic {TOKEN}"})
    assert basic.status_code == 401


def test_a_short_token_means_no_requests_at_all(make_client, settings):
    client = make_client(replace(settings, token="short"), authorized=False)
    response = client.get("/v1/health", headers={"Authorization": "Bearer short"})
    assert response.status_code == 503
    assert response.json()["code"] == "not_configured"


def test_health_describes_the_toolchain_and_the_budget(client):
    body = client.get("/v1/health").json()
    assert body["nmap"] == {"version": "7.993", "raw_mode": "capability"}
    assert body["tools"] == {"subfinder": "1.0.0", "dnsx": "1.0.0", "cdncheck": "1.0.0", "httpx": "1.0.0", "tlsx": "1.0.0"}
    assert body["profiles"] == ["daily", "weekly", "udp"]
    assert (body["packet_budget"], body["max_concurrent"], body["process_rate"]) == (300, 2, 150)
    assert body["schema"] == "copilot-easm.result.v1"
    assert body["sources"]["default"] == ["crtsh", "scanmalware", "commoncrawl"]
    assert body["public_addresses"] == ["203.0.113.250"]
    response = client.get("/healthz")
    assert response.headers["cache-control"] == "no-store"


def test_unknown_routes_and_jobs_are_plain_404s(client):
    assert client.get("/nothing").json() == {"detail": "Not Found", "code": "not_found"}
    for job_id in ("a" * 32, "../../etc", "A" * 32):
        response = client.get(f"/v1/jobs/{job_id}")
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"


# --- Refusals ----------------------------------------------------------------------------


def test_a_refusal_names_fields_and_problems_never_values(client):
    response = client.post("/v1/jobs", json=scan(targets=["192.0.2.10", "not-an-address", "198.0.0.0/8", "2001:db8::/64"]))
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "invalid_request"
    assert {(item["field"], item["problem"]) for item in body["fields"]} == {
        ("targets.1", "not_an_address"),
        ("targets.2", "too_wide"),
        ("targets.3", "ipv6_range"),
    }
    assert "not-an-address" not in response.text and "198.0.0.0" not in response.text


def test_an_address_that_isnt_public_is_refused_before_anything_runs(client, settings):
    response = client.post("/v1/jobs", json=scan(targets=["192.0.2.10", "10.1.2.3", "198.51.100.0/24", "2001:db8::10", "fd00::1"]))
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "refused_target"
    assert body["fields"] == [{"field": "targets.1", "problem": "not_public"}, {"field": "targets.4", "problem": "not_public"}]
    assert "10.1.2.3" not in response.text
    assert calls(settings, "nmap") == []


@pytest.mark.parametrize(
    "body, field, problem",
    [
        ({"kind": "scan", "profile": "hourly", "targets": ["192.0.2.10"]}, "profile", "literal_error"),
        ({"kind": "scan", "profile": "daily", "targets": []}, "targets", "too_short"),
        ({"kind": "scan", "profile": "weekly", "targets": ["192.0.2.10"], "extra_ports": [2222]}, "extra_ports", "daily_only"),
        ({"kind": "scan", "profile": "daily", "targets": ["192.0.2.10"], "extra_ports": [0]}, "extra_ports.0", "greater_than_equal"),
        ({"kind": "scan", "profile": "daily", "targets": ["192.0.2.10"], "arguments": "-sC"}, "arguments", "extra_forbidden"),
        (
            {"kind": "scan", "profile": "daily", "targets": ["192.0.2.10"], "options": {"timeout_seconds": 5}},
            "options.timeout_seconds",
            "greater_than_equal",
        ),
        (
            {"kind": "scan", "profile": "daily", "targets": ["192.0.2.10"], "options": {"script": "vulners"}},
            "options.script",
            "extra_forbidden",
        ),
        ({"kind": "nuke", "targets": ["192.0.2.10"]}, "request", "union_tag_invalid"),
        ({"kind": "discover"}, "request", "empty"),
        ({"kind": "discover", "domains": ["*.example.com"]}, "domains.0", "not_a_name"),
        ({"kind": "discover", "domains": ["example.com"], "options": {"sources": ["hackertarget"]}}, "options.sources.0", "literal_error"),
        ({"kind": "discover", "reverse": ["198.51.0.0/16"]}, "reverse.0", "too_wide"),
        ({"kind": "probe", "targets": [{"name": "www.example.com", "addresses": []}]}, "targets.0.addresses", "too_short"),
        (
            {"kind": "probe", "targets": [{"name": "www.example.com", "addresses": ["192.0.2.10"]}], "http_ports": [], "tls_ports": []},
            "request",
            "no_ports",
        ),
    ],
)
def test_requests_are_checked_field_by_field(client, body, field, problem):
    response = client.post("/v1/jobs", json=body)
    assert response.status_code == 422, response.text
    assert {"field": field, "problem": problem} in response.json()["fields"]


def test_exclusions_that_leave_nothing_are_refused(client):
    response = client.post("/v1/jobs", json=scan(targets=["192.0.2.8/30"], exclude=["192.0.2.0/24"]))
    assert response.status_code == 422
    assert response.json()["fields"] == [{"field": "exclude", "problem": "nothing_left"}]


def test_too_many_addresses_are_refused(client):
    response = client.post("/v1/jobs", json=scan(targets=["1.0.0.0/16", "1.1.0.0/16"]))
    assert response.status_code == 422
    assert response.json()["code"] == "too_many_targets"


# --- Scans -------------------------------------------------------------------------------


def test_a_daily_scan_end_to_end(client, settings):
    write_world(settings, "nmap", DAILY_WORLD)
    status, summary, records = run_job(client, scan(targets=DAILY_TARGETS, extra_ports=[9200]))
    assert status["status"] == "completed", status
    assert status["error"] is None
    assert summary["schema"] == "copilot-easm.result.v1"
    assert (summary["type"], summary["kind"], summary["profile"], summary["status"]) == ("summary", "scan", "daily", "completed")
    assert summary["nmap"]["version"] == "7.993"
    assert summary["nmap"]["versions_seen"] == ["7.993"]
    assert summary["targets"] == {"ipv4": 4, "ipv6": 2, "excluded": 0}
    assert summary["rate"] == 150
    assert summary["chunks"] == {"total": 2, "done": 2}
    assert [(group["family"], group["targets"]) for group in summary["groups"]] == [
        (4, ["192.0.2.10/31", "192.0.2.12/31"]),
        (6, ["2001:db8::10/127"]),
    ]
    times = [time for group in summary["groups"] for time in (group["started_at"], group["finished_at"])]
    assert [summary["started_at"], *times, summary["finished_at"]] == sorted([summary["started_at"], *times, summary["finished_at"]])
    assert summary["source"]["declared"] == ["203.0.113.250"]
    assert summary["counts"] == {"hosts_up": 3, "hosts_timed_out": 1, "hosts_no_route": 1, "hosts_missing": 1, "open_ports": 6}
    assert summary["records"] == len(records) == 6
    assert [record["address"] for record in records] == DAILY_TARGETS
    assert {(entry["name"], entry["family"]) for entry in summary["passes"]} == {
        ("top_ports", 4),
        ("must_not_miss", 4),
        ("services", 4),
        ("tls", 4),
        ("top_ports", 6),
        ("must_not_miss", 6),
        ("services", 6),
        ("tls", 6),
    }

    hosts = by_address(records)
    main = hosts["192.0.2.10"]
    assert (main["state"], main["family"], main["enrichment"]) == ("up", 4, "done")
    assert set(main["passes"]) == {"top_ports", "must_not_miss", "services", "tls"}
    assert main["passes"]["top_ports"]["state"] == "done"
    ports = {port["port"]: port for port in main["ports"]}
    assert sorted(ports) == [22, 80, 443, 3389]
    assert ports[22]["found_by"] == ["top_ports", "must_not_miss"]
    assert ports[22]["service"] == {"name": "ssh", "product": "OpenSSH", "version": "9.6p1", "cpe": ["cpe:/a:openbsd:openssh:9.6p1"]}
    assert ports[22]["connect_state"] == "open"
    ssh = scripts(ports[22])
    assert ssh["banner"] == {"id": "banner", "outcome": "output", "output": "SSH-2.0-OpenSSH_9.6p1"}
    assert ssh["ssh2-enum-algos"] == {"id": "ssh2-enum-algos", "outcome": "timeout"}
    web = scripts(ports[80])
    assert web["http-title"]["data"] == {"title": "Welcome"}
    # It ran and found nothing: listed, and told apart from a script that never ran.
    assert web["http-methods"] == {"id": "http-methods", "outcome": "empty"}
    assert "http-headers" not in web
    tls = scripts(ports[443])
    assert tls["ssl-cert"]["data"]["sha256"] == "428faa06cae80e15f57f063eca1726970e6d14ad06f4fcee35dbeebc77ed6105"
    assert tls["ssl-cert"]["data"]["san"]["dns"] == ["www.example.com", "example.com"]
    assert tls["ssl-date"] == {"id": "ssl-date", "outcome": "failed", "reason": "error"}
    rdp = scripts(ports[3389])
    assert rdp["rdp-enum-encryption"]["reason"] == "nmap_bug"
    assert rdp["rdp-ntlm-info"] == {"id": "rdp-ntlm-info", "outcome": "failed", "reason": "nmap_bug"}
    (smb,) = main["host_scripts"]
    assert (smb["id"], smb["outcome"], smb["reason"]) == ("smb-os-discovery", "failed", "smb1_refused")

    assert hosts["192.0.2.11"]["state"] == "timed_out"
    assert hosts["192.0.2.11"]["enrichment"] == "not_needed"
    assert hosts["192.0.2.12"]["state"] == "missing"
    elastic = hosts["192.0.2.13"]["ports"]
    assert [(port["port"], port["found_by"]) for port in elastic] == [(9200, ["must_not_miss"])]
    assert hosts["2001:db8::10"]["state"] == "no_route"
    assert hosts["2001:db8::11"]["family"] == 6
    assert scripts(hosts["2001:db8::11"]["ports"][0])["ssl-cert"]["outcome"] == "output"

    nmap = calls(settings, "nmap")
    # Discovery with raw sockets, then enrichment without, one family at a time.
    assert [(call["pass"], call["raw"], "-6" in call["argv"]) for call in nmap] == [
        ("top_ports", True, False),
        ("must_not_miss", True, False),
        ("services", False, False),
        ("services", False, False),
        ("tls", False, False),
        ("top_ports", True, True),
        ("must_not_miss", True, True),
        ("services", False, True),
        ("tls", False, True),
    ]

    def ports_of(call):
        return call["argv"][call["argv"].index("-p") + 1]

    assert nmap[0]["targets"] == ["192.0.2.10", "192.0.2.11", "192.0.2.12", "192.0.2.13"]
    # Each enrichment process scans exactly the ports it reports on, by group of hosts.
    assert [(call["targets"], ports_of(call)) for call in nmap[2:5]] == [
        (["192.0.2.10"], "22,80,443,3389"),
        (["192.0.2.13"], "9200"),
        (["192.0.2.10"], "443,3389"),
    ]
    assert [(call["targets"], ports_of(call)) for call in nmap[7:9]] == [(["2001:db8::11"], "443"), (["2001:db8::11"], "443")]


def test_hosts_with_other_open_ports_get_their_own_enrichment_process(client, settings):
    world = {
        "hosts": {
            "192.0.2.10": {"tcp": {"22": {}, "80": {}}},
            "192.0.2.11": {"tcp": {"22": {}, "80": {}}},
            "192.0.2.12": {"tcp": {"443": {}}},
        },
    }
    write_world(settings, "nmap", world)
    status, _, _ = run_job(client, scan(targets=["192.0.2.10", "192.0.2.11", "192.0.2.12"]))
    assert status["status"] == "completed"
    services = [call for call in calls(settings, "nmap") if call["pass"] == "services"]
    groups = {call["argv"][call["argv"].index("-p") + 1]: call["targets"] for call in services}
    assert groups == {"22,80": ["192.0.2.10", "192.0.2.11"], "443": ["192.0.2.12"]}
    # No TLS was found, so no TLS process ran.
    assert not [call for call in calls(settings, "nmap") if call["pass"] == "tls"]


def test_each_process_runs_in_a_clean_environment(make_client, settings):
    settings = replace(settings, passthrough_env={"HTTPS_PROXY": "http://proxy.example.com:3128"})
    client = make_client(settings)
    write_world(settings, "nmap", {"hosts": {"192.0.2.10": {"tcp": {"22": {}}}}})
    os.environ["EASM_TEST_SECRET"] = "should-not-leak"
    try:
        job = start(client, scan())
        status = wait_for(client, job["job_id"])
    finally:
        del os.environ["EASM_TEST_SECRET"]
    assert status["status"] == "completed"
    for call in calls(settings, "nmap"):
        env = call["env"]
        assert env["PATH"] == settings.tool_path
        assert env["LANG"] == env["LC_ALL"] == "C.UTF-8"
        assert Path(env["HOME"]) == settings.work_dir / job["job_id"] / "home"
        assert "EASM_TEST_SECRET" not in env
        assert "HTTPS_PROXY" not in env
        assert "-oX" in call["argv"] and "-iL" in call["argv"]
    # Once finished, only the result is left.
    assert sorted(path.name for path in (settings.work_dir / job["job_id"]).iterdir()) == ["result.ndjson"]


def test_a_weekly_scan_sweeps_every_port(client, settings):
    write_world(settings, "nmap", {"hosts": {"192.0.2.10": {"tcp": {"40000": {"service": {"name": "unknown"}}}}}})
    status, summary, records = run_job(client, scan("weekly"))
    assert status["status"] == "completed"
    assert [call["pass"] for call in calls(settings, "nmap")] == ["all_ports", "services"]
    (host,) = records
    assert [(port["port"], port["found_by"]) for port in host["ports"]] == [(40000, ["all_ports"])]
    (all_ports, _) = summary["passes"]
    assert all_ports["ports"] == "1-65535"


def test_a_udp_scan_is_one_raw_pass(client, settings):
    world = {
        "hosts": {
            "192.0.2.10": {
                "udp": {
                    "53": {"service": {"name": "domain"}, "scripts": {"dns-recursion": {"output": "Recursion appears to be enabled"}}},
                    "161": {"state": "open|filtered"},
                },
            },
        },
    }
    write_world(settings, "nmap", world)
    status, _, records = run_job(client, scan("udp"))
    assert status["status"] == "completed"
    assert [(call["pass"], call["raw"]) for call in calls(settings, "nmap")] == [("udp", True)]
    (host,) = records
    assert host["enrichment"] is None
    (port,) = host["ports"]
    assert (port["protocol"], port["port"], port["service"]) == ("udp", 53, {"name": "domain"})
    assert scripts(port)["dns-recursion"]["outcome"] == "output"


def test_an_enrichment_failure_keeps_the_discovery(client, settings):
    write_world(settings, "nmap", {"hosts": {"192.0.2.10": {"tcp": {"22": {}}}}, "fail": {"pass": "services", "mode": "exit"}})
    status, summary, records = run_job(client, scan())
    assert status["status"] == "completed"
    assert status["warnings"] == [{"code": "services_pass_failed_nmap_failed", "count": 1}]
    (host,) = records
    assert host["enrichment"] == "failed"
    assert host["passes"]["services"] == {"state": "failed"}
    assert [port["port"] for port in host["ports"]] == [22]


def test_unreadable_output_from_the_tls_pass_is_a_warning(client, settings):
    world = {
        "hosts": {"192.0.2.10": {"tcp": {"443": {"service": {"name": "https", "tunnel": "ssl"}}}}},
        "fail": {"pass": "tls", "mode": "bad_xml"},
    }
    write_world(settings, "nmap", world)
    status, _, records = run_job(client, scan())
    assert status["status"] == "completed"
    assert status["warnings"] == [{"code": "tls_pass_failed_output_invalid", "count": 1}]
    assert records[0]["enrichment"] == "done"
    assert records[0]["passes"]["tls"] == {"state": "failed"}


def test_no_raw_socket_fails_the_job_and_says_why(client, settings):
    write_world(settings, "nmap", {"fail": {"pass": "top_ports", "mode": "raw"}})
    job = start(client, scan())
    status = wait_for(client, job["job_id"])
    assert status["status"] == "failed"
    assert status["error"]["code"] == "no_raw_socket"
    response = client.get(f"/v1/jobs/{job['job_id']}/result")
    assert response.status_code == 409
    assert response.json()["code"] == "not_ready"


def test_failed_sends_mark_a_pass_degraded(client, settings):
    write_world(settings, "nmap", {"hosts": {"192.0.2.10": {"tcp": {"22": {}}}}, "send_errors": ["top_ports"]})
    _, summary, records = run_job(client, scan())
    assert records[0]["passes"]["top_ports"]["degraded"] is True
    assert "degraded" not in records[0]["passes"]["must_not_miss"]
    top = [entry for entry in summary["passes"] if entry["name"] == "top_ports"][0]
    assert top["send_errors"] == 1


def test_a_scan_past_its_time_keeps_its_finished_chunks(make_client, settings):
    settings = replace(settings, scan_timeout=4)
    client = make_client(settings)
    write_world(
        settings,
        "nmap",
        {"hosts": {"192.0.2.10": {"tcp": {"22": {}}}}, "fail": {"pass": "top_ports", "mode": "sleep", "after": 1}},
    )
    status, summary, records = run_job(client, scan(targets=["192.0.2.10", "2001:db8::10"]))
    assert status["status"] == "partial"
    assert status["error"]["code"] == "timeout"
    assert summary["status"] == "partial"
    assert summary["error"]["code"] == "timeout"
    assert summary["chunks"] == {"total": 2, "done": 1}
    # The second chunk was being probed when the time ran out: it is listed, without a finish.
    finished, stopped = summary["groups"]
    assert (finished["targets"], stopped["targets"]) == (["192.0.2.10/32"], ["2001:db8::10/128"])
    assert finished["finished_at"] and stopped["started_at"] and stopped["finished_at"] is None
    assert [record["address"] for record in records] == ["192.0.2.10"]
    # Nmap and everything it started were stopped.
    child = int((Path(settings.extra_env["FAKE_RECORD_DIR"]) / "child.pid").read_text())
    assert gone(child)


def test_a_scan_stopped_before_its_first_chunk_failed(make_client, settings):
    settings = replace(settings, scan_timeout=2)
    client = make_client(settings)
    write_world(settings, "nmap", {"fail": {"pass": "top_ports", "mode": "sleep"}})
    job = start(client, scan())
    status = wait_for(client, job["job_id"])
    assert (status["status"], status["error"]["code"]) == ("failed", "timeout")


def test_deleting_a_running_job_stops_it_and_its_processes(client, settings):
    write_world(settings, "nmap", {"fail": {"pass": "top_ports", "mode": "sleep"}})
    job = start(client, scan())
    pid_file = Path(settings.extra_env["FAKE_RECORD_DIR"]) / "child.pid"
    wait_until(pid_file.exists)
    assert client.get(f"/v1/jobs/{job['job_id']}").json()["progress"]["step"] == "top_ports"
    response = client.delete(f"/v1/jobs/{job['job_id']}")
    assert response.status_code == 204
    assert client.get(f"/v1/jobs/{job['job_id']}").status_code == 404
    assert gone(int(pid_file.read_text()))
    assert not (settings.work_dir / job["job_id"]).exists()


def test_admission_is_bounded(make_client, settings):
    settings = replace(settings, max_concurrent=1, max_jobs=2)
    client = make_client(settings)
    write_world(settings, "nmap", {"fail": {"pass": "top_ports", "mode": "sleep"}})
    first = start(client, scan())
    busy = client.post("/v1/jobs", json=scan())
    assert (busy.status_code, busy.json()["code"]) == (429, "busy")
    client.delete(f"/v1/jobs/{first['job_id']}")
    write_world(settings, "nmap", {"hosts": {}})
    for _ in range(2):
        job = start(client, scan())
        wait_for(client, job["job_id"])
    full = client.post("/v1/jobs", json=scan())
    assert (full.status_code, full.json()["code"]) == (429, "too_many_jobs")


def test_a_finished_job_is_listed_until_it_is_deleted(client, settings):
    write_world(settings, "nmap", {"hosts": {"192.0.2.10": {"missing": True}}})
    status, summary, records = run_job(client, scan())
    job_id = status["job_id"]
    assert summary["counts"]["hosts_missing"] == 1
    assert status["finished_at"] and status["started_at"]
    assert client.delete(f"/v1/jobs/{job_id}").status_code == 204
    assert client.get(f"/v1/jobs/{job_id}/result").status_code == 404


# --- Discovery ---------------------------------------------------------------------------

DISCOVER_WORLD = {
    "subfinder": {
        "example.com": [
            ["www.example.com", ["crtsh", "commoncrawl"]],
            ["api.example.com", ["scanmalware"]],
            ["random1.example.com", ["crtsh"]],
            ["ignored.example.com", ["rapiddns"]],
        ],
    },
    "dns": {
        "example.com": {"a": ["192.0.2.10"]},
        "www.example.com": {"a": ["192.0.2.10"], "aaaa": ["2001:db8::10"]},
        "api.example.com": {"cname": ["api.example-cdn.net"], "a": ["198.51.100.7"]},
        "random1.example.com": {"a": ["203.0.113.99"]},
        "legacy.example.org": {"a": ["203.0.113.5"]},
    },
    "wildcard": {"example.com": {"a": ["203.0.113.99"]}},
    "ptr": {"192.0.2.10": ["www.example.com"]},
    "edges": {"198.51.100.7": {"cdn": "cloudflare"}},
}


def test_a_discovery_end_to_end(make_client, settings):
    settings = replace(settings, passthrough_env={"HTTPS_PROXY": "http://proxy.example.com:3128"})
    client = make_client(settings)
    write_world(settings, "pd", DISCOVER_WORLD)
    body = {
        "kind": "discover",
        "domains": ["Example.com"],
        "names": ["legacy.example.org", "nothing.example.org"],
        "reverse": ["192.0.2.10/31"],
    }
    status, summary, records = run_job(client, body)
    assert status["status"] == "completed", status
    assert summary["sources"] == ["crtsh", "scanmalware", "commoncrawl"]
    names = {record["name"]: record for record in records if record["type"] == "name"}
    assert set(names) == {
        "example.com",
        "www.example.com",
        "api.example.com",
        "random1.example.com",
        "legacy.example.org",
        "nothing.example.org",
    }
    assert names["www.example.com"]["sources"] == ["commoncrawl", "crtsh"]
    assert names["www.example.com"]["origins"] == ["subfinder"]
    assert names["example.com"]["origins"] == ["domain"]
    assert names["legacy.example.org"]["origins"] == ["given"]
    assert names["www.example.com"]["aaaa"] == ["2001:db8::10"]
    assert names["random1.example.com"]["wildcard"] is True
    assert names["www.example.com"]["wildcard"] is False
    assert names["nothing.example.org"]["resolved"] is False
    addresses = {record["address"]: record for record in records if record["type"] == "address"}
    assert list(addresses) == ["192.0.2.10", "198.51.100.7", "203.0.113.5", "203.0.113.99", "2001:db8::10"]
    assert addresses["192.0.2.10"]["names"] == ["example.com", "www.example.com"]
    assert addresses["198.51.100.7"]["edge"] == {"cdn": "cloudflare", "waf": None, "cloud": None}
    assert addresses["192.0.2.10"]["public"] is True
    reverse = [record for record in records if record["type"] == "reverse"]
    assert reverse == [{"type": "reverse", "address": "192.0.2.10", "names": ["www.example.com"]}]
    assert summary["counts"] == {"names": 6, "resolved": 5, "wildcard": 1, "addresses": 5, "edges": 1, "reverse": 1}

    (subfinder,) = calls(settings, "subfinder")
    argv = subfinder["argv"]
    assert argv[argv.index("-s") + 1] == "crtsh,scanmalware,commoncrawl"
    assert argv[argv.index("-rls") + 1] == "crtsh=5/m,scanmalware=10/m,commoncrawl=10/m"
    assert "-duc" in argv
    assert subfinder["inputs"]["-dL"] == ["example.com"]
    assert subfinder["env"]["HTTPS_PROXY"] == "http://proxy.example.com:3128"
    assert subfinder["home_exists"]
    lookups = calls(settings, "dnsx")
    assert len(lookups) == 2
    assert "HTTPS_PROXY" not in lookups[0]["env"]
    wildcard_probes = [
        name
        for name in lookups[0]["inputs"]["-l"]
        if name.startswith("x") and name.endswith(".example.com") and len(name) == 17 + len(".example.com")
    ]
    assert len(wildcard_probes) == 1
    assert lookups[1]["inputs"]["-l"] == ["192.0.2.10", "192.0.2.11"]
    assert "-ptr" in lookups[1]["argv"]


def test_a_discovery_survives_subfinder_failing(client, settings):
    write_world(settings, "pd", {**DISCOVER_WORLD, "fail": {"tool": "subfinder"}})
    status, summary, records = run_job(client, {"kind": "discover", "domains": ["example.com"]})
    assert status["status"] == "completed"
    assert status["warnings"] == [{"code": "subfinder_failed", "count": 1}]
    assert [record["name"] for record in records if record["type"] == "name"] == ["example.com"]


def test_a_discovery_fails_when_dns_lookups_fail(client, settings):
    write_world(settings, "pd", {**DISCOVER_WORLD, "fail": {"tool": "dnsx"}})
    job = start(client, {"kind": "discover", "names": ["www.example.com"]})
    status = wait_for(client, job["job_id"])
    assert (status["status"], status["error"]["code"]) == ("failed", "tool_failed")


def test_a_discovery_keeps_at_most_max_names(client, settings):
    write_world(settings, "pd", DISCOVER_WORLD)
    status, _, records = run_job(client, {"kind": "discover", "domains": ["example.com"], "options": {"max_names": 2}})
    assert status["warnings"] == [{"code": "names_capped", "count": 1}]
    assert len([record for record in records if record["type"] == "name"]) == 2


def test_opt_in_sources_are_used_only_when_asked(client, settings):
    write_world(settings, "pd", DISCOVER_WORLD)
    _, summary, records = run_job(client, {"kind": "discover", "domains": ["example.com"], "options": {"sources": ["rapiddns"]}})
    assert summary["sources"] == ["rapiddns"]
    (subfinder,) = calls(settings, "subfinder")
    assert subfinder["argv"][subfinder["argv"].index("-rls") + 1] == "rapiddns=30/m"
    assert [record["name"] for record in records if record["type"] == "name"] == ["example.com", "ignored.example.com"]


# --- Probes ------------------------------------------------------------------------------

PROBE_WORLD = {
    "http": {
        "www.example.com:443": {
            "url": "https://www.example.com",
            "scheme": "https",
            "host_ip": "192.0.2.10",
            "status_code": 200,
            "title": "Welcome",
            "webserver": "nginx",
            "tls": {
                "subject_cn": "www.example.com",
                "fingerprint_hash": {"sha256": "428faa06cae80e15f57f063eca1726970e6d14ad06f4fcee35dbeebc77ed6105"},
            },
        },
        "www.example.com:80": {
            "url": "http://www.example.com",
            "scheme": "http",
            "host_ip": "192.0.2.10",
            "status_code": 301,
            "location": "https://www.example.com/",
        },
        # Resolves today to an address CoPilot didn't vet, and isn't at the one it did.
        "moved.example.com:80": {"host_ip": "198.51.100.50"},
        "moved.example.com:443": {"host_ip": "198.51.100.50"},
        # Has other addresses at every lookup, and is at all of them.
        "files.example.com:443": {"url": "https://files.example.com", "host_ip": "198.51.100.60", "status_code": 403, "anywhere": True},
    },
    "tls": {
        "192.0.2.10:443:www.example.com": {
            "tls_version": "tls13",
            "cipher": "TLS_AES_128_GCM_SHA256",
            "subject_cn": "www.example.com",
            "fingerprint_hash": {"sha256": "428faa06cae80e15f57f063eca1726970e6d14ad06f4fcee35dbeebc77ed6105"},
        },
    },
}


def test_a_probe_end_to_end(client, settings):
    write_world(settings, "pd", PROBE_WORLD)
    body = {
        "kind": "probe",
        "targets": [
            {"name": "www.example.com", "addresses": ["192.0.2.10"]},
            {"name": "api.example.com", "addresses": ["192.0.2.10"]},
            {"name": "moved.example.com", "addresses": ["192.0.2.20"]},
            {"name": "files.example.com", "addresses": ["192.0.2.31", "192.0.2.30"]},
        ],
    }
    status, summary, records = run_job(client, body)
    assert status["status"] == "completed", status
    web = {(record["name"], record["port"]): record for record in records if record["type"] == "web"}
    assert {key: record["status"] for key, record in web.items()} == {
        ("www.example.com", 80): "ok",
        ("www.example.com", 443): "ok",
        ("api.example.com", 80): "refused",
        ("api.example.com", 443): "refused",
        ("moved.example.com", 80): "refused",
        ("moved.example.com", 443): "refused",
        ("files.example.com", 80): "refused",
        ("files.example.com", 443): "ok",
    }
    assert len([record for record in records if record["type"] == "web"]) == len(web)
    assert (web[("files.example.com", 443)]["address"], web[("files.example.com", 443)]["status_code"]) == ("192.0.2.31", 403)
    assert web[("www.example.com", 443)]["certificate"]["sha256"] == "428faa06cae80e15f57f063eca1726970e6d14ad06f4fcee35dbeebc77ed6105"
    assert web[("www.example.com", 80)]["location"] == "https://www.example.com/"
    tls = {(record["name"], record["address"]): record for record in records if record["type"] == "tls"}
    assert {key: record["status"] for key, record in tls.items()} == {
        ("www.example.com", "192.0.2.10"): "ok",
        ("api.example.com", "192.0.2.10"): "closed",
        ("moved.example.com", "192.0.2.20"): "closed",
        ("files.example.com", "192.0.2.30"): "closed",
        ("files.example.com", "192.0.2.31"): "closed",
    }
    assert tls[("www.example.com", "192.0.2.10")]["version"] == "tls13"
    assert summary["counts"] == {"web": 8, "web_ok": 3, "tls": 5, "tls_ok": 1}
    assert summary["source"] == {"declared": ["203.0.113.250"]}

    httpx, again = calls(settings, "httpx")
    argv = httpx["argv"]
    vetted = ["192.0.2.10", "192.0.2.20", "192.0.2.30", "192.0.2.31"]
    assert httpx["inputs"]["-l"] == ["api.example.com", "files.example.com", "moved.example.com", "www.example.com"]
    assert httpx["inputs"]["-allow"] == vetted
    assert argv[argv.index("-p") + 1] == "80,443"
    assert argv[argv.index("-H") + 1] == f"User-Agent: {settings.user_agent}"
    assert "-random-agent=false" in argv
    assert "-fr" not in argv and "-follow-redirects" not in argv
    assert argv[argv.index("-rl") + 1] == "50"
    # The names that led elsewhere, each at its first vetted address, with everything else as before.
    assert [json.loads(line) for line in again["inputs"]["-l"]] == [
        {"target": "files.example.com", "ip": "192.0.2.31"},
        {"target": "moved.example.com", "ip": "192.0.2.20"},
    ]
    assert again["inputs"]["-allow"] == vetted
    files = {argv.index("-l") + 1, argv.index("-allow") + 1}
    assert [word for at, word in enumerate(again["argv"]) if at not in files] == [word for at, word in enumerate(argv) if at not in files]
    tlsx = calls(settings, "tlsx")
    groups = {tuple(call["inputs"]["-l"]): call["inputs"]["-sni"] for call in tlsx}
    assert groups == {
        ("192.0.2.10",): ["api.example.com", "www.example.com"],
        ("192.0.2.20",): ["moved.example.com"],
        ("192.0.2.30", "192.0.2.31"): ["files.example.com"],
    }


def test_a_probe_on_http_ports_only_runs_no_tls(client, settings):
    write_world(settings, "pd", {"http": {}})
    _, _, records = run_job(
        client,
        {"kind": "probe", "targets": [{"name": "www.example.com", "addresses": ["192.0.2.10"]}], "http_ports": [8080], "tls_ports": []},
    )
    (record,) = records
    assert (record["port"], record["status"]) == (8080, "refused")
    assert calls(settings, "tlsx") == []


def test_a_probe_fails_when_httpx_fails(client, settings):
    write_world(settings, "pd", {"fail": {"tool": "httpx"}})
    job = start(client, {"kind": "probe", "targets": [{"name": "www.example.com", "addresses": ["192.0.2.10"]}]})
    status = wait_for(client, job["job_id"])
    assert (status["status"], status["error"]["code"]) == ("failed", "tool_failed")


def test_a_probe_asks_again_only_what_led_elsewhere(client, settings):
    """A name that answers, is refused or doesn't answer in time has been asked."""
    world = {
        "www.example.com:80": {"host_ip": "192.0.2.10", "status_code": 200},
        "slow.example.com:80": {"error": "context deadline exceeded"},
    }
    write_world(settings, "pd", {"http": world})
    names = ("www.example.com", "slow.example.com", "shut.example.com")
    _, _, records = run_job(
        client,
        {
            "kind": "probe",
            "targets": [{"name": name, "addresses": ["192.0.2.10"]} for name in names],
            "http_ports": [80],
            "tls_ports": [],
        },
    )
    assert {record["name"]: record["status"] for record in records} == dict(zip(names, ("ok", "timeout", "refused")))
    assert len(calls(settings, "httpx")) == 1


def test_a_probe_keeps_its_first_look_when_the_second_fails(client, settings):
    write_world(settings, "pd", {**PROBE_WORLD, "fail": {"tool": "httpx", "after": 1}})
    names = ("www.example.com", "files.example.com")
    job = start(client, {"kind": "probe", "targets": [{"name": name, "addresses": ["192.0.2.10"]} for name in names]})
    status = wait_for(client, job["job_id"])
    assert (status["status"], status["error"]["code"]) == ("partial", "tool_failed")
    _, records = result(client, job["job_id"])
    # Nothing is said of the name that was still to be asked: not that it's closed, nor that it isn't.
    assert {(record["name"], record["port"]) for record in records} == {("www.example.com", 80), ("www.example.com", 443)}


def test_a_probe_keeps_its_http_records_when_tls_fails(client, settings):
    write_world(settings, "pd", {**PROBE_WORLD, "fail": {"tool": "tlsx"}})
    job = start(client, {"kind": "probe", "targets": [{"name": "www.example.com", "addresses": ["192.0.2.10"]}]})
    status = wait_for(client, job["job_id"])
    assert (status["status"], status["error"]["code"]) == ("partial", "tool_failed")
    summary, records = result(client, job["job_id"])
    assert summary["status"] == "partial"
    assert {record["type"] for record in records} == {"web"}


# --- Startup -----------------------------------------------------------------------------


def test_the_runner_refuses_to_start_without_nmap(tmp_path, settings):
    from fastapi.testclient import TestClient

    from runner.toolchain import ToolchainError

    app = create_app(replace(settings, nmap_cmd=None, tool_path=str(tmp_path / "empty")))
    with pytest.raises(ToolchainError, match="Nmap is not installed"):
        with TestClient(app):
            pass


def test_the_result_is_the_summary_then_one_record_a_line(client, settings):
    write_world(settings, "nmap", {"hosts": {"192.0.2.10": {"tcp": {"22": {}}}}})
    job = start(client, scan())
    wait_for(client, job["job_id"])
    response = client.get(f"/v1/jobs/{job['job_id']}/result")
    lines = response.text.splitlines()
    assert json.loads(lines[0])["type"] == "summary"
    assert [json.loads(line)["type"] for line in lines[1:]] == ["host"]
    assert response.headers["cache-control"] == "no-store"
