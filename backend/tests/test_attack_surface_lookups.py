"""What outside services say about a seed (#1468): ``services/lookups.py``, against an
``httpx.MockTransport``.

Pinned here: a lookup sends the seed's value and nothing else, only to ARIN, to the registries a
redirect may lead to, or to Microsoft; a registrant is kept only when its record says it is an
organisation; every text is cleaned and bounded; "asked, and there is none" is told apart from "nobody
answered"; an answer that is too large, compressed, too slow or in another shape is no answer.
"""

import asyncio
import gzip
import json

import httpx
import pytest

from app.attack_surface.services import lookups
from app.attack_surface.services.lookups import LookupFailed
from tests.attack_surface_support import TENANT
from tests.attack_surface_support import Internet
from tests.attack_surface_support import arin
from tests.attack_surface_support import entra
from tests.attack_surface_support import network_answer
from tests.attack_surface_support import no_tenant_answer
from tests.attack_surface_support import registrant
from tests.attack_surface_support import tenant_answer

NET = "8.8.8.0/24"


@pytest.fixture
def internet(monkeypatch):
    found = Internet()
    monkeypatch.setattr(lookups, "TRANSPORT", httpx.MockTransport(found))
    return found


def redirect(to: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": to}, content=b"<html>moved</html>")


def registration(network: str = NET):
    return asyncio.run(lookups.registration(network))


def tenant(domain: str = "example.com"):
    return asyncio.run(lookups.entra_tenant(domain))


def failure(lookup) -> str:
    with pytest.raises(LookupFailed) as failed:
        lookup()
    return str(failed.value)


# --- who a range is registered to -------------------------------------------------------------------


def test_a_range_s_registration(internet):
    internet.answers[arin(NET)] = network_answer(country="US")
    assert registration() == {
        "registry": "ARIN",
        "handle": "NET-EXAMPLE-1",
        "name": "EXAMPLE-NET",
        "organisation": "Example Corp",
        "country": "US",
        "start": "8.8.8.0",
        "end": "8.8.8.255",
    }


def test_only_the_value_is_sent(internet):
    internet.answers = {arin(NET): network_answer(), entra("example.com"): tenant_answer()}
    registration()
    tenant()
    assert [request.method for request in internet.asked] == ["GET", "GET"]
    assert internet.urls == [arin(NET), entra("example.com")]
    for request in internet.asked:
        assert request.content == b"" and not request.url.query and not request.url.userinfo
        assert set(request.headers) == {"host", "accept", "accept-encoding", "connection", "user-agent"}
        assert request.headers["accept-encoding"] == "identity"
        assert request.headers["user-agent"].startswith("python-httpx/")


def test_a_redirect_is_followed_to_the_registry_that_has_the_range(internet):
    ripe, next_stop = "https://rdap.db.ripe.net/ip/8.8.8.0/24", "https://rdap.db.ripe.net/ip/8.8.8.0%20-%208.8.8.255"
    internet.answers = {
        arin(NET): redirect(ripe, 303),
        ripe: redirect("/ip/8.8.8.0%20-%208.8.8.255"),  # within a registry, without naming it
        next_stop: network_answer(country="NL"),
    }
    found = registration()
    assert (found["registry"], found["country"]) == ("RIPE NCC", "NL")
    assert internet.urls == [arin(NET), ripe, next_stop]


@pytest.mark.parametrize(
    "to",
    [
        "https://evil.example/ip/8.8.8.0/24",
        "http://rdap.db.ripe.net/ip/8.8.8.0/24",
        "https://rdap.db.ripe.net:8443/ip/8.8.8.0/24",
        "https://user:pass@rdap.db.ripe.net/ip/8.8.8.0/24",
        "https://rdap.db.ripe.net.evil.example/ip/8.8.8.0/24",
        "//169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "https://[",
    ],
)
def test_a_redirect_anywhere_else_isn_t_followed(to, internet):
    internet.answers[arin(NET)] = redirect(to)
    failure(registration)
    assert internet.urls == [arin(NET)]


def test_redirects_end(internet):
    internet.answers[arin(NET)] = redirect(arin(NET))
    assert failure(registration) == "too many redirects"
    assert len(internet.asked) == lookups.MAX_REDIRECTS + 1
    # A redirect that names nowhere leads back to where it came from.
    internet.asked.clear()
    internet.answers[arin(NET)] = httpx.Response(302)
    assert failure(registration) == "too many redirects"


@pytest.mark.parametrize(
    ("entities", "organisation"),
    [
        ([registrant("Example Corp")], "Example Corp"),
        # Registries list people and maintainer accounts as registrants too.
        ([registrant("Jane Smith", kind="individual")], None),
        ([registrant("EXAMPLE-MNT", kind="individual"), registrant("Example Corp")], "Example Corp"),
        ([registrant("Abuse Desk", kind="group")], None),
        ([registrant("Example Corp", roles=("abuse", "technical"))], None),
        ([registrant("  Example\u202e \x00 Corp\n")], "Example Corp"),
        ([registrant("x" * 300)], "x" * lookups.FIELD_MAX),
        ([registrant("")], None),
        ([], None),
        (None, None),
        ("registrant", None),
        ([None, 7, {}, {"roles": None}, {"roles": ["registrant"]}, {"roles": ["registrant"], "vcardArray": ["vcard"]}], None),
        (
            [{"roles": ["registrant"], "vcardArray": ["vcard", [None, ["fn"], [["fn"], {}, "text", "x"], ["kind", {}, "text", "org"]]]}],
            None,
        ),
        (
            [{"roles": ["registrant"], "vcardArray": ["vcard", [["kind", {}, "text", "org"], ["fn", {}, "text", ["Example", "Corp"]]]]}],
            None,
        ),
    ],
)
def test_a_registrant_is_kept_only_when_it_is_an_organisation(entities, organisation, internet):
    internet.answers[arin(NET)] = network_answer(entities=entities)
    assert registration()["organisation"] == organisation


def test_fields_in_another_shape_are_left_out(internet):
    internet.answers[arin(NET)] = network_answer(handle=7, name=["a"], country={"code": "US"}, startAddress="8.8.8.0/24", endAddress=None)
    assert registration() == {
        "registry": "ARIN",
        "handle": None,
        "name": None,
        "organisation": "Example Corp",
        "country": None,
        "start": None,
        "end": None,
    }


def test_a_range_no_registry_knows_has_no_registration(internet):
    internet.answers[arin(NET)] = httpx.Response(404, json={"errorCode": 404})
    assert registration() is None


# --- a domain's Entra tenant ------------------------------------------------------------------------


def test_a_domain_s_tenant(internet):
    internet.answers = {entra("example.com"): tenant_answer(), entra("example.org"): no_tenant_answer()}
    assert tenant() == TENANT
    assert tenant("example.org") is None


@pytest.mark.parametrize(
    "endpoint",
    [
        f"https://login.microsoftonline.us/{TENANT}/oauth2/token",
        f"https://login.partner.microsoftonline.cn/{TENANT}/oauth2/token",
    ],
)
def test_a_tenant_on_another_of_microsoft_s_clouds(endpoint, internet):
    internet.answers[entra("example.com")] = httpx.Response(200, json={"token_endpoint": endpoint})
    assert tenant() == TENANT


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, json={}),
        httpx.Response(200, json={"token_endpoint": None}),
        httpx.Response(200, json={"token_endpoint": "https://login.microsoftonline.com/common/oauth2/token"}),
        httpx.Response(200, json={"token_endpoint": f"http://login.microsoftonline.com/{TENANT}/oauth2/token"}),
        httpx.Response(400, json={"error": "invalid_request"}),
        httpx.Response(400, content=b"Bad Request"),
        httpx.Response(429, json={"error": "invalid_tenant"}),
        redirect(entra("example.org")),
    ],
)
def test_what_names_no_tenant_is_no_answer(answer, internet):
    internet.answers[entra("example.com")] = answer
    assert failure(tenant) == f"Microsoft answered {answer.status_code}"
    assert len(internet.asked) == 1


# --- what is no answer ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        (httpx.Response(429, json={}), "a registry answered 429"),
        (httpx.Response(500, content=b"oops"), "a registry answered 500"),
        (httpx.Response(200, content=b"<html>"), "a registry answered 200"),
        (httpx.Response(200, json=["ip network"]), "a registry answered 200"),
        (httpx.Response(200, json={"objectClassName": "autnum"}), "a registry answered 200"),
        (httpx.Response(200, content=b"[" * 100_000), "a registry answered 200"),
        (
            httpx.Response(200, headers={"content-encoding": "gzip"}, content=gzip.compress(json.dumps({"name": "x"}).encode())),
            "the answer was compressed",
        ),
        (httpx.Response(200, content=b" " * (lookups.MAX_BODY_BYTES + 1)), "the answer was too large"),
        (httpx.ConnectError("refused by 203.0.113.9"), "no answer (ConnectError)"),
        (httpx.ReadTimeout("slow"), "no answer (ReadTimeout)"),
    ],
)
def test_an_answer_that_can_t_be_used_is_no_answer(answer, text, internet):
    internet.answers[arin(NET)] = answer
    assert failure(registration) == text


def test_a_lookup_ends_at_its_deadline(monkeypatch):
    async def slow(request):
        await asyncio.sleep(30)

    monkeypatch.setattr(lookups, "TRANSPORT", httpx.MockTransport(slow))
    monkeypatch.setattr(lookups, "TIMEOUT_SECONDS", 0.05)
    assert failure(registration) == "no answer (TimeoutError)"


@pytest.mark.parametrize(
    ("value", "enabled"),
    [
        (None, True),
        ("", True),
        ("true", True),
        ("1", True),
        ("false", False),
        (" FALSE ", False),
        ("0", False),
        ("no", False),
        ("Off", False),
    ],
)
def test_lookups_are_on_unless_switched_off(value, enabled, monkeypatch):
    if value is None:
        monkeypatch.delenv(lookups.ENABLED_ENV, raising=False)
    else:
        monkeypatch.setenv(lookups.ENABLED_ENV, value)
    assert lookups.lookups_enabled() is enabled
