"""Nmap's XML and debug output, read from recorded files (tests/fixtures/nmap)."""

import pytest

from runner import nmap_xml
from runner.nmap_xml import NmapOutputError
from runner.nse_log import NmapLog
from runner.profiles import HOST_SCRIPTS
from runner.profiles import SERVICE_SCRIPTS
from runner.profiles import TLS_SCRIPTS
from tests.support import FIXTURES

NMAP = FIXTURES / "nmap"


def log_of(name, scripts=SERVICE_SCRIPTS, host_scripts=HOST_SCRIPTS, targets=("192.0.2.10",)):
    log = NmapLog(scripts, host_scripts, targets)
    for line in (NMAP / name).read_text().splitlines():
        log.feed(line)
    return log


def test_a_syn_scan_lists_hosts_ports_and_what_it_counted():
    run = nmap_xml.parse_file(NMAP / "syn-7.993.xml")
    assert run.version == "7.993"
    assert run.exit == "success"
    assert run.elapsed == 12.34
    assert (run.hosts_up, run.hosts_total) == (3, 4)
    assert [(info.type, info.protocol, info.services) for info in run.scaninfo] == [("syn", "tcp", "21-23,25,80,443,3389,8443")]
    first, timed_out, quiet = run.hosts
    assert (first.address, first.family, first.timed_out, first.status) == ("192.0.2.10", 4, False, "up")
    assert [(port.port, port.state, port.reason) for port in first.ports] == [
        (22, "open", "syn-ack"),
        (80, "open", "syn-ack"),
        (443, "open", "syn-ack"),
        (3389, "open", "syn-ack"),
    ]
    assert first.port_states() == {"filtered": 4, "open": 4}
    assert timed_out.timed_out
    assert timed_out.ports == []
    assert quiet.port_states() == {"filtered": 6, "closed": 2}


def test_version_detection_and_scripts_are_read_with_their_structure():
    run = nmap_xml.parse_file(NMAP / "services-7.993.xml")
    (host,) = run.hosts
    ssh = host.ports[0]
    assert ssh.service["product"] == "OpenSSH"
    assert ssh.service["conf"] == 10
    assert ssh.service["cpe"] == ["cpe:/a:openbsd:openssh:9.6p1", "cpe:/o:linux:linux_kernel"]
    assert [script.id for script in ssh.scripts] == ["banner", "ssh-hostkey", "ssh2-enum-algos"]
    https = host.ports[2]
    assert https.service["tunnel"] == "ssl"
    assert [script.id for script in host.host_scripts] == ["smb-protocols", "smb2-security-mode", "smb-os-discovery"]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"<nmaprun><host>",
        b"<html><body>not nmap</body></html>",
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><nmaprun>&a;</nmaprun>',
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><nmaprun>&e;</nmaprun>',
    ],
)
def test_output_that_is_not_nmaps_xml_is_an_error_never_an_empty_result(data):
    with pytest.raises(NmapOutputError):
        nmap_xml.parse_bytes(data)


def test_a_missing_output_file_is_an_error(tmp_path):
    with pytest.raises(NmapOutputError):
        nmap_xml.parse_file(tmp_path / "nothing.xml")


def test_hosts_ports_and_states_outside_nmaps_vocabulary_are_dropped():
    run = nmap_xml.parse_bytes(
        b'<nmaprun version="7.993"><host><address addr="192.0.2.10" addrtype="ipv4"/><ports>'
        b'<port protocol="tcp" portid="70000"><state state="open"/></port>'
        b'<port protocol="icmp" portid="1"><state state="open"/></port>'
        b'<port protocol="tcp" portid="22"><state state="maybe"/></port>'
        b'<port protocol="tcp" portid="23"><state state="open"/></port>'
        b'<extraports state="filtered" count="lots"/>'
        b'</ports></host><host><address addr="00:11:22:33:44:55" addrtype="mac"/></host></nmaprun>',
    )
    (host,) = run.hosts
    assert [port.port for port in host.ports] == [23]
    assert host.extraports == {}
    assert run.exit is None


def test_the_script_log_records_what_ran_and_how_it_ended():
    log = log_of("services-7.993.stderr")
    events = log.events
    assert events[("ssh-hostkey", "192.0.2.10", 22)].finished
    assert events[("http-methods", "192.0.2.10", 80)].finished
    generator = events[("http-generator", "192.0.2.10", 443)]
    assert generator.started and not generator.finished
    assert events[("smb-os-discovery", "192.0.2.10", None)].finished
    ftp = events[("ftp-anon", "192.0.2.10", 21)]
    assert ftp.finished and ftp.reason == "The server didn't answer the login."
    # A target the process wasn't given, and a script not on the allowlist, count for nothing.
    assert not [key for key in events if key[1] == "198.51.100.99"]
    assert not [key for key in events if key[0] == "http-vuln-cve2017-5638"]
    assert log.percent == 80.0
    assert not log.raw_socket_failure
    assert log.send_errors == 0


def test_a_script_that_threw_is_recorded_as_such():
    log = log_of("ms-sql-7.95.stderr", targets=("192.0.2.20",))
    assert log.events[("ms-sql-info", "192.0.2.20", 1433)].threw
    assert log.events[("banner", "192.0.2.20", 1433)].finished


def test_an_ipv6_host_without_a_route_and_failed_sends_are_noticed():
    log = NmapLog((), (), ["2001:db8::10", "2001:db8::20"])
    for line in (NMAP / "syn-ipv6.stderr").read_text().splitlines():
        log.feed(line)
    assert log.no_route == {"2001:db8::20"}
    assert log.send_errors == 1
    assert log.percent == 37.5


def test_a_raw_socket_refusal_is_noticed():
    log = NmapLog()
    for line in (NMAP / "raw-refused.stderr").read_text().splitlines():
        log.feed(line)
    assert log.raw_socket_failure
    assert log.fatal


def test_ipv6_targets_name_their_port_after_the_last_colon():
    log = NmapLog(TLS_SCRIPTS + ("smb-protocols",), {"smb-protocols"}, ["2001:db8::10"])
    log.feed("NSE: Finished ssl-cert against 2001:db8::10:443.")
    log.feed("NSE: Finished smb-protocols against 2001:db8::10.")
    log.feed("NSE: Finished ssl-cert against www.example.com (2001:db8::10:8443).")
    assert set(log.events) == {
        ("ssl-cert", "2001:db8::10", 443),
        ("smb-protocols", "2001:db8::10", None),
        ("ssl-cert", "2001:db8::10", 8443),
    }


@pytest.mark.parametrize(
    "line",
    [
        "NSE: Finished ssl-cert against 192.0.2.10:99999.",
        "NSE: Finished ssl-cert against 192.0.2.10.",
        "NSE: Finished ssl-cert against 192.0.2.10:443",
        " NSE: Finished ssl-cert against 192.0.2.10:443.",
        "NSE: Finished SSL-CERT against 192.0.2.10:443.",
        "x NSE: Finished ssl-cert against 192.0.2.10:443.",
    ],
)
def test_a_line_counts_only_in_its_exact_shape(line):
    log = NmapLog(TLS_SCRIPTS, (), ["192.0.2.10"])
    log.feed(line)
    assert log.events == {}
