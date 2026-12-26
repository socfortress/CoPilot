"""The exposure rules (#1468), on services and script results in the shapes the runner writes. No database.

What needs no password is in ``test_attack_surface_no_password.py``.
"""

from datetime import datetime
from datetime import timedelta

import pytest

from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import exposure
from app.attack_surface.services.exposure import CLEAR
from app.attack_surface.services.exposure import UNKNOWN
from app.attack_surface.services.exposure import Found

NOW = datetime(2026, 12, 21, 3)


def service(port, name=None, method="probed", **more):
    return AttackSurfaceService(transport=more.pop("transport", "tcp"), port=port, state="open", name=name, method=method, **more)


def said(script, output, data=None):
    return {script: {"id": script, "outcome": "output", "output": output, **({"data": data} if data is not None else {})}}


def ended(script, outcome):
    return {script: {"id": script, "outcome": outcome}}


def outcomes(row, scripts=None):
    return dict(exposure.review(row, scripts or {}, NOW))


def found(row, scripts=None):
    return {rule: outcome for rule, outcome in outcomes(row, scripts).items() if isinstance(outcome, Found)}


@pytest.mark.parametrize(
    "rule, port, name",
    [
        ("exposed_rdp", 3389, "ms-wbt-server"),
        ("exposed_vnc", 5900, "vnc"),
        ("exposed_smb", 445, "microsoft-ds"),
        ("exposed_telnet", 23, "telnet"),
        ("exposed_database", 1433, "ms-sql-s"),
        ("exposed_docker_api", 2375, "docker"),
    ],
)
def test_a_service_that_should_not_face_the_internet(rule, port, name):
    what = {"database": "Microsoft SQL Server"} if rule == "exposed_database" else {}
    # Wherever it answers. Docker's API has no password to ask for.
    severity = "critical" if rule == "exposed_docker_api" else "high"
    for at in (port, 50000):
        assert found(service(at, name))[rule] == Found(severity, {"port": at, **what})
    # Named by its number alone: a guess.
    for guess in (service(port, name, method="table"), service(port), service(port, "tcpwrapped"), service(port, "unknown")):
        assert found(guess)[rule] == Found("medium", {"port": port, "identified": False, **what})
    # Nmap recognised something else there.
    assert outcomes(service(port, "ssh", product="OpenSSH"))[rule] == CLEAR
    assert outcomes(service(port, name, transport="udp"))[rule] == CLEAR


def test_an_ordinary_web_server_and_ssh_give_nothing():
    for row in (service(80, "http", product="nginx", version="1.24.0"), service(22, "ssh", product="OpenSSH"), service(443, "http")):
        assert not found(row, {**ended("http-ntlm-info", "empty"), **ended("sslv2", "empty")})


def test_rdp_says_which_computer_it_is():
    scripts = said("rdp-ntlm-info", "", {"NetBIOS_Computer_Name": "SRV", "DNS_Computer_Name": "srv.corp.example.com"})
    assert found(service(3389, "ms-wbt-server"), scripts)["exposed_rdp"].evidence["host_name"] == "srv.corp.example.com"
    assert found(service(3389, "ms-wbt-server", host_name="SRV"))["exposed_rdp"].evidence["host_name"] == "SRV"


#: As the script writes it in debug mode, which the runner uses.
NLA_ONLY = "\n  Security layer\n    CredSSP (NLA): SUCCESS\n    RDSTLS: SUCCESS\n    SSL: FAILED (HYBRID_REQUIRED_BY_SERVER)\n"
NO_NLA = "\n  Security layer\n    CredSSP (NLA): SUCCESS\n    Native RDP: SUCCESS\n    SSL: SUCCESS\n  RDP Encryption level: High\n"


def test_rdp_without_network_level_authentication():
    rdp = service(3389, "ms-wbt-server")
    assert found(rdp, said("rdp-enum-encryption", NO_NLA))["rdp_without_nla"] == Found(
        "high",
        {"port": 3389, "accepts": ["Native RDP", "SSL"]},
    )
    assert outcomes(rdp, said("rdp-enum-encryption", NLA_ONLY))["rdp_without_nla"] == CLEAR
    # The script fails on Nmap 7.992 and 7.993, and a very old server doesn't say: neither is an answer.
    for scripts in ({}, ended("rdp-enum-encryption", "failed"), said("rdp-enum-encryption", "Security layer\n Native RDP: Unknown")):
        assert outcomes(rdp, scripts)["rdp_without_nla"] == UNKNOWN
    assert outcomes(service(22, "ssh"))["rdp_without_nla"] == CLEAR


def signing(text):
    return said("smb2-security-mode", f"\n  3.1.1: \n    {text}", {"3.1.1": [text]})


def test_smb_signing():
    smb = service(445, "microsoft-ds", method="table")
    not_required = found(smb, signing("Message signing enabled but not required"))["smb_signing_not_required"]
    assert not_required == Found("medium", {"port": 445, "dialects": ["3.1.1"]})
    assert "smb_signing_not_required" in found(smb, signing("Message signing is disabled and not required!"))
    assert outcomes(smb, signing("Message signing enabled and required"))["smb_signing_not_required"] == CLEAR
    assert outcomes(smb, ended("smb2-security-mode", "empty"))["smb_signing_not_required"] == UNKNOWN
    old = said("smb-protocols", "", {"dialects": ["NT LM 0.12 (SMBv1) [dangerous, but default]", "2.0.2"]})
    assert found(smb, old)["exposed_smb"].evidence["smb1"] is True
    assert "smb1" not in found(smb, said("smb-protocols", "", {"dialects": ["3.1.1"]}))["exposed_smb"].evidence


def test_ftp_that_lets_anyone_in():
    ftp = service(21, "ftp", product="vsftpd", version="3.0.5")
    listing = "Anonymous FTP login allowed (FTP code 230)\ndrwxrwxrwx 2 0 0 4096 Jan 01 incoming [NSE: writeable]"
    assert found(ftp, said("ftp-anon", listing))["ftp_anonymous_login"] == Found(
        "medium",
        {"port": 21, "product": "vsftpd", "version": "3.0.5", "writable": True},
    )
    assert outcomes(ftp, ended("ftp-anon", "empty"))["ftp_anonymous_login"] == CLEAR
    for scripts in ({}, ended("ftp-anon", "timeout"), said("ftp-anon", 'got code 500 "?".')):
        assert outcomes(ftp, scripts)["ftp_anonymous_login"] == UNKNOWN


def test_databases_are_named():
    for port, name, database in (
        (1521, "oracle-tns", "Oracle Database"),
        (3306, "mysql", "MySQL"),
        (9042, "cassandra-native", "Cassandra"),
    ):
        assert found(service(port, name))["exposed_database"].evidence["database"] == database


def test_databases_that_speak_http():
    search = service(9200, "http", product="Elasticsearch REST API", version="8.15.0")
    assert found(search)["exposed_database"].evidence["database"] == "Elasticsearch"
    assert found(service(8086, "http", product="InfluxDB http admin"))["exposed_database"].severity == "high"
    # Port 9200 with a password shows a bare web server.
    assert found(service(9200, "http"))["exposed_database"] == Found(
        "medium",
        {"port": 9200, "database": "Elasticsearch", "identified": False},
    )
    assert found(service(9200, "wap-wsp", method="table"))["exposed_database"].severity == "medium"
    assert outcomes(service(9200, "http", product="nginx"))["exposed_database"] == CLEAR
    assert outcomes(service(9200, "ssh"))["exposed_database"] == CLEAR
    assert outcomes(service(80, "http"))["exposed_database"] == CLEAR


def test_an_open_resolver():
    dns = service(53, "domain", product="ISC BIND", transport="udp")
    assert found(dns, said("dns-recursion", "Recursion appears to be enabled"))["open_dns_recursion"].severity == "medium"
    assert outcomes(dns, ended("dns-recursion", "empty"))["open_dns_recursion"] == CLEAR
    assert outcomes(dns)["open_dns_recursion"] == UNKNOWN
    assert outcomes(service(53, "domain"))["open_dns_recursion"] == CLEAR


def test_internal_names_ntlm_gives_away():
    names = {"Target_Name": "CORP", "DNS_Domain_Name": "corp.example.com", "DNS_Computer_Name": "web1.corp.example.com"}
    exposed = found(service(443, "http"), said("http-ntlm-info", "", names))["internal_names_exposed"]
    assert exposed == Found("low", {"port": 443, "computer": "web1.corp.example.com", "domain": "corp.example.com"})
    assert outcomes(service(443, "http"), ended("http-ntlm-info", "empty"))["internal_names_exposed"] == CLEAR
    for how in ("failed", "timeout"):
        assert outcomes(service(3389, "ms-wbt-server"), ended("rdp-ntlm-info", how))["internal_names_exposed"] == UNKNOWN
    assert outcomes(service(22, "ssh"))["internal_names_exposed"] == CLEAR


def certificate(days_left, lifetime=90, port=443, name="http", **tls):
    expires = NOW + timedelta(days=days_left)
    issued = (expires - timedelta(days=lifetime)).isoformat() + "Z"
    shown = {"subject": "www.example.com", "issuer": "R11", "not_before": issued, **tls}
    return service(port, name, tunnel="ssl", tls_not_after=expires, tls_cert_sha256="a" * 64, tls=shown)


@pytest.mark.parametrize(
    "lifetime, days_left, rule",
    [
        (398, 31, None),
        (398, 29, "certificate_expiring"),
        # Automatic renewal comes at a third of the lifetime, so a quarter is late.
        (90, 30, None),
        (90, 22, "certificate_expiring"),
        (47, 15, None),
        (47, 11, "certificate_expiring"),
        (6, 2, None),
        (6, 1, "certificate_expiring"),
        (90, 0, "certificate_expired"),
        (90, -400, "certificate_expired"),
    ],
)
def test_a_certificate_near_its_end(lifetime, days_left, rule):
    scripts = {**ended("sslv2", "empty"), **ended("ssl-dh-params", "empty")}
    assert set(found(certificate(days_left, lifetime), scripts)) == ({rule} if rule else set())


def test_an_expired_certificate_says_which():
    evidence = found(certificate(-1))["certificate_expired"].evidence
    assert evidence == {"port": 443, "subject": "www.example.com", "sha256": "a" * 64, "not_after": "2026-12-20T03:00:00Z"}


def test_a_certificate_without_its_start_still_expires():
    row = certificate(20)
    row.tls = None
    assert "certificate_expiring" in found(row)


def test_self_signed_and_weak_certificates():
    assert found(certificate(60, self_signed=True))["certificate_self_signed"].severity == "low"
    # Windows signs its own for Remote Desktop.
    assert "certificate_self_signed" not in found(certificate(60, port=3389, name="ms-wbt-server", self_signed=True))
    weak = certificate(60, key={"type": "rsa", "bits": 1024}, signature="sha1WithRSAEncryption")
    assert found(weak)["certificate_weak"].evidence["weak"] == ["1024-bit RSA key", "signed with SHA1"]
    fine = ({"key": {"type": "rsa", "bits": 2048}, "signature": "sha256WithRSAEncryption"}, {"key": {"type": "ec", "bits": 256}}, {})
    for tls in fine:
        assert outcomes(certificate(60, **tls))["certificate_weak"] == CLEAR
    # A signature by its own key proves nothing, whatever it uses.
    assert outcomes(certificate(60, self_signed=True, signature="sha1WithRSA"))["certificate_weak"] == CLEAR


LOGJAM = """
  VULNERABLE:
  Transport Layer Security (TLS) Protocol DHE_EXPORT Ciphers Downgrade MitM (Logjam)
    State: VULNERABLE
"""
UNCERTAIN = """
  VULNERABLE:
  Diffie-Hellman Key Exchange Incorrectly Generated Group Parameters
    State: VULNERABLE
"""


def test_outdated_encryption():
    row, quiet = certificate(60), {**ended("sslv2", "empty"), **ended("ssl-dh-params", "empty")}
    assert outcomes(row, quiet)["weak_tls"] == CLEAR
    assert found(row, {**quiet, **said("sslv2", "SSLv2 supported")})["weak_tls"].evidence["offers"] == ["SSL 2.0"]
    assert found(row, {**quiet, **said("ssl-dh-params", LOGJAM)})["weak_tls"].evidence["offers"] == ["export-grade key exchange (Logjam)"]
    # The script's own words for this one are "MAY be secure".
    assert outcomes(row, {**quiet, **said("ssl-dh-params", UNCERTAIN)})["weak_tls"] == CLEAR
    ciphers = said("ssl-enum-ciphers", "", {"TLSv1.0": {}, "TLSv1.2": {}, "least strength": "A"})
    assert found(row, {**quiet, **ciphers})["weak_tls"].evidence["offers"] == ["TLS 1.0"]
    # One script that didn't finish, and nothing found by the others, is no answer.
    for scripts in ({}, {**quiet, **ended("ssl-dh-params", "timeout")}, {**quiet, **ended("ssl-enum-ciphers", "failed")}):
        assert outcomes(row, scripts)["weak_tls"] == UNKNOWN
    assert outcomes(service(80, "http"))["weak_tls"] == CLEAR


def test_a_name_is_judged_by_the_version_the_web_probe_agreed_on():
    assert found(certificate(60, version="tls10"))["weak_tls"].evidence["offers"] == ["nothing newer than TLS 1.0"]
    assert outcomes(certificate(60, version="tls13"))["weak_tls"] == CLEAR


def test_every_rule_has_its_texts_and_what_it_includes():
    for rule, entry in exposure.RULES.items():
        assert len(rule) <= 64 and entry.title and not entry.title.endswith(".") and entry.remediation.endswith("."), rule
        assert "  " not in entry.remediation and len(entry.title) <= 80
        # That one says no more than this one, and includes nothing itself.
        assert entry.includes is None or exposure.RULES[entry.includes].includes is None, rule


def test_a_port_that_only_its_number_tells_is_never_more_than_medium():
    everything = [service(port, None) for port in (23, 445, 1433, 2375, 3389, 5900)]
    assert {outcome.severity for row in everything for outcome in found(row).values()} == {"medium"}


def test_what_a_host_sends_in_an_unexpected_shape_breaks_nothing():
    odd = [None, "text", 7, ["a", ["b"]], {"dialects": 3}, {"_items": [{}]}]
    odd += [{"Security types": 3, "VeNCrypt auth subtypes": [7, None]}, {"Security types": ["19", {}, {"type": 19}]}]
    for data in odd:
        for script in (
            "rdp-ntlm-info",
            "smb-protocols",
            "smb2-security-mode",
            "vnc-info",
            "ssl-enum-ciphers",
            "memcached-info",
            "redis-info",
            "mongodb-info",
            "fingerprint-strings",
            "http-ntlm-info",
        ):
            for outcome in ("output", "failed"):
                record = {script: {"id": script, "outcome": outcome, "output": data, "data": data}}
                rows = [service(port, name) for port, name in ((445, "microsoft-ds"), (3389, "ms-wbt-server"), (5900, "vnc"))]
                rows += [service(port, name) for port, name in ((6379, "redis"), (11211, "memcached"), (27017, "mongodb"))]
                for row in (*rows, certificate(60), service(11211, "memcache", method="table", transport="udp")):
                    assert len(outcomes(row, record)) == len(exposure.RULES)
