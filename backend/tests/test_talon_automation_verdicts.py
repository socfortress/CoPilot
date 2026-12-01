"""The verdict context beside the agreement gate's score, ``GET /api/talon/v2/automation/{customer_code}/verdicts``
(``services/talon_automation_verdicts.py``; talon-analyst AP-2b, SPEC D104 b, its §5.9 FR-API-47).

Pinned here:
- the answer: copied field by field, what agrees computed here (a true positive rated High or Critical,
  a false positive rated Low or Informational; Medium counts neither way, as either verdict), the
  window asked for forwarded as ``days``;
- the owner and the shape: another customer's answer, another window, a severity CoPilot doesn't
  have, a negative or non-integer count, an unknown ``verdicts`` value: a wrong-shape 502, never shown;
- who: an admin by token *and* role, never anyone else or a demoted admin's old token; a customer as
  written, before talon-analyst is asked; behind "Talon v2"; only the API key goes to talon-analyst;
- talon-analyst's refusals as fixed texts: 404 ``unsupported``, 503 no CoPilot reads, 502 a failed read,
  401 CoPilot's key (a 502), no answer.

Real routers, a real in-memory database (``talon_v2_support``), talon-analyst as an
``httpx.MockTransport`` under the real memory client. No network.
"""
import asyncio
import os
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.auth.utils import AuthHandler  # noqa: E402
from app.connectors.talon.services import talon_automation_verdicts as verdicts  # noqa: E402
from app.connectors.talon.services import talon_memory  # noqa: E402
from app.connectors.talon.utils import memory_client  # noqa: E402
from tests.talon_v2_support import ACME  # noqa: E402
from tests.talon_v2_support import GLOBEX  # noqa: E402
from tests.talon_v2_support import TALON_KEY  # noqa: E402
from tests.talon_v2_support import USERS  # noqa: E402
from tests.talon_v2_support import _app  # noqa: E402
from tests.talon_v2_support import _Db  # noqa: E402
from tests.talon_v2_support import _seed  # noqa: E402
from tests.talon_v2_support import as_user  # noqa: E402
from tests.talon_v2_support import body_of  # noqa: E402

URL = "http://talon-user:talon-pass@talon.invalid:3100/?token=abc"
SINCE = "2026-09-02T12:00:00Z"


def connector():
    return {"connector_name": "Talon", "connector_url": URL, "connector_api_key": TALON_KEY, "connector_password": "pw"}


def counts(**values):
    return {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Informational": 0, **values}


def payload(code=ACME, days=90, **overrides):
    """talon-analyst's FR-API-47 answer."""
    answer = {
        "customer_code": code,
        "days": days,
        "since": SINCE,
        "reports": 30,
        "testing_left_out": 3,
        "undecided": 5,
        "unrated": 1,
        "true_positive": counts(Critical=2, High=8, Medium=3, Low=2),
        "false_positive": counts(High=1, Medium=2, Low=3, Informational=3),
        "verdicts": "read",
        "capped": False,
    }
    answer.update(overrides)
    return answer


class Fake:
    def __init__(self, answer=None):
        self.answer = answer
        self.requests = []

    async def handler(self, request):
        self.requests.append(request)
        code = request.url.path.split("/")[-1]
        days = int(request.url.params.get("days", "90"))
        if self.answer is None:
            return httpx.Response(200, json=payload(code, days))
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, dict):
            return httpx.Response(200, json=self.answer)
        return self.answer

    def new_client(self, timeout):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler), timeout=timeout)


def get(code=ACME, user="admin", *, answer=None, enabled=True, query="", headers=None):
    fake = Fake(answer)

    async def _inner():
        db = await _Db().create()
        try:
            await _seed(db, enabled)

            async def resolve_user(self, request, username):
                if username not in USERS:
                    return None
                uid, role, _, _ = USERS[username]
                return SimpleNamespace(id=uid, username=username, role_id=role)

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(AuthHandler, "decode_token", lambda self, token: (token, USERS.get(token, (0, 0, [], []))[2])),
                )
                stack.enter_context(patch.object(AuthHandler, "_resolve_user", resolve_user))
                stack.enter_context(patch.object(memory_client, "_new_client", fake.new_client))
                stack.enter_context(patch.object(talon_memory, "get_connector_info_from_db", AsyncMock(return_value=connector())))
                transport = httpx.ASGITransport(app=_app(db))
                async with httpx.AsyncClient(transport=transport, base_url="http://copilot") as client:
                    return await client.get(
                        f"/talon/v2/automation/{code}/verdicts{query}",
                        headers={**as_user(user), **(headers or {})},
                    )
        finally:
            await db.dispose()

    return asyncio.run(_inner()), fake


# ── the answer ────────────────────────────────────────────────────────────────


def test_the_answer_is_relayed_with_what_agrees_computed_here():
    response, fake = get()
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = body_of(response)
    assert body["true_positive"] == counts(Critical=2, High=8, Medium=3, Low=2)
    assert body["false_positive"] == counts(High=1, Medium=2, Low=3, Informational=3)
    # Agreeing: true positives rated High or Critical (2 + 8), false positives rated Low or
    # Informational (3 + 3). Medium counts neither way (3 + 2), so compared is every decided alert
    # with a known severity but Medium (12 + 7).
    assert (body["agreed"], body["compared"], body["neutral"]) == (16, 19, 5)
    assert (body["reports"], body["testing_left_out"], body["undecided"], body["unrated"]) == (30, 3, 5, 1)
    assert (body["customer_code"], body["days"], body["verdicts"], body["capped"]) == (ACME, 90, "read", False)
    assert body["since"] == "2026-09-02T12:00:00+00:00"
    (request,) = fake.requests
    assert request.url.path == f"/v2/automation/verdicts/{ACME}" and request.url.params["days"] == "90"


def test_the_window_asked_for_is_forwarded():
    response, fake = get(query="?days=30")
    assert response.status_code == 200 and body_of(response)["days"] == 30
    assert fake.requests[0].url.params["days"] == "30"


@pytest.mark.parametrize("query", ["?days=0", "?days=366", "?days=x"])
def test_a_window_out_of_range_is_refused_before_talon_is_asked(query):
    response, fake = get(query=query)
    assert response.status_code == 422 and fake.requests == []


def test_only_the_api_key_goes_to_talon():
    _, fake = get(headers={"X-Talon-User": "1", "X-Talon-Customers": "*"})
    (request,) = fake.requests
    assert request.headers["x-api-key"] == TALON_KEY
    assert not [h for h in request.headers if h.lower().startswith("x-talon")] and "authorization" not in request.headers
    assert str(request.url).startswith(f"http://talon.invalid:3100/v2/automation/verdicts/{ACME}?")


def test_a_missing_severity_reads_zero():
    answer = payload(true_positive={"High": 4}, false_positive={})
    body = body_of(get(answer=answer)[0])
    assert body["true_positive"] == counts(High=4) and body["false_positive"] == counts()
    assert (body["agreed"], body["compared"], body["neutral"]) == (4, 4, 0)


@pytest.mark.parametrize(
    ("verdict", "severity", "outcome"),
    [
        ("true_positive", "Critical", "agrees"),
        ("true_positive", "High", "agrees"),
        ("true_positive", "Medium", "neither"),
        ("true_positive", "Low", "disagrees"),
        ("true_positive", "Informational", "disagrees"),
        ("false_positive", "Critical", "disagrees"),
        ("false_positive", "High", "disagrees"),
        ("false_positive", "Medium", "neither"),
        ("false_positive", "Low", "agrees"),
        ("false_positive", "Informational", "agrees"),
    ],
)
def test_each_severity_agrees_disagrees_or_counts_neither_way(verdict, severity, outcome):
    other = "false_positive" if verdict == "true_positive" else "true_positive"
    answer = payload(**{verdict: counts(**{severity: 1}), other: counts()})
    parsed = verdicts.parse_verdicts(answer, ACME, 90)
    # (agreed, compared, neutral): Medium is in neither agreed nor compared, whichever the verdict.
    expected = {"agrees": (1, 1, 0), "disagrees": (0, 1, 0), "neither": (0, 0, 1)}[outcome]
    assert (parsed.agreed, parsed.compared, parsed.neutral) == expected


@pytest.mark.parametrize(
    "overrides",
    [
        {"customer_code": GLOBEX},  # not the customer asked for
        {"customer_code": None},
        {"days": 30},  # not the window asked for
        {"true_positive": counts(Severe=1)},  # a severity CoPilot doesn't have
        {"false_positive": counts(Low=-1)},
        {"reports": "30"},
        {"undecided": True},
        {"verdicts": "maybe"},
        {"capped": "no"},
        {"true_positive": [1, 2]},
    ],
)
def test_an_answer_that_isnt_the_contracts_is_never_shown(overrides):
    response, _ = get(answer=payload(**overrides))
    assert response.status_code == 502 and body_of(response) == {"detail": talon_memory.WRONG_SHAPE, "code": "bad_answer"}


@pytest.mark.parametrize("readable", ["verdict_only", "missing", "denied"])
def test_how_much_of_the_verdict_talon_could_read_is_relayed(readable):
    assert body_of(get(answer=payload(verdicts=readable))[0])["verdicts"] == readable


# ── who ───────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("user", ["ana", "resp", "gus", "demoted", "portal", "sched", "nobody"])
def test_only_an_admin_by_token_and_role(user):
    response, fake = get(user=user)
    assert response.status_code in (401, 403) and fake.requests == []


def test_a_customer_is_matched_as_written_before_talon_is_asked():
    response, fake = get(code="acme")  # not "ACME"
    assert response.status_code == 404 and fake.requests == []


def test_behind_talon_v2():
    response, fake = get(enabled=False)
    assert response.status_code == 404 and fake.requests == []


# ── talon-analyst's refusals ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "answer, status, detail, code",
    [
        (httpx.Response(404, json={"detail": "Not Found"}), 404, verdicts.OLD_TALON, "unsupported"),
        (httpx.Response(503, json={"detail": "CoPilot reads are not configured"}), 503, verdicts.NO_READS, "unavailable"),
        (httpx.Response(502, json={"detail": "verdict context read failed"}), 502, verdicts.READ_FAILED, "unavailable"),
        (httpx.Response(401, json={"detail": "x"}), 502, talon_memory.KEY_REFUSED, "unavailable"),
        (httpx.Response(400, json={"detail": "invalid customer_code"}), 400, verdicts.REFUSED_CODE, "invalid"),
        (httpx.Response(500, text="Traceback secret"), 502, talon_memory.FAILED, "unavailable"),
        (httpx.ConnectError("refused: secret-host"), 502, verdicts.UNREACHABLE, "unavailable"),
    ],
)
def test_talons_refusals_are_fixed_texts(answer, status, detail, code):
    response, _ = get(answer=answer)
    assert response.status_code == status and body_of(response) == {"detail": detail, "code": code}
    assert "secret" not in response.text
