"""The identifier normalizers every correlation join compares through (no I/O)."""

from app.correlation.domain import normalize as n
from app.correlation.domain.normalize import AliasStrength
from app.correlation.domain.normalize import IpScope


def test_host_names_from_every_source_meet():
    assert n.normalize_host("WS-0142") == "ws-0142"
    assert n.normalize_host("ws-0142.corp.example") == "ws-0142"
    assert n.normalize_host("CORP\\WS-0142$") == "ws-0142"
    assert n.normalize_host("  WS-0142  ") == "ws-0142"


def test_an_address_is_not_a_host_name():
    assert n.normalize_host("10.0.0.5") is None
    assert n.normalize_host("") is None
    assert n.normalize_host(None) is None


def test_generic_names_never_merge_two_machines():
    assert not n.is_mergeable_host("localhost")
    assert not n.is_mergeable_host("ab")
    assert not n.is_mergeable_host(None)
    assert n.is_mergeable_host("ws-0142")


def test_accounts_lose_their_domain_and_machines_are_not_users():
    assert n.normalize_user("CORP\\jdoe") == "jdoe"
    assert n.normalize_user("JDoe") == "jdoe"
    assert n.normalize_user("NT AUTHORITY\\SYSTEM") is None
    assert n.normalize_user("NT AUTHORITY\\NETWORK SERVICE") is None
    assert n.normalize_user("Window Manager\\DWM-3") is None
    assert n.normalize_user("CORP\\WS-0142$") is None
    assert n.normalize_user("-") is None


def test_a_upn_keeps_its_domain_and_its_local_part_is_only_a_weak_alias():
    assert n.normalize_user("JDoe@Corp.Example") == "jdoe@corp.example"
    assert n.user_aliases("jdoe@corp.example") == [("jdoe@corp.example", AliasStrength.STRONG), ("jdoe", AliasStrength.WEAK)]
    assert n.user_aliases("CORP\\jdoe") == [("jdoe", AliasStrength.STRONG)]
    assert n.user_aliases("NT AUTHORITY\\SYSTEM") == []


def test_shared_accounts_relate_nothing():
    assert n.is_shared_account("administrator")
    assert n.is_shared_account("root")
    assert n.is_shared_account("admin@corp.example")
    assert n.is_shared_account(None)
    assert not n.is_shared_account("jdoe")


def test_addresses():
    assert n.normalize_ip("10.0.0.5") == "10.0.0.5"
    assert n.normalize_ip("::ffff:10.0.0.5") == "10.0.0.5"
    assert n.normalize_ip("10.0.0.5:443") == "10.0.0.5"
    assert n.normalize_ip("not an address") is None
    assert n.ip_scope("10.0.0.5") is IpScope.PRIVATE
    assert n.ip_scope("8.8.8.8") is IpScope.PUBLIC
    assert n.ip_scope("127.0.0.1") is IpScope.LOOPBACK
    assert n.ip_scope("169.254.1.1") is IpScope.LINK_LOCAL
    assert n.ip_scope("100.64.0.1") is IpScope.OTHER


def test_macs_and_which_of_them_name_one_device():
    assert n.normalize_mac("00-1A-2B-3C-4D-5E") == "00:1a:2b:3c:4d:5e"
    assert n.normalize_mac("001a.2b3c.4d5e") == "00:1a:2b:3c:4d:5e"
    assert n.normalize_mac("00:1a:2b") is None
    assert n.is_mergeable_mac("00:1a:2b:3c:4d:5e")
    assert not n.is_mergeable_mac("02:42:ac:11:00:02")  # locally administered (Docker)
    assert not n.is_mergeable_mac("01:00:5e:00:00:fb")  # multicast
    assert not n.is_mergeable_mac("00:05:9a:3c:7a:00")  # Cisco AnyConnect, the same on every laptop
    assert not n.is_mergeable_mac(None)


def test_sysmon_hashes_without_imphash_or_meaningless_digests():
    value = "SHA256=" + "a" * 64 + ",MD5=" + "B" * 32 + ",IMPHASH=" + "c" * 32
    assert n.normalize_hashes(value) == [("sha256", "a" * 64), ("md5", "b" * 32)]
    assert n.normalize_hashes("d" * 40) == [("sha1", "d" * 40)]
    assert n.normalize_hashes("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855") == []  # the empty file
    assert n.normalize_hashes("0" * 64) == []
    assert n.normalize_hashes("evil.exe") == []


def test_paths_become_stable_signatures_without_a_persons_name():
    stored = "C:\\\\Users\\\\jdoe\\\\AppData\\\\Local\\\\App\\\\12.0.3\\\\App.exe"  # JSON-escaped twice, as the indexer holds it
    assert n.normalize_path(stored) == "c:\\users\\*\\appdata\\local\\app\\#\\app.exe"
    assert n.normalize_path("C:\\Program Files\\Sophos\\Scanner.exe") == "c:\\program files\\sophos\\scanner.exe"
    assert n.normalize_path("&lt;unknown process&gt;") is None
    assert n.normalize_path("<unknown process>") is None


def test_domains():
    assert n.normalize_domain("Login.Example.COM.") == "login.example.com"
    assert n.normalize_domain("10.0.0.5") is None
    assert n.normalize_domain("not a domain") is None
