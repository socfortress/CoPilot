"""How what external scans found is put in order (#1468): ``utils/fixes.py``, without a database.

Pinned here:
- where each row starts, and what that goes by. A score of exactly 10 % or 1 % counts, and what attackers are known to exploit
  starts at P1 whatever its score;
- the criticality of what a row is on moves it a step at most, and nothing is lowered while anything it is on hasn't been
  assessed;
- one thing to fix is one row: on one server, or one certificate wherever it shows. All that is Windows' own on a server is one;
- a search for a server that is only suggested finds a row while none counts there: it names no others;
- the order within a priority, and that what people made of an address or a name moves nothing.
"""

from typing import Any
from typing import List
from typing import Optional
from typing import get_args

import pytest

from app.attack_surface.schema.inventory import TriageStatus
from app.attack_surface.services.exposure import RULES
from app.attack_surface.services.exposure import SEVERITIES
from app.attack_surface.services.port_software import RATINGS
from app.attack_surface.utils import fixes
from app.attack_surface.utils.fixes import Fix
from app.attack_surface.utils.fixes import Place
from app.attack_surface.utils.fixes import Software

HERE, THERE, SHA = "192.0.2.10", "192.0.2.20", "ab" * 32
LEVELS = (None, "Low", "Medium", "High", "Critical")


def place(finding_id: int, asset: str = HERE, **more: Any) -> Place:
    row = {"customer_code": "ACME", "rule": "exposed_rdp", "severity": "high", "service_id": finding_id, "port": 3389}
    said = {"address": None, "certificate": None, "criticality": None, "triage": "untriaged"}
    return Place(finding_id=finding_id, asset=asset, **{**row, **said, **more})


def software(software_id: int, severity: str = "high", epss: Optional[float] = None, **more: Any) -> Software:
    row = {"customer_code": "ACME", "agent_row_id": 1, "name": "NGINX", "weight": None}
    return Software(id=software_id, severity=severity, epss=epss, **{**row, **more})


def exposed(*places: Place, agents: Any = None, levels: Any = None) -> List[Fix]:
    return fixes.exposures(places, agents or {}, levels or {})


# --- where a row starts ---------------------------------------------------------------------------------


def test_an_exposure_starts_by_its_severity():
    starts = {severity: exposed(place(1, severity=severity))[0].priority for severity in SEVERITIES}
    assert starts == {"critical": "P1", "high": "P2", "medium": "P3", "low": "P4", "informational": "P5"}


@pytest.mark.parametrize(
    "epss, expected",
    [
        (None, ("P2", "P3", "P4", "P5", "P5")),
        (0.0, ("P2", "P3", "P4", "P5", "P5")),
        (0.00999, ("P2", "P3", "P4", "P5", "P5")),
        (0.01, ("P2", "P2", "P2", "P2", "P2")),
        (0.09999, ("P2", "P2", "P2", "P2", "P2")),
        (0.1, ("P1", "P1", "P1", "P1", "P1")),
        (1.0, ("P1", "P1", "P1", "P1", "P1")),
    ],
)
def test_vulnerable_software_starts_by_its_score_or_its_severity(epss, expected):
    rows = fixes.vulnerable([software(at, severity, epss) for at, severity in enumerate(RATINGS)], {})
    assert tuple(row.priority for row in rows) == expected
    # A score that starts it as high as the severity says more: it is what is said.
    scored = epss is not None and epss >= 0.01
    assert [row.basis for row in rows] == ["epss" if scored else "severity"] * len(RATINGS)


def test_a_critical_vulnerability_with_no_chance_of_being_exploited_isn_t_p1():
    (row,) = fixes.vulnerable([software(1, "critical", 0.0004)], {})
    assert (row.priority, row.basis, row.change) == ("P2", "severity", None)


@pytest.mark.parametrize("severity", RATINGS)
@pytest.mark.parametrize("epss", [None, 0.0004, 0.05, 0.9])
def test_what_attackers_are_known_to_exploit_starts_at_p1(severity, epss):
    """However severe it is, and however likely. A server that is Low still lowers it."""
    on_each = [software(at, severity, epss, kev=True, agent_row_id=at) for at in range(len(LEVELS))]
    rows = fixes.vulnerable(on_each, dict(enumerate(LEVELS)))
    assert {(row.start, row.basis, row.epss) for row in rows} == {(1, "kev", epss)}
    assert [(row.priority, row.change) for row in rows] == [("P1", None), ("P2", "lowered"), *[("P1", None)] * 3]


# --- how critical what it is on is ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "severity, moved",
    [
        ("critical", ("P1", "P2", "P1", "P1", "P1")),
        ("high", ("P2", "P3", "P2", "P2", "P1")),
        ("medium", ("P3", "P4", "P3", "P3", "P2")),
        ("low", ("P4", "P5", "P4", "P4", "P3")),
        ("informational", ("P5", "P5", "P5", "P5", "P4")),
    ],
)
def test_its_criticality_moves_it_a_step_at_most(severity, moved):
    start = moved[0]
    for level, expected in zip(LEVELS, moved):
        (of_agent,) = exposed(place(1, severity=severity), agents={1: [7]}, levels={7: level})
        (of_address,) = exposed(place(1, severity=severity, criticality=level))
        assert of_agent.priority == of_address.priority == expected
        assert of_agent.change == {True: None, False: "raised" if expected < start else "lowered"}[expected == start]


@pytest.mark.parametrize(
    "agent, assets, expected",
    [
        # The most critical decides, whatever has it.
        ("Critical", ["Low"], "P1"),
        ("Low", ["Critical"], "P1"),
        (None, ["Critical"], "P1"),
        ("Low", [None, "Critical"], "P1"),
        # Lowered only when nobody has said more of anything.
        ("Low", [None], "P3"),
        ("Low", ["Low"], "P3"),
        ("Low", ["Medium"], "P2"),
        # An agent that nobody has assessed can be anything, whatever they said of its address.
        (None, ["Low"], "P2"),
        (None, [None], "P2"),
    ],
)
def test_the_most_critical_counts(agent, assets, expected):
    """The agent's level, and those that people gave the addresses and names it answers at."""
    places = [place(at, f"192.0.2.{at}", criticality=level) for at, level in enumerate(assets)]
    (exposure,) = exposed(*places, agents={at: [7] for at in range(len(assets))}, levels={7: agent})
    given = [fixes.criticality_weight(level) for level in assets if level]
    (vulnerable,) = fixes.vulnerable([software(1, epss=0.05, agent_row_id=7, weight=max(given, default=None))], {7: agent})
    assert (exposure.priority, vulnerable.priority) == (expected, expected)


def test_an_address_without_an_agent_isn_t_lowered_for_another_s_level():
    """The certificate is on a Low server, and on one that nobody knows."""
    both = [place(1, HERE, rule="certificate_weak", certificate=SHA), place(2, THERE, rule="certificate_weak", certificate=SHA)]
    (row,) = exposed(*both, agents={1: [7]}, levels={7: "Low"})
    assert (row.priority, row.change, row.agents) == ("P2", None, (7,))
    (row,) = exposed(both[0], both[1]._replace(criticality="Low"), agents={1: [7]}, levels={7: "Low"})
    assert (row.priority, row.change) == ("P3", "lowered")


# --- one row for one thing --------------------------------------------------------------------------------


def grouped(rows: List[Fix]) -> List[List[int]]:
    return sorted(sorted(one.finding_id for one in row.places) for row in rows)


def test_an_exposure_of_one_server_is_one_row():
    """At its address, at its other one, and for its names."""
    at_all = [place(1), place(2, "2001:db8::10"), place(3, "www.example.com", address=THERE), place(4, "shop.example.com")]
    (row,) = exposed(*at_all, agents={1: [7], 2: [7], 3: [7], 4: [7]})
    assert (row.kind, row.id, row.name, len(row.places), row.agents) == ("exposure", 1, "exposed_rdp", 4, (7,))
    # Another rule is another thing to do, and another customer's is another row whatever is the same.
    others = [place(5, rule="weak_tls"), place(6, customer_code="GLOBEX")]
    assert grouped(exposed(*at_all, *others, agents={1: [7], 2: [7], 3: [7], 4: [7], 5: [7]})) == [[1, 2, 3, 4], [5], [6]]


def test_without_an_agent_the_server_is_its_address():
    """That of a name is where it leads. A name that leads nowhere is by itself."""
    names = [place(2, "www.example.com", address=HERE), place(3, "shop.example.com", address=THERE), place(4, "old.example.com")]
    assert grouped(exposed(place(1), place(5, port=3390), *names)) == [[1, 2, 5], [3], [4]]


def test_a_port_that_several_agents_answer_on_goes_with_the_first():
    """Those behind a load balancer. All are named."""
    rows = exposed(place(1), place(2, THERE), place(3, "192.0.2.30"), agents={1: [8, 7], 2: [8], 3: [7]})
    assert grouped(rows) == [[1, 3], [2]]
    assert sorted((row.id, row.agents) for row in rows) == [(1, (7, 8)), (2, (8,))]


def test_a_certificate_is_one_row_wherever_it_shows():
    names = ("www.example.com", "mail.example.com")
    shown = [place(at, name, rule="certificate_expired", certificate=SHA) for at, name in enumerate(names, 1)]
    other = place(3, "www.example.com", rule="certificate_expired", certificate="cd" * 32)
    rows = exposed(*shown, other, agents={1: [7], 2: [8]})
    assert grouped(rows) == [[1, 2], [3]]
    assert {row.agents for row in rows} == {(7, 8), ()}


def test_the_rules_about_a_certificate():
    about = {rule for rule, entry in RULES.items() if entry.of_certificate}
    assert about == {"certificate_expired", "certificate_expiring", "certificate_self_signed", "certificate_weak"}


def test_a_row_is_as_severe_as_the_worst_in_it():
    """A guess from a port's number is a severity lower than what the scan recognised."""
    (row,) = exposed(place(2, severity="medium"), place(3, "2001:db8::10", severity="high"), agents={2: [7], 3: [7]})
    assert (row.severity, row.priority, row.id) == ("high", "P2", 2)


def test_what_is_windows_own_on_a_server_is_one_row():
    """One update fixes it. So it is as bad as the worst of it, and as likely to be exploited as the likeliest."""
    parts = [
        software(5, "critical", 0.002, name="IIS", windows=True, weight=2, hit=False),
        software(3, "medium", 0.2, name="HTTP.sys", windows=True, weight=None, hit=True),
        software(4, "low", None, name="Remote Desktop", windows=True, weight=4, hit=False),
    ]
    beside = [software(6, name="Exchange"), software(7, name="IIS", windows=True, agent_row_id=2), software(8, name="Shop")]
    rows = {row.id: row for row in fixes.vulnerable([*parts, *beside], {1: "Low"})}
    assert {row_id: row.software for row_id, row in rows.items()} == {3: (3, 4, 5), 6: (6,), 7: (7,), 8: (8,)}
    windows = rows[3]
    assert (windows.severity, windows.epss, windows.basis, windows.start) == ("critical", 0.2, "epss", 1)
    # One of its ports is at an address that people call Critical.
    assert (windows.weight, windows.agents, windows.hit) == (4, (1,), True)
    # Without any score and without a level of any address.
    (row,) = fixes.vulnerable([one._replace(epss=None, weight=None, hit=False) for one in parts], {1: "Low"})
    assert (row.epss, row.basis, row.start, row.priority, row.hit) == (None, "severity", 2, "P3", False)
    # Attackers are known to exploit one part of it.
    (row,) = fixes.vulnerable([one._replace(kev=one.id == 4) for one in parts], {})
    assert (row.id, row.epss, row.basis, row.start) == (3, 0.2, "kev", 1)


def test_the_worst_of_several_is_in_the_order_that_wazuh_rates_by():
    for at, worst in enumerate(RATINGS):
        (row,) = fixes.vulnerable([software(n, rating, windows=True) for n, rating in enumerate(reversed(RATINGS[at:]))], {})
        assert row.severity == worst


# --- what the filters ask for -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "hits, agents, expected",
    [
        ([(True, False), (False, False)], {1: [7]}, True),
        ([(False, False), (False, False)], {1: [7]}, False),
        # An agent that is only suggested: the row names it while no other counts on any of its ports.
        ([(False, True), (False, False)], {}, True),
        ([(False, True), (False, False)], {0: [7], 1: [7]}, False),
        ([(True, True), (False, False)], {0: [7], 1: [7]}, True),
    ],
)
def test_a_row_is_asked_for_when_one_of_its_ports_is(hits, agents, expected):
    both = [place(at, certificate=SHA, hit=hit, maybe=maybe) for at, (hit, maybe) in enumerate(hits)]
    (row,) = exposed(*both, agents=agents)
    assert row.hit is expected


# --- the order --------------------------------------------------------------------------------------------


def test_the_most_urgent_first():
    """Every pair next to each other differs in the one thing its line says."""
    levels = {1: None, 2: "High", 3: "Critical", 4: "Low"}
    rows = [
        # P1
        place(6, "192.0.2.6", severity="critical"),
        software(62, "medium", 0.3, kev=True, agent_row_id=1),  # known to be exploited, which isn't an exposure
        software(63, "low", 0.02, kev=True, agent_row_id=3),  # as is this, which is less likely to be again
        software(64, "critical", 0.02, kev=True, agent_row_id=2),  # not on a Critical server, but on one that is High
        software(65, "high", 0.02, kev=True, agent_row_id=2),  # and not as bad
        software(66, "critical", None, kev=True, agent_row_id=3),  # nor is it known how likely this is
        software(12, "high", 0.9, agent_row_id=1),  # the likeliest to be exploited of what isn't known to be
        software(13, "high", 0.4, agent_row_id=3),  # as likely as the next, on a Critical server
        software(14, "critical", 0.4, agent_row_id=2),  # on one that is only High
        software(19, "high", 0.4, agent_row_id=2),  # and not as bad
        software(11, "critical", 0.2, agent_row_id=3),  # less likely
        place(1, severity="high", customer_code="ACME", criticality="Critical"),  # started at P2
        software(15, "medium", 0.09, agent_row_id=3),  # which isn't an exposure
        software(16, "critical", 0.002, agent_row_id=3),  # and isn't likely to be exploited
        software(17, "critical", None, agent_row_id=3),  # nor is it known whether this is
        # P2
        software(67, "low", 0.001, kev=True, agent_row_id=4),  # started at P1, on a Low server
        software(21, "low", 0.5, agent_row_id=4),  # as did this, which isn't known to be exploited
        place(2, "192.0.2.2", severity="high"),
        software(24, "high", 0.011),
        software(22, "low", 0.011),  # as likely, and not as bad
        software(23, "critical", 0.002, agent_row_id=2),  # which isn't likely to be exploited, for all that its server is High
        software(25, "critical", 0.009, agent_row_id=1),  # and is on one that nobody assessed, which counts more than its score
        # P3
        place(3, "192.0.2.3", severity="medium"),
        software(32, "high", 0.001),
        software(31, "high", None),
        # P4 and P5
        place(4, "192.0.2.4", severity="low"),
        software(41, "medium", 0.001),
        software(51, "unrated", None),
    ]
    places, installed = ([row for row in rows if isinstance(row, kind)] for kind in (Place, Software))
    found = [*exposed(*reversed(places)), *fixes.vulnerable(reversed(installed), levels)]
    ordered, counts = fixes.ranked(found)
    assert [row.id for row in ordered] == [getattr(row, "finding_id", None) or row.id for row in rows]
    assert counts == {"P1": 15, "P2": 7, "P3": 3, "P4": 2, "P5": 1}


def test_what_people_made_of_an_address_moves_nothing():
    rows = [exposed(place(1, triage=status))[0] for status in get_args(TriageStatus)]
    assert len({(row.priority, row.order) for row in rows}) == 1


def test_the_order_never_depends_on_how_it_was_read():
    same = [software(3), software(1), software(2, customer_code="GLOBEX"), software(4, name="Apache")]
    ways = [same, same[::-1], same[1:] + same[:1]]
    assert {tuple(row.id for row in fixes.ranked(fixes.vulnerable(way, {}))[0]) for way in ways} == {(4, 1, 3, 2)}


def test_the_counts_are_what_there_is_to_pick_from():
    rows = fixes.vulnerable([software(1, epss=0.5), software(2, epss=0.05), software(3, epss=0.05)], {})
    picked, counts = fixes.ranked(rows, ["P2", "P5"])
    assert ([row.id for row in picked], counts) == ([2, 3], {"P1": 1, "P2": 2, "P3": 0, "P4": 0, "P5": 0})
