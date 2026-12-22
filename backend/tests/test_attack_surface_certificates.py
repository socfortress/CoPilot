"""One shape for a certificate, whoever read it (#1468). Pure."""

from datetime import datetime

from app.attack_surface.utils.certificates import from_nmap
from app.attack_surface.utils.certificates import from_probe

SHA = "4" * 64


def nmap(**changes):
    data = {
        "subject": {"commonName": "www.example.com", "organizationName": "Example"},
        "issuer": {"commonName": "R11", "organizationName": "Let's Encrypt"},
        "san": {"dns": ["www.example.com", "*.example.com"], "ip": ["203.0.113.10"]},
        "not_before": "2026-10-01T00:00:00",
        "not_after": "2026-12-30T23:59:59",
        "sig_algo": "sha256WithRSAEncryption",
        "pubkey": {"type": "rsa", "bits": 2048},
        "sha256": SHA,
    }
    return {**data, **changes}


def probe(**changes):
    data = {
        "subject_dn": "CN=www.example.com",
        "subject_cn": "www.example.com",
        "subject_org": [],
        "san": ["www.example.com"],
        "issuer_dn": "CN=R11, O=Let's Encrypt",
        "issuer_cn": "R11",
        "issuer_org": ["Let's Encrypt"],
        "not_before": "2026-10-01T00:00:00Z",
        "not_after": "2026-12-30T23:59:59Z",
        "self_signed": False,
        "sha256": SHA,
    }
    return {**data, **changes}


def test_nmaps_certificate():
    found = from_nmap(nmap())
    assert (found.sha256, found.not_after) == (SHA, datetime(2026, 12, 30, 23, 59, 59))
    assert found.names == ["www.example.com", "*.example.com"] and found.addresses == ["203.0.113.10"]
    assert found.tls == {
        "subject": "www.example.com",
        "issuer": "R11",
        "names": ["www.example.com", "*.example.com", "203.0.113.10"],
        "names_total": 3,
        "not_before": "2026-10-01T00:00:00Z",
        "key": {"type": "rsa", "bits": 2048},
        "signature": "sha256WithRSAEncryption",
    }


def test_the_probes_certificate():
    found = from_probe(probe(), "tls13")
    assert (found.sha256, found.not_after) == (SHA, datetime(2026, 12, 30, 23, 59, 59))
    assert found.tls == {
        "subject": "www.example.com",
        "issuer": "R11",
        "names": ["www.example.com"],
        "names_total": 1,
        "not_before": "2026-10-01T00:00:00Z",
        "version": "tls13",
    }
    # A date in another zone is the same moment.
    assert from_probe(probe(not_after="2026-12-31T01:59:59+02:00")).not_after == found.not_after


def test_who_it_is_for_when_it_has_no_common_name():
    own = {"organizationName": "Example Appliance"}
    found = from_nmap(nmap(subject=own, issuer=own, san={"dns": [], "ip": []}))
    assert found.tls["subject"] == "Example Appliance" and found.tls["self_signed"] is True
    assert (found.tls["names"], found.tls["names_total"]) == ([], 0)
    assert from_probe(probe(subject_cn=None, subject_org=["Example"])).tls["subject"] == "Example"
    assert from_probe(probe(subject_cn=None)).tls["subject"] == "CN=www.example.com"
    assert from_probe(probe(self_signed=True)).tls["self_signed"] is True
    # A certificate that names nobody isn't signed by itself.
    assert "self_signed" not in from_nmap(nmap(subject={}, issuer={})).tls


def test_a_certificate_with_many_names_keeps_the_first_and_the_count():
    names = [f"host{number}.example.com" for number in range(300)]
    found = from_nmap(nmap(san={"dns": names, "ip": []}))
    assert found.names == names
    assert found.tls["names"] == names[:100] and found.tls["names_total"] == 300


def test_what_cant_be_read():
    for nothing in (None, {}, "text", nmap(sha256=None)):
        assert from_nmap(nothing) is None
    assert from_probe(None) is None and from_probe(probe(sha256=None)) is None
    odd = from_nmap(nmap(not_after="soon", not_before=None, pubkey={"type": None, "bits": None}))
    assert odd.not_after is None
    assert "not_before" not in odd.tls and "key" not in odd.tls
