import pytest

from runner import profiles
from runner.profiles import ALLOWLIST
from runner.profiles import MUST_NOT_MISS
from runner.profiles import discovery_arguments
from runner.profiles import ports_text
from runner.profiles import process_rate
from runner.profiles import services_arguments
from runner.profiles import tls_arguments
from runner.profiles import udp_arguments

UA = "CoPilot-EASM/0.1.0 (authorised external attack surface scan)"

# The plan's decision 5: safe scripts only. A change here is a decision of its own.
PLAN_ALLOWLIST = [
    "ssl-cert",
    "ssl-date",
    "tls-alpn",
    "sslv2",
    "ssl-dh-params",
    "http-title",
    "http-headers",
    "http-security-headers",
    "http-methods",
    "http-generator",
    "http-ntlm-info",
    "ssh-hostkey",
    "ssh2-enum-algos",
    "rdp-ntlm-info",
    "rdp-enum-encryption",
    "vnc-info",
    "smb-protocols",
    "smb2-security-mode",
    "smb-os-discovery",
    "mysql-info",
    "ms-sql-info",
    "mongodb-info",
    "redis-info",
    "memcached-info",
    "ldap-rootdse",
    "smtp-commands",
    "ftp-anon",
    "snmp-info",
    "ntp-info",
    "dns-recursion",
    "ike-version",
    "banner",
]

# Never anywhere in an argument list: what reads or writes files, resumes, or widens a scan.
FORBIDDEN = ("--datadir", "--resume", "--allports", "--script-updatedb", "-iR", "-oN", "-oG", "-oA", "--servicedb", "--versiondb")


def every_argument_list():
    for pass_name in ("top_ports", "must_not_miss", "all_ports"):
        for ipv6 in (False, True):
            yield discovery_arguments(pass_name, rate=150, ipv6=ipv6, extra_ports=[2222])
    for ipv6 in (False, True):
        yield udp_arguments(rate=150, ipv6=ipv6)
        yield services_arguments(ports=[22, 80], rate=150, ipv6=ipv6, user_agent=UA)
        yield tls_arguments(ports=[443], rate=150, ipv6=ipv6, user_agent=UA, ciphers=True)


def test_the_script_allowlist_is_the_plans():
    assert list(ALLOWLIST) == PLAN_ALLOWLIST
    assert len(set(ALLOWLIST)) == len(ALLOWLIST)
    assert "vulners" not in ALLOWLIST
    assert not [script for script in ALLOWLIST if script.endswith(("-brute", "-vuln")) or "vuln-" in script]
    assert profiles.CIPHER_SCRIPT not in ALLOWLIST
    assert set(profiles.UDP_SCRIPTS) <= set(ALLOWLIST)
    assert profiles.HOST_SCRIPTS <= set(profiles.SERVICE_SCRIPTS)


def test_every_script_an_argument_list_names_is_on_the_allowlist():
    for arguments in every_argument_list():
        if "--script" in arguments:
            named = arguments[arguments.index("--script") + 1].split(",")
            assert set(named) <= {*ALLOWLIST, profiles.CIPHER_SCRIPT}
        assert not [argument for argument in arguments if argument.split("=")[0] in FORBIDDEN]


def test_the_must_not_miss_list_is_coPilots_own():
    assert len(MUST_NOT_MISS) == 32
    assert list(MUST_NOT_MISS) == sorted(set(MUST_NOT_MISS))
    assert {22, 443, 3389, 445, 5985, 2375, 9200, 27017} <= set(MUST_NOT_MISS)
    assert profiles.UDP_PORTS == (53, 123, 161, 500, 1900, 5353, 11211)


@pytest.mark.parametrize(
    "budget, concurrent, requested, expected",
    [(300, 2, None, 150), (300, 2, 100, 100), (300, 2, 1000, 150), (300, 1, None, 300), (10, 8, None, 1), (2000, 2, None, 1000)],
)
def test_each_process_gets_an_even_share_of_the_budget(budget, concurrent, requested, expected):
    assert process_rate(budget, concurrent, requested) == expected


def test_ports_are_written_as_ranges():
    assert ports_text([25, 21, 22, 23, 80, 22]) == "21-23,25,80"
    assert ports_text([443]) == "443"
    assert ports_text([]) == ""


def test_discovery_is_a_raw_syn_scan_at_exactly_the_rate():
    for pass_name in ("top_ports", "must_not_miss", "all_ports"):
        arguments = discovery_arguments(pass_name, rate=150, ipv6=False)
        assert arguments[:5] == ["-Pn", "-n", "--privileged", "-sS", "-T4"]
        assert arguments[arguments.index("--min-rate") + 1] == "150"
        assert arguments[arguments.index("--max-rate") + 1] == "150"
        assert "-sV" not in arguments
        assert "--script" not in arguments
        assert "-6" not in arguments
    assert "--top-ports" in discovery_arguments("top_ports", rate=150, ipv6=False)
    assert "-p-" in discovery_arguments("all_ports", rate=150, ipv6=False)
    assert discovery_arguments("all_ports", rate=150, ipv6=True)[-1] == "-6"
    with pytest.raises(ValueError):
        discovery_arguments("everything", rate=150, ipv6=False)


def test_the_must_not_miss_pass_adds_the_jobs_extra_ports():
    arguments = discovery_arguments("must_not_miss", rate=150, ipv6=False, extra_ports=[2222, 22, 10443])
    ports = arguments[arguments.index("-p") + 1]
    assert "2222" in ports.split(",")
    assert "10443" in ports.split(",")
    assert ports.startswith("21-23,25,53,80,")


def test_enrichment_is_an_unprivileged_connect_scan_with_the_service_scripts():
    arguments = services_arguments(ports=[443, 22, 80], rate=150, ipv6=False, user_agent=UA)
    assert arguments[:4] == ["-Pn", "-n", "--unprivileged", "-sT"]
    assert "-sV" in arguments
    assert "-d" in arguments
    assert arguments[arguments.index("--script") + 1].split(",") == list(profiles.SERVICE_SCRIPTS)
    assert arguments[arguments.index("--script-args") + 1] == f'http.useragent="{UA}"'
    assert arguments[arguments.index("-p") + 1] == "22,80,443"
    assert "--privileged" not in arguments
    assert "--min-rate" not in arguments


def test_the_tls_pass_runs_only_the_tls_scripts_and_ciphers_on_request():
    plain = tls_arguments(ports=[443], rate=150, ipv6=True, user_agent=UA)
    assert plain[plain.index("--script") + 1].split(",") == list(profiles.TLS_SCRIPTS)
    assert plain[-1] == "-6"
    # Version detection is needed for the TLS scripts' port rules (shortport.ssl).
    assert "-sV" in plain
    ciphers = tls_arguments(ports=[443], rate=150, ipv6=False, user_agent=UA, ciphers=True)
    assert ciphers[ciphers.index("--script") + 1].split(",")[-1] == "ssl-enum-ciphers"


def test_the_udp_pass_is_one_raw_process():
    arguments = udp_arguments(rate=150, ipv6=False)
    assert "--privileged" in arguments
    assert "-sU" in arguments
    assert arguments[arguments.index("-p") + 1] == "U:53,123,161,500,1900,5353,11211"
    assert arguments[arguments.index("--script") + 1].split(",") == list(profiles.UDP_SCRIPTS)


@pytest.mark.parametrize(
    "service, expected",
    [
        ({"name": "http", "tunnel": "ssl"}, True),
        ({"name": "ms-wbt-server"}, True),
        ({"name": "http"}, False),
        ({"name": "https"}, False),
        (None, False),
        ({}, False),
    ],
)
def test_the_tls_scripts_run_where_version_detection_found_tls(service, expected):
    assert profiles.is_tls_port(service) is expected
