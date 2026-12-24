"""A computer's own name (#1468), as an open port gives it away: which names count as one computer's, and where a
scan's result has one. No database."""

from datetime import datetime

import pytest

from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import details
from app.attack_surface.utils import host_names
from app.attack_surface.utils.host_names import HostName
from app.attack_surface.utils.host_names import parse
from app.attack_surface.utils.host_names import same_computer
from app.attack_surface.utils.host_names import same_name

NOW = datetime(2026, 12, 21, 3)


# --- names --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "given, name",
    [
        ("SRV01", HostName("srv01", "")),
        ("srv01.Corp.Example.", HostName("srv01", "corp.example")),
        # Nmap ends a NetBIOS name with these four characters.
        ("SRV01\\x00", HostName("srv01", "")),
        ("  web_01.corp.example\n", HostName("web_01", "corp.example")),
        ("1srv", HostName("1srv", "")),
        ("xn--bcher-kva.example", HostName("xn--bcher-kva", "example")),
        # What NetBIOS left out the end of.
        ("PRODUCTION-WEB-", HostName("production-web-", "")),
    ],
)
def test_a_name_is_read_as_a_host_and_its_domain(given, name):
    assert parse(given) == name


@pytest.mark.parametrize(
    "given",
    [
        None,
        "",
        ".",
        5,
        ["srv01"],
        "192.0.2.10",
        "2001:db8::1",
        "*.example.com",
        "srv 01",
        "-srv01",
        "srv01-",
        "production-web-.example",
        "-production-web",
        "srv..example",
        "<b>srv01</b>",
        "srv01\u202egnp",
        "s\u0440v01",
        "a" * 64,
        ".".join(["a" * 60] * 5),
        "localhost",
        "LOCALHOST.localdomain",
        "ESMTP ready.",
    ],
)
def test_what_can_t_be_a_computer_s_name(given):
    assert parse(given) is None


@pytest.mark.parametrize(
    "one, other, same",
    [
        ("WEB01", "web01.corp.example", True),
        ("web01.corp.example", "web01.corp.example", True),
        ("web01.corp.example", "web01.lab.example", False),
        ("web01", "web02", False),
        ("web1", "web10", False),
        # Fifteen characters is as much of a longer name as NetBIOS holds.
        ("ACME-FILESERVER", "acme-fileserver-02.corp.example", True),
        ("ACME-FILESERVER", "acme-fileserver", True),
        ("PRODUCTION-WEB-", "production-web-01.corp.example", True),
        ("ACME-FILESERVE", "acme-fileserver-02", False),
        ("acme-fileserver.corp.example", "acme-fileserver-02.corp.example", False),
    ],
)
def test_two_names_of_one_computer(one, other, same):
    assert same_computer(parse(one), parse(other)) is same
    assert same_computer(parse(other), parse(one)) is same


def test_two_names_of_which_neither_was_cut_off():
    assert same_name(parse("WEB01"), parse("web01.corp.example"))
    assert not same_name(parse("web01.corp.example"), parse("web01.lab.example"))
    assert not same_name(parse("ACME-FILESERVER"), parse("acme-fileserver-02.corp.example"))


def test_a_name_is_written_whole():
    assert str(parse("SRV01.corp.example")) == "srv01.corp.example"
    assert str(parse("SRV01")) == "srv01"


# --- where a port gives one away ----------------------------------------------------------------------


def said(script, output="", data=None):
    return {script: {"id": script, "outcome": "output", "output": output, **({"data": data} if data is not None else {})}}


def scan(row, service, scripts):
    """One look at an open port. ``service`` is what Nmap said of it, None when it only saw it open."""
    port = {"protocol": "tcp", "connect_state": "open", "service": service and {"method": "probed", "conf": 10, **service}}
    details.from_scan(row, port, scripts, NOW)
    return row.host_name, row.host_name_source


def open_port(**known):
    return AttackSurfaceService(transport="tcp", port=443, state="open", first_seen_at=NOW, last_seen_at=NOW, **known)


def read(service, scripts=None):
    """What the first look leaves."""
    return scan(open_port(), service, scripts or {})


def certificate(subject, issuer):
    return said("ssl-cert", data={"subject": {"commonName": subject}, "issuer": {"commonName": issuer}, "sha256": "ab" * 32})


RDP = {"name": "ms-wbt-server", "product": "Microsoft Terminal Services", "ostype": "Windows"}
NTLM = {"Target_Name": "CORP", "NetBIOS_Computer_Name": "SRV01", "DNS_Computer_Name": "srv01.corp.example"}


def test_remote_desktop_and_web_servers_say_it_when_someone_would_log_in():
    assert read(RDP, said("rdp-ntlm-info", data=NTLM)) == ("srv01.corp.example", host_names.NTLM)
    assert read({"name": "http"}, said("http-ntlm-info", data=NTLM)) == ("srv01.corp.example", host_names.NTLM)
    only = {"NetBIOS_Computer_Name": "SRV01"}
    assert read(RDP, said("rdp-ntlm-info", data=only)) == ("SRV01", host_names.NTLM)


def test_the_certificate_windows_signs_for_remote_desktop():
    assert read(RDP, certificate("srv01.corp.example", "srv01.corp.example")) == ("srv01.corp.example", host_names.RDP_CERTIFICATE)
    # One from an authority carries the name people connect to.
    assert read(RDP, certificate("remote.example.com", "Example CA")) == (None, None)
    # Another service's, signed by itself or not, says nothing of the computer.
    assert read({"name": "http", "tunnel": "ssl"}, certificate("srv01", "srv01")) == (None, None)
    # What the service says of itself is newer than its certificate.
    both = {**said("rdp-ntlm-info", data=NTLM), **certificate("old01", "old01")}
    assert read(RDP, both) == ("srv01.corp.example", host_names.NTLM)


def test_file_sharing_and_directories_say_it():
    smb = {"name": "microsoft-ds", "product": "Samba smbd"}
    assert read(smb, said("smb-os-discovery", data={"fqdn": "files01.corp.example", "server": "FILES01\\x00"})) == (
        "files01.corp.example",
        host_names.SMB,
    )
    assert read(smb, said("smb-os-discovery", data={"server": "FILES01\\x00"})) == ("FILES01", host_names.SMB)
    assert read({**smb, "hostname": "FILES01"}) == ("FILES01", host_names.SMB)
    root = "\nLDAP Results\n  <ROOT>\n      dnsHostName: dc01.corp.example\n      serverName: CN=DC01,CN=Servers\n"
    assert read({"name": "ldap"}, said("ldap-rootdse", root)) == ("dc01.corp.example", host_names.LDAP)
    assert read({"name": "ldap"}, said("ldap-rootdse", root.replace("\n", "\r\n"))) == ("dc01.corp.example", host_names.LDAP)
    # An empty one isn't the line below it.
    assert read({"name": "ldap"}, said("ldap-rootdse", root.replace(" dc01.corp.example", "\n      dc02"))) == (None, None)
    assert read({"name": "ldap", "hostname": "DC01"}) == ("DC01", host_names.LDAP)


def test_a_greeting_is_only_that():
    assert read({"name": "smtp", "product": "Postfix smtpd", "hostname": " mail.example.com"}) == ("mail.example.com", host_names.BANNER)
    # Nobody's name, but text worth showing.
    assert read({"name": "ftp", "hostname": "Welcome to FTP"}) == ("Welcome to FTP", host_names.BANNER)
    # A name in the wrong shape loses to a greeting, and to nothing.
    assert read({**RDP, "hostname": "gate"}, said("rdp-ntlm-info", data={"DNS_Computer_Name": "a b"})) == ("gate", host_names.BANNER)
    assert read(RDP, said("rdp-ntlm-info", data="broken")) == (None, None)


def test_a_name_goes_when_the_port_stops_giving_one():
    known = {"host_name": "SRV01", "host_name_source": host_names.NTLM, "name": "ms-wbt-server", "identified_at": datetime(2026, 12, 1)}
    assert scan(open_port(**known), RDP, {}) == (None, None)
    # One that wasn't looked at closer keeps what is known of it.
    assert scan(open_port(**known), None, {}) == ("SRV01", host_names.NTLM)


def test_a_certificate_that_couldn_t_be_read_tonight_still_names_the_computer():
    row = open_port()
    assert scan(row, RDP, certificate("srv01", "srv01")) == ("srv01", host_names.RDP_CERTIFICATE)
    assert scan(row, RDP, {"ssl-cert": {"id": "ssl-cert", "outcome": "timeout"}}) == ("srv01", host_names.RDP_CERTIFICATE)


def test_a_long_name_is_cut_to_its_column():
    given, source = read({"name": "smtp", "hostname": "x" * 400})
    assert (len(given), source) == (253, host_names.BANNER)
