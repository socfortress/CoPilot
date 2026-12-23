"""Each script's outcome on a port, and what is kept of its output."""

from xml.etree.ElementTree import fromstring

import pytest

from runner import nmap_xml
from runner.nmap_xml import ScriptResult
from runner.nse_log import ScriptEvents
from runner.scripts import outcome
from runner.scripts import script_record
from runner.scripts import structured
from tests.support import FIXTURES

NMAP = FIXTURES / "nmap"
FINISHED = ScriptEvents(started=True, finished=True)
CERT_SHA256 = "428faa06cae80e15f57f063eca1726970e6d14ad06f4fcee35dbeebc77ed6105"


def result(script_id, output="", inner=""):
    element = fromstring(f'<script id="{script_id}">{inner}</script>')
    return ScriptResult(id=script_id, output=output, element=element)


def scripts_of(name, port):
    (host,) = nmap_xml.parse_file(NMAP / name).hosts
    if port is None:
        return {script.id: script for script in host.host_scripts}
    (found,) = [entry for entry in host.ports if entry.port == port]
    return {script.id: script for script in found.scripts}


def test_a_script_that_never_started_is_not_listed():
    assert outcome("ftp-anon", None, None, "7.993") is None
    assert script_record("ftp-anon", None, None, "7.993") is None


@pytest.mark.parametrize(
    "events, found, expected",
    [
        (ScriptEvents(started=True, finished=True), result("http-title", "Welcome"), ("output", None)),
        (ScriptEvents(started=True, finished=True), None, ("empty", None)),
        (ScriptEvents(started=True, finished=True), result("http-security-headers", ""), ("empty", None)),
        (ScriptEvents(started=True), None, ("timeout", None)),
        (ScriptEvents(started=True, timed_out=True), None, ("timeout", None)),
        (ScriptEvents(started=True, threw=True), None, ("failed", "error")),
        (
            ScriptEvents(started=True, finished=True, reason="The server didn't answer\x1b[31m"),
            None,
            ("failed", "The server didn't answer [31m"),
        ),
        # The XML alone (a recorded file without its log) still decides.
        (None, result("http-title", "Welcome"), ("output", None)),
        (None, result("ssl-date", "\n  ERROR: Unable to obtain data from the target\n"), ("failed", "no_data")),
    ],
)
def test_outcomes(events, found, expected):
    assert outcome("http-title" if found is None else found.id, events, found, "7.993") == expected


def test_a_failure_wins_over_a_timeout_and_a_timeout_over_nothing():
    # On the version where this script's silence is a failure, too.
    for script in ("ftp-anon", "rdp-ntlm-info"):
        assert outcome(script, ScriptEvents(started=True, threw=True, timed_out=True), None, "7.993") == ("failed", "error")
        assert outcome(script, ScriptEvents(started=True, timed_out=True, finished=True), None, "7.993") == ("timeout", None)


def test_known_failure_texts_are_read_per_nmap_version():
    bug = result("rdp-enum-encryption", "attempt to call a table value")
    assert outcome(bug.id, FINISHED, bug, "7.993") == ("failed", "nmap_bug")
    # On another version the same text is still a Lua error, never a finding.
    assert outcome(bug.id, FINISHED, bug, "7.95") == ("failed", "script_error")
    smb = result("smb-os-discovery", "\n  ERROR: Could not negotiate a connection:SMB: Failed to receive bytes: ERROR\n")
    assert outcome(smb.id, None, smb, "7.95") == ("failed", "smb1_refused")
    other = result("mysql-info", "ERROR: Script execution failed (use -d to debug)")
    assert outcome(other.id, None, other, "7.993") == ("failed", "error_output")


def test_a_script_nmap_stops_without_a_word_failed_and_did_not_find_nothing():
    names = result("rdp-ntlm-info", "\n  Target_Name: EXAMPLE", '<elem key="Target_Name">EXAMPLE</elem>')
    for version in ("7.992", "7.993"):
        for silent in (None, result("rdp-ntlm-info", "")):
            assert outcome("rdp-ntlm-info", FINISHED, silent, version) == ("failed", "nmap_bug")
        # Every other script's silence is still an answer there.
        assert outcome("ftp-anon", FINISHED, None, version) == ("empty", None)
    for version in ("7.95", "7.991", None):
        assert outcome("rdp-ntlm-info", FINISHED, None, version) == ("empty", None)
        assert script_record("rdp-ntlm-info", FINISHED, names, version)["data"] == {"Target_Name": "EXAMPLE"}


def test_the_recorded_service_scan_reads_as_the_lab_did():
    rdp = scripts_of("services-7.993.xml", 3389)
    assert script_record("rdp-enum-encryption", FINISHED, rdp["rdp-enum-encryption"], "7.993") == {
        "id": "rdp-enum-encryption",
        "outcome": "failed",
        "reason": "nmap_bug",
        "output": "attempt to call a table value",
    }
    assert script_record("rdp-ntlm-info", FINISHED, rdp.get("rdp-ntlm-info"), "7.993") == {
        "id": "rdp-ntlm-info",
        "outcome": "failed",
        "reason": "nmap_bug",
    }
    host = scripts_of("services-7.993.xml", None)
    smb = script_record("smb-os-discovery", FINISHED, host["smb-os-discovery"], "7.993")
    assert (smb["outcome"], smb["reason"]) == ("failed", "smb1_refused")
    assert "data" not in smb
    assert script_record("smb-protocols", FINISHED, host["smb-protocols"], "7.993")["data"] == {"dialects": ["2.1", "3.0", "3.1.1"]}
    headers = scripts_of("services-7.993.xml", 80)
    assert script_record("http-security-headers", FINISHED, headers["http-security-headers"], "7.993") == {
        "id": "http-security-headers",
        "outcome": "empty",
    }


def test_ssh_host_keys_become_fingerprints_without_the_keys():
    ssh = scripts_of("services-7.993.xml", 22)["ssh-hostkey"]
    record = script_record("ssh-hostkey", FINISHED, ssh, "7.993")
    # The SHA-256 fingerprints are those ssh-keygen -l prints for these keys.
    assert record["data"] == {
        "keys": [
            {
                "type": "ssh-ed25519",
                "bits": 256,
                "md5": "a8566c1bb66bd46eb70e5e47167fc7ea",
                "sha256": "dfWXq/z3IYw0VQjvpkpxD/3MAAWi4BZq0FnJH7+tc1E",
            },
            {
                "type": "ecdsa-sha2-nistp256",
                "bits": 256,
                "md5": "941b0467f2c340b8e47f3435cf512d22",
                "sha256": "KuSkXo5WpzgqqzJ7yXmi7MkizQx6UjOei/2jxeUJNO4",
            },
        ],
    }
    assert "AAAA" not in record["output"]
    assert "(ED25519)" in record["output"]


@pytest.mark.parametrize("version", ["7.993", "7.95"])
def test_a_certificate_becomes_its_names_dates_and_fingerprints(version):
    cert = scripts_of(f"tls-{version}.xml", 443)["ssl-cert"]
    record = script_record("ssl-cert", FINISHED, cert, version)
    data = record["data"]
    # 7.95 reports no SHA-256: it is computed from the certificate, and must be the same.
    assert data["sha256"] == CERT_SHA256
    assert data["sha1"] == "7341236440238e84498b3d0f24ebca96c22af3b4"
    assert data["md5"] == "b16aef454364ab370a303d4aa988e439"
    assert data["subject"] == {"commonName": "www.example.com", "organizationName": "Example Ltd"}
    assert data["san"] == {"dns": ["www.example.com", "example.com"], "ip": ["192.0.2.10"]}
    assert (data["not_before"], data["not_after"]) == ("2026-12-17T22:45:03", "2028-01-19T22:45:03")
    assert data["pubkey"] == {"type": "ec", "bits": 256}
    assert data["sig_algo"] == "ecdsa-with-SHA256"
    assert "BEGIN CERTIFICATE" not in record["output"]
    assert "Subject: commonName=www.example.com" in record["output"]


def test_tls_alpn_and_a_failed_ssl_date_on_the_recorded_tls_scan():
    scripts = scripts_of("tls-7.993.xml", 443)
    assert script_record("tls-alpn", FINISHED, scripts["tls-alpn"], "7.993")["data"] == ["h2", "http/1.1"]
    assert script_record("ssl-date", FINISHED, scripts["ssl-date"], "7.993")["reason"] == "no_data"


def test_structured_output_is_bounded():
    deep = "<table>" * 10 + "<elem>x</elem>" + "</table>" * 10
    data, truncated = structured(fromstring(f"<script>{deep}</script>"))
    assert truncated
    wide = "".join(f"<elem>{index}</elem>" for index in range(600))
    data, truncated = structured(fromstring(f"<script>{wide}</script>"))
    assert truncated and len(data) == 500
    long = "<elem key='k'>" + "y" * 5000 + "</elem>"
    data, truncated = structured(fromstring(f"<script>{long}</script>"))
    assert not truncated and len(data["k"]) == 2048
    mixed, _ = structured(fromstring("<script><elem key='a'>1</elem><elem>2</elem></script>"))
    assert mixed == {"a": "1", "_items": ["2"]}


def test_script_output_loses_control_characters_and_is_cut():
    record = script_record(
        "banner",
        FINISHED,
        result("banner", "SSH\x00-2.0\x1b[2J" + "z" * 9000),
        "7.993",
    )
    assert "\x00" not in record["output"] and "\x1b" not in record["output"]
    assert len(record["output"]) == 8192
