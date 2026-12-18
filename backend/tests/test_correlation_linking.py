"""Repeat groups, typed links and bounded incident assembly (no I/O)."""

from datetime import timedelta

from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.extract import extract
from app.correlation.domain.groups import group_repeats
from app.correlation.domain.identity import IdentityBuilder
from app.correlation.domain.linking import Link
from app.correlation.domain.linking import LinkPolicy
from app.correlation.domain.linking import LinkType
from app.correlation.domain.linking import assemble
from app.correlation.domain.linking import campaign_links
from app.correlation.domain.linking import co_occurrence_links
from app.correlation.domain.linking import strong_links
from tests.correlation_fixtures import POWERSHELL_SHA256
from tests.correlation_fixtures import acronis_incident_event
from tests.correlation_support import alert
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


class Quiet:
    """A noise model that calls nothing background and every indicator rare."""

    def is_noisy(self, group):
        return False

    def hash_is_common(self, customer_code, digest):
        return False

    def indicator_is_rare(self, customer_code, indicator):
        return True


class Loud(Quiet):
    def is_noisy(self, group):
        return True


def guid(n: int) -> str:
    return f"{{{n:08d}-2222-3333-4444-555555555555}}"


def groups_of(*facts, identities=None, is_noisy=None):
    return group_repeats([extract(f) for f in facts], identities or {}, is_noisy=is_noisy)


def kinds(links):
    return sorted((lk.type, lk.a, lk.b) for lk in links)


def test_repeats_group_until_the_gap_or_the_span_closes():
    burst = [alert(wazuh_event(), title="A", when=at(minutes=m)) for m in (0, 30, 120)]
    later = alert(wazuh_event(), title="A", when=at(hours=11))  # 9h after the last one: past the 8h gap
    assert [len(g.alerts) for g in groups_of(*burst, later)] == [3, 1]
    steady = [alert(wazuh_event(), title="A", when=at(hours=h)) for h in (0, 7, 14, 21, 28)]  # never an 8h gap, but 28h > 24h
    assert [len(g.alerts) for g in groups_of(*steady)] == [4, 1]


def test_a_different_actor_is_a_different_group():
    by = lambda image: alert(wazuh_event(data_win_eventdata_sourceImage=image), title="A")  # noqa: E731
    groups = groups_of(by("C:\\Program Files\\Sophos\\x.exe"), by("C:\\Users\\Public\\evil.exe"))
    assert len(groups) == 2


def test_background_signatures_fold_with_the_long_window():
    spread = [alert(wazuh_event(), title="A", when=at(hours=h)) for h in (0, 6, 12, 40)]
    assert len(groups_of(*spread)) == 2  # 28h of silence closes the regular group
    assert len(groups_of(*spread, is_noisy=lambda *signature: True)) == 1


def test_lineage_links_a_parent_and_child_but_not_siblings_or_a_continuation():
    parent = alert(wazuh_event(data_win_eventdata_processGuid=guid(1)), title="A", when=at())
    child = alert(
        wazuh_event(data_win_eventdata_processGuid=guid(2), data_win_eventdata_parentProcessGuid=guid(1)),
        title="B",
        when=at(minutes=5),
    )
    sibling_1 = alert(
        wazuh_event(data_win_eventdata_processGuid=guid(3), data_win_eventdata_parentProcessGuid=guid(9)),
        title="C",
        when=at(minutes=6),
    )
    sibling_2 = alert(
        wazuh_event(data_win_eventdata_processGuid=guid(4), data_win_eventdata_parentProcessGuid=guid(9)),
        title="D",
        when=at(minutes=7),
    )
    later_same = alert(wazuh_event(data_win_eventdata_processGuid=guid(1)), title="A", when=at(hours=30))
    groups = groups_of(parent, child, sibling_1, sibling_2, later_same)
    group_of = {g.alerts[0].facts.alert_id: g.id for g in groups}

    def pair(x, y):
        return tuple(sorted((group_of[x.alert_id], group_of[y.alert_id])))

    links = {(lk.a, lk.b) for lk in strong_links(groups, Quiet()) if lk.type is LinkType.PROCESS_LINEAGE}
    assert pair(parent, child) in links
    assert pair(sibling_1, sibling_2) not in links  # sharing a parent is not lineage
    assert pair(parent, later_same) not in links  # the same detection on the same process again


def test_a_logon_session_links_different_detections():
    session = {"data_win_eventdata_subjectLogonId": "0x5a5a5a"}
    groups = groups_of(alert(wazuh_event(**session), title="A"), alert(wazuh_event(**session), title="B", when=at(hours=5)))
    assert [lk.type for lk in strong_links(groups, Quiet())] == [LinkType.LOGON_SESSION]


def test_co_occurrence_needs_the_window_and_is_never_drawn_from_background():
    near = groups_of(alert(wazuh_event(), title="A"), alert(wazuh_event(), title="B", when=at(minutes=30)))
    assert [lk.type for lk in co_occurrence_links(near, Quiet(), LinkPolicy())] == [LinkType.ASSET_WINDOW]
    assert co_occurrence_links(near, Loud(), LinkPolicy()) == []
    far = groups_of(alert(wazuh_event(), title="A"), alert(wazuh_event(), title="B", when=at(hours=2)))
    assert co_occurrence_links(far, Quiet(), LinkPolicy()) == []


def test_an_edr_and_wazuh_on_one_asset_are_cross_source():
    b = IdentityBuilder()
    b.device(source="wazuh", hosts=["WS-01"], edr_ids=["wazuh:017"])
    b.device(source="sophos", hosts=["WS-01"], edr_ids=["sophos:abc"])
    sophos = AlertFacts(
        99,
        "acme",
        "SOPHOS THREAT",
        at(minutes=20),
        {"sophos_endpoint_name": "WS-01", "sophos_endpoint_id": "abc", "event_type": "Event::Endpoint::CoreDetection"},
    )
    groups = groups_of(alert(wazuh_event(), title="A"), sophos, identities={"acme": b.build()})
    assert {g.subject for g in groups} == {"host:ws-01"}
    assert [lk.type for lk in co_occurrence_links(groups, Quiet(), LinkPolicy())] == [LinkType.CROSS_SOURCE]


def test_acronis_and_sysmon_seeing_one_file_on_one_asset_are_linked_and_cross_source():
    sysmon = alert(wazuh_event(data_win_eventdata_hashes=f"SHA256={POWERSHELL_SHA256.upper()}"), title="A")
    acronis = AlertFacts(
        99,
        "acme",
        "Acronis EDR: new incident #103 [HIGH] MALICIOUS on WS-01",
        at(minutes=20),
        acronis_incident_event(),
        asset_name="WS-01",
    )

    groups = groups_of(sysmon, acronis)

    assert {g.subject for g in groups} == {"host:ws-01"}
    assert [lk.type for lk in strong_links(groups, Quiet())] == [LinkType.SHARED_FILE]
    assert [lk.type for lk in co_occurrence_links(groups, Quiet(), LinkPolicy())] == [LinkType.CROSS_SOURCE]


def test_one_signature_on_several_assets_is_a_campaign():
    hosts = [alert(wazuh_event(host=h, agent_id=str(i)), title="X", when=at(hours=i)) for i, h in enumerate(("WS-A", "WS-B", "WS-C"))]
    groups = groups_of(*hosts)
    links = campaign_links(groups, Quiet(), LinkPolicy())
    assert {lk.type for lk in links} == {LinkType.CAMPAIGN}
    assert len({g for lk in links for g in (lk.a, lk.b)}) == 3
    assert campaign_links(groups, Loud(), LinkPolicy()) == []


def test_assembly_refuses_a_link_that_would_stretch_an_incident_past_its_cap():
    groups = groups_of(alert(wazuh_event(), title="A"), alert(wazuh_event(), title="B", when=at(hours=30)))
    a, b = groups[0].id, groups[1].id
    medium = Link(a, b, LinkType.ASSET_WINDOW, "host:ws-01", at(hours=30))
    incidents, refused = assemble(groups, [medium], LinkPolicy())
    assert len(incidents) == 2 and refused == [medium]
    strong = Link(a, b, LinkType.LOGON_SESSION, "0x5a5a5a", at(hours=30))  # 30h is inside the 72h strong cap
    incidents, refused = assemble(groups, [strong], LinkPolicy())
    assert len(incidents) == 1 and refused == []


def test_one_account_on_two_hosts_is_reported_but_joins_only_when_asked():
    user = {"data_win_eventdata_user": "CORP\\jdoe"}
    groups = groups_of(
        alert(wazuh_event(host="WS-A", agent_id="1", **user), title="A"),
        alert(wazuh_event(host="WS-B", agent_id="2", **user), title="B", when=at(minutes=20)),
    )
    links = co_occurrence_links(groups, Quiet(), LinkPolicy())
    assert [lk.type for lk in links] == [LinkType.USER_WINDOW]
    assert len(assemble(groups, links, LinkPolicy())[0]) == 2
    assert len(assemble(groups, links, LinkPolicy(join_weak=True))[0]) == 1


def test_shared_accounts_relate_nothing():
    admin = {"data_win_eventdata_user": "CORP\\Administrator"}
    groups = groups_of(
        alert(wazuh_event(host="WS-A", agent_id="1", **admin), title="A"),
        alert(wazuh_event(host="WS-B", agent_id="2", **admin), title="B", when=at(minutes=20)),
    )
    assert co_occurrence_links(groups, Quiet(), LinkPolicy()) == []


def test_customers_never_link():
    a = alert(wazuh_event(data_win_eventdata_subjectLogonId="0x5a5a5a"), title="A", customer="acme")
    b = alert(wazuh_event(data_win_eventdata_subjectLogonId="0x5a5a5a"), title="B", customer="globex", when=at(minutes=1))
    groups = groups_of(a, b)
    assert strong_links(groups, Quiet()) == [] and co_occurrence_links(groups, Quiet(), LinkPolicy()) == []
    assert timedelta(0) <= groups[1].first_seen - groups[0].first_seen
