"""ProjectDiscovery's tools' JSON lines, read from recorded files (tests/fixtures/tools)."""

from runner import pd_output
from tests.support import FIXTURES

TOOLS = FIXTURES / "tools"
CERT_SHA256 = "428faa06cae80e15f57f063eca1726970e6d14ad06f4fcee35dbeebc77ed6105"


def test_subfinder_names_are_kept_only_under_the_domains_and_in_shape():
    found = pd_output.subfinder_names(TOOLS / "subfinder.jsonl", ["example.com"])
    assert found == {
        "www.example.com": {"crtsh", "commoncrawl", "scanmalware"},
        "mail.example.com": {"scanmalware"},
        "vpn.example.com": {"crtsh"},
        "api.example.com": {"crtsh"},
    }


def test_dnsx_answers_keep_valid_addresses_and_names_once():
    answers = pd_output.dnsx_answers(TOOLS / "dnsx.jsonl")
    assert set(answers) == {"example.com", "www.example.com", "shop.example.com"}
    assert answers["www.example.com"].a == ["192.0.2.10"]
    assert answers["www.example.com"].aaaa == ["2001:db8::10"]
    assert answers["shop.example.com"].cname == ["shops.example-hosting.net"]
    assert answers["www.example.com"].addresses() == {"192.0.2.10", "2001:db8::10"}


def test_dnsx_ptr_names():
    assert pd_output.dnsx_ptr(TOOLS / "dnsx-ptr.jsonl") == {"192.0.2.10": ["www.example.com"]}


def test_cdncheck_edges_name_the_cdn_waf_or_cloud():
    assert pd_output.cdncheck_edges(TOOLS / "cdncheck.jsonl") == {
        "198.51.100.7": {"cdn": "cloudflare", "waf": None, "cloud": None},
        "203.0.113.5": {"cdn": None, "waf": None, "cloud": "aws"},
    }


def test_httpx_records():
    records = list(pd_output.httpx_records(TOOLS / "httpx.jsonl"))
    by_key = {(record["name"], record["port"]): record for record in records}
    assert len(records) == 8
    refused = by_key[("www.example.com", 8443)]
    assert (refused["status"], refused["status_code"], refused["scheme"], refused["address"]) == ("refused", None, "https", None)
    ok = by_key[("www.example.com", 443)]
    assert ok["status"] == "ok"
    assert ok["status_code"] == 200
    assert ok["address"] == "192.0.2.10"
    assert ok["title"] == "Example & Test  Portal"
    assert ok["server"] == "nginx/1.24.0"
    assert ok["technologies"] == ["Nginx:1.24.0"]
    assert ok["body_sha256"] == "1cb7597f354ab5e9783439f10f6e3892e97025b35d80b6c823d7094534d3ffb2"
    assert ok["certificate"]["sha256"] == CERT_SHA256
    assert ok["certificate"]["san"] == ["www.example.com", "example.com"]
    assert ok["certificate"]["self_signed"] is True
    redirect = by_key[("www.example.com", 80)]
    assert redirect["location"] == "https://www.example.com/"
    assert redirect["body_sha256"] is None
    assert redirect["cdn"] == {"name": "cloudflare", "type": "waf"}
    assert redirect["cname"] == ["www.example-hosting.net"]
    assert redirect["certificate"] is None
    # A name that now resolves outside the vetted addresses, or not at all.
    # httpx names its own port for these (443's plain-HTTP fallback as 80): the probe job
    # treats them as the name's (tests/test_api.py).
    assert by_key[("moved.example.com", 80)]["status"] == "not_allowed"
    assert by_key[("gone.example.com", 8443)]["status"] == "no_address"
    assert by_key[("slow.example.com", 443)]["status"] == "timeout"
    # A name given with its address: httpx repeats the whole line.
    told = by_key[("files.example.com", 443)]
    assert (told["status"], told["address"], told["title"], told["certificate"]["subject_cn"]) == (
        "ok",
        "198.51.100.30",
        "Files",
        "files.example.com",
    )
    shut = by_key[("files.example.com", 8443)]
    assert (shut["status"], shut["address"], shut["content_length"]) == ("refused", None, None)
    # No error text is kept.
    assert not [record for record in records if "error" in record]


def test_tlsx_records():
    records = list(pd_output.tlsx_records(TOOLS / "tlsx.jsonl"))
    ok, closed, odd = records
    assert (ok["name"], ok["address"], ok["port"], ok["status"], ok["version"]) == ("www.example.com", "192.0.2.10", 443, "ok", "tls13")
    assert ok["certificate"]["sha256"] == CERT_SHA256
    assert ok["certificate"]["serial"] == "1A:2B:3C:4D:5E:6F"
    assert ok["certificate"]["not_after"] == "2028-01-19T22:45:03Z"
    assert (closed["status"], closed["certificate"], closed["port"]) == ("closed", None, 8443)
    # Values outside their shape are dropped, not passed on.
    assert (odd["version"], odd["cipher"]) == (None, None)
    assert odd["certificate"]["sha256"] is None
    assert odd["certificate"]["subject_cn"] == "mail.example.com"


def test_json_lines_skips_long_lines_and_stops_at_the_cap(tmp_path, monkeypatch):
    path = tmp_path / "out.jsonl"
    path.write_bytes(b'{"a":1}\n' + b'{"b":"' + b"x" * (pd_output.MAX_LINE_BYTES + 10) + b'"}\n' + b'{"c":3}\n' + b"[1,2]\n" + b'{"d":4}')
    assert list(pd_output.json_lines(path)) == [{"a": 1}, {"c": 3}, {"d": 4}]
    monkeypatch.setattr(pd_output, "MAX_FILE_BYTES", 10)
    assert list(pd_output.json_lines(path)) == [{"a": 1}]
    assert list(pd_output.json_lines(tmp_path / "missing.jsonl")) == []


def test_certificate_needs_a_fingerprint_or_a_name():
    assert pd_output.certificate({"probe_status": True}) is None
    assert pd_output.certificate("not a dict") is None
    cert = pd_output.certificate({"subject_cn": "www.example.com", "not_before": "yesterday", "serial": "<script>"})
    assert (cert["not_before"], cert["serial"]) == (None, None)
