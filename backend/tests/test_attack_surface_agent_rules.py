"""Which agent answers on a port (#1468): the rules by themselves, on made-up agents and ports. No database."""

from datetime import datetime
from datetime import timedelta

import pytest

from app.attack_surface.utils import host_names
from app.attack_surface.utils.agent_matching import ADDRESS
from app.attack_surface.utils.agent_matching import BANNER
from app.attack_surface.utils.agent_matching import CONNECTS_FROM
from app.attack_surface.utils.agent_matching import HOST_NAME
from app.attack_surface.utils.agent_matching import MANUAL
from app.attack_surface.utils.agent_matching import MATCHED
from app.attack_surface.utils.agent_matching import MAX_SUGGESTED
from app.attack_surface.utils.agent_matching import SAME_ADDRESS
from app.attack_surface.utils.agent_matching import SUGGESTED
from app.attack_surface.utils.agent_matching import Agent
from app.attack_surface.utils.agent_matching import Agents
from app.attack_surface.utils.agent_matching import Held
from app.attack_surface.utils.agent_matching import OpenPort
from app.attack_surface.utils.agent_matching import Said
from app.attack_surface.utils.agent_matching import match_address
from app.attack_surface.utils.agent_matching import match_name

NOW = datetime(2026, 12, 21, 3)
DAY = timedelta(days=1)
HERE, ELSEWHERE = "203.0.113.10", "203.0.113.11"
HTTPS, RDP, SSH = ("tcp", 443), ("tcp", 3389), ("tcp", 22)


def agent(row_id, label=None, machine=None, card=None, listens=None, connects=None, last_seen=NOW):
    """``card``: an address on its network card, ``()`` when it has others only, None when Wazuh lists none."""
    cards = None if card is None else frozenset([card] if card else [])
    connects = {connects: "velociraptor"} if connects else {}
    listens = None if listens is None else {port: process for port, process in listens.items()}
    return Agent(row_id, last_seen, host_names.parse(label), host_names.parse(machine), cards, connects, listens)


def port(number=HTTPS, name=None, source=host_names.NTLM, seen=NOW):
    return OpenPort(number, seen, name, source if name else None)


def held(row_id, method=ADDRESS, state=MATCHED, days=0, **evidence):
    return Held(row_id, state, method, evidence or {"address": HERE}, NOW - days * DAY)


def look(ports, agents, said=(), before=(), clients_read=True):
    """``{port: [(agent, state, method)]}``. ``before``: what was stored of the first port."""
    found = matches(ports, agents, said, before, clients_read)
    return {number: [(match.agent_row_id, match.state, match.method) for match in each] for number, each in found.items()}


def matches(ports, agents, said=(), before=(), clients_read=True):
    ports = ports if isinstance(ports, list) else [ports]
    return match_address(HERE, ports, Agents(agents, clients_read), said, {ports[0].port: before}, NOW)


def one(ports, agents, **more):
    """What a look says of its only port."""
    [found] = look(ports, agents, **more).values()
    return found


def evidence(ports, agents, **more):
    [[match]] = matches(ports, agents, **more).values()
    return match.evidence


# --- what counts by itself ----------------------------------------------------------------------------


def test_the_one_with_the_address_on_a_network_card():
    web = agent(1, "web01", card=HERE, listens={HTTPS: "nginx"})
    others = [agent(2, "web02", card=()), agent(3, "web03")]
    assert one(port(), [web, *others]) == [(1, MATCHED, ADDRESS)]
    assert evidence(port(), [web]) == {"address": HERE, "listening": True, "process": "nginx"}
    # Another machine may be behind it, or a container: it counts, and the evidence says so.
    assert evidence(port(), [agent(1, card=HERE, listens={SSH: "sshd"})]) == {"address": HERE, "listening": False}
    # Nothing is known of its ports, or of the process.
    assert evidence(port(), [agent(1, card=HERE)]) == {"address": HERE}
    assert evidence(port(), [agent(1, card=HERE, listens={HTTPS: ""})]) == {"address": HERE, "listening": True}


def test_the_one_whose_name_the_port_gives():
    behind = agent(1, "srv01", "srv01.corp.example", card=())
    assert one(port(RDP, "SRV01.corp.example"), [behind, agent(2, "srv02")]) == [(1, MATCHED, HOST_NAME)]
    assert evidence(port(RDP, "SRV01.corp.example"), [behind]) == {"name": "SRV01.corp.example", "source": "ntlm"}


def test_the_computer_s_own_name_and_not_what_wazuh_calls_it():
    renamed = agent(1, "acme-dc-primary", "dc01.corp.example")
    assert evidence(port(RDP, "DC01"), [renamed]) == {"name": "DC01", "source": "ntlm", "inventory_name": "dc01.corp.example"}
    # Another computer has that label.
    assert one(port(RDP, "acme-dc-primary"), [renamed]) == []
    assert one(port(RDP, "acme-dc-primary"), [agent(1, "acme-dc-primary")]) == [(1, MATCHED, HOST_NAME)]


def test_a_name_beats_an_address():
    gateway, server = agent(1, "gw", card=HERE, listens={SSH: "sshd"}), agent(2, "srv01", card=())
    # RDP is passed on to srv01, which says so. SSH is the gateway's own.
    found = look([port(RDP, "SRV01"), port(SSH)], [gateway, server])
    assert found == {RDP: [(2, MATCHED, HOST_NAME)], SSH: [(1, MATCHED, ADDRESS)]}


def test_the_name_of_a_computer_without_an_agent():
    gateway = agent(1, "gw", card=HERE, listens={RDP: ""})
    [match] = matches(port(RDP, "SRV09"), [gateway, agent(2, "srv02", connects=HERE, listens={RDP: ""})])[RDP]
    assert (match.agent_row_id, match.state, match.evidence["other_name"]) == (1, SUGGESTED, "SRV09")


def test_a_name_and_an_address_tell_more_together():
    same = [agent(1, "srv01"), agent(2, "srv01", card=HERE, listens={RDP: "svchost.exe"}), agent(3, "srv01", card=())]
    assert one(port(RDP, "SRV01"), same) == [(2, MATCHED, HOST_NAME)]
    assert evidence(port(RDP, "SRV01"), same) == {
        "name": "SRV01",
        "source": "ntlm",
        "address": HERE,
        "listening": True,
        "process": "svchost.exe",
    }


def test_a_name_that_may_have_lost_its_end_isn_t_enough():
    cut, longer = port(RDP, "ACME-FILESERVER"), agent(1, "acme-fileserver-02")
    # That is all Windows shows of the agent's name, and it can be another computer's whole one.
    assert one(cut, [longer]) == [(1, SUGGESTED, HOST_NAME)]
    assert evidence(cut, [longer]) == {"name": "ACME-FILESERVER", "source": "ntlm", "cut": True}
    # Wazuh's inventory doesn't have more of a Windows computer's name either.
    whole, listed = port(RDP, "acme-fileserver-02.corp.example"), agent(1, "frontdesk", "ACME-FILESERVER")
    assert one(whole, [listed]) == [(1, SUGGESTED, HOST_NAME)]
    assert evidence(whole, [listed]) == {"name": whole.name, "source": "ntlm", "inventory_name": "acme-fileserver", "cut": True}


def test_what_makes_up_for_the_end_of_a_name():
    cut, whole = port(RDP, "ACME-FILESERVER"), port(RDP, "acme-fileserver-02.corp.example")
    # What Wazuh calls the agent has all of it.
    called = agent(1, "ACME-FILESERVER-02", "ACME-FILESERVER")
    assert one(whole, [called]) == one(cut, [called]) == [(1, MATCHED, HOST_NAME)]
    assert evidence(whole, [called]) == {"name": whole.name, "source": "ntlm"}
    # So does the address, and that the agent counted before.
    here = agent(1, "acme-fileserver-02", card=HERE)
    assert one(cut, [here]) == [(1, MATCHED, HOST_NAME)]
    assert evidence(cut, [here]) == {"name": cut.name, "source": "ntlm", "address": HERE}
    longer = agent(1, "acme-fileserver-02")
    assert one(cut, [longer], before=[held(1, HOST_NAME)]) == [(1, MATCHED, HOST_NAME)]
    # An agent with the whole name is the one, whatever another's begins with.
    assert one(cut, [longer, agent(2, "acme-fileserver")]) == [(2, MATCHED, HOST_NAME)]
    assert one(whole, [longer, agent(2, "acme-fileserver")]) == [(1, MATCHED, HOST_NAME)]


def test_several_that_fit_are_all_suggested():
    both = [agent(1, "lb01", card=HERE), agent(2, "lb02", card=HERE)]
    assert one(port(), both) == [(1, SUGGESTED, ADDRESS), (2, SUGGESTED, ADDRESS)]
    named = [agent(1, "srv01.corp.example"), agent(2, "srv01.lab.example")]
    assert one(port(RDP, "SRV01"), named) == [(1, SUGGESTED, HOST_NAME), (2, SUGGESTED, HOST_NAME)]
    assert one(port(RDP, "SRV01.lab.example"), named) == [(2, MATCHED, HOST_NAME)]
    # The one that counted before goes on counting.
    assert one(port(), both, before=[held(2)]) == [(2, MATCHED, ADDRESS), (1, SUGGESTED, ADDRESS)]
    assert one(port(), both, before=[held(1, state=SUGGESTED), held(2, state=SUGGESTED)]) == [
        (1, SUGGESTED, ADDRESS),
        (2, SUGGESTED, ADDRESS),
    ]
    # It was a person who said so, and they took it back.
    assert one(port(), both, before=[held(2, MANUAL)]) == [(1, SUGGESTED, ADDRESS), (2, SUGGESTED, ADDRESS)]


@pytest.mark.parametrize("behind, counts", [(2, True), (2.1, False)])
def test_an_agent_has_to_be_alive_when_the_port_is(behind, counts):
    seen = NOW - 5 * DAY
    web = agent(1, card=HERE, last_seen=seen - behind * DAY)
    assert one(port(seen=seen), [web]) == ([(1, MATCHED, ADDRESS)] if counts else [])


def test_a_computer_that_gives_its_name_is_there_though_its_agent_is_silent():
    assert one(port(RDP, "SRV01"), [agent(1, "srv01", last_seen=NOW - 20 * DAY)]) == [(1, MATCHED, HOST_NAME)]
    # For three weeks. One that counted is a suggestion after that.
    long_gone = agent(1, "srv01", last_seen=NOW - 22 * DAY)
    assert one(port(RDP, "SRV01"), [long_gone]) == []
    assert one(port(RDP, "SRV01"), [long_gone], before=[held(1, HOST_NAME, days=1)]) == [(1, SUGGESTED, HOST_NAME)]


def test_computers_of_the_same_name_at_two_sites():
    def sites(silent_for, **more):
        """The agent of the second one stopped so many days ago."""
        return [agent(1, "a-dc01", "DC01"), agent(2, "b-dc01", "DC01", last_seen=NOW - silent_for * DAY, **more)]

    either = [(1, SUGGESTED, HOST_NAME), (2, SUGGESTED, HOST_NAME)]
    dc01 = port(RDP, "dc01.b.example")
    assert one(dc01, sites(0)) == either
    # That one agent is silent doesn't make the other one right.
    assert one(dc01, sites(5)) == either
    before = [held(2, HOST_NAME), held(1, HOST_NAME, SUGGESTED)]
    assert one(dc01, sites(5), before=before) == [(2, MATCHED, HOST_NAME), (1, SUGGESTED, HOST_NAME)]
    assert one(dc01, sites(5, card=HERE)) == [(2, MATCHED, HOST_NAME)]
    # Nobody waits for it for ever.
    assert one(dc01, sites(22), before=before) == [(1, MATCHED, HOST_NAME)]


# --- what is only suggested ---------------------------------------------------------------------------


def test_the_only_one_that_connects_from_the_address_and_listens_there():
    web = agent(1, "web01", connects=HERE, listens={HTTPS: "nginx"})
    desk = agent(2, "desk", connects=HERE, listens={SSH: "sshd"})
    far = agent(3, "far", connects=ELSEWHERE, listens={HTTPS: "nginx"})
    unknown = agent(4, "unknown", connects=HERE)
    assert one(port(), [web, desk, far, unknown]) == [(1, SUGGESTED, CONNECTS_FROM)]
    assert evidence(port(), [web]) == {"address": HERE, "listening": True, "process": "nginx", "seen_by": "velociraptor"}
    # Two of them listen there, and nothing says which it is.
    assert one(port(), [web, agent(5, connects=HERE, listens={HTTPS: ""})]) == []


def test_one_that_counts_on_another_port_of_the_address():
    server = agent(1, "srv01", card=(), listens={RDP: "", HTTPS: "nginx"})
    found = look([port(RDP, "SRV01"), port(HTTPS), port(SSH)], [server])
    assert found == {RDP: [(1, MATCHED, HOST_NAME)], HTTPS: [(1, SUGGESTED, SAME_ADDRESS)], SSH: []}
    [match] = matches([port(RDP, "SRV01"), port(HTTPS)], [server])[HTTPS]
    assert match.evidence == {"address": HERE, "listening": True, "process": "nginx", "transport": "tcp", "port": 3389}


def test_one_that_a_greeting_names():
    mail = agent(1, "mail", card=())
    greeting = port(("tcp", 25), "mail.example.com", host_names.BANNER)
    assert one(greeting, [mail]) == [(1, SUGGESTED, BANNER)]
    assert evidence(greeting, [mail]) == {"name": "mail.example.com"}
    assert one(greeting, [mail, agent(2, "mail.example.com")]) == []
    assert one(port(("tcp", 21), "Welcome to FTP", host_names.BANNER), [mail]) == []
    # Whoever wrote the greeting may have meant the service, so the address counts all the same.
    assert one(greeting, [mail, agent(2, "smtp-relay", card=HERE)]) == [(2, MATCHED, ADDRESS)]


def test_the_strongest_reason_is_the_one_given():
    # It connects from the address, counts on another port of it, and the greeting names it.
    server = agent(1, "srv01", connects=HERE, listens={RDP: "", HTTPS: ""})
    found = look([port(RDP, "SRV01"), port(HTTPS, "srv01", host_names.BANNER)], [server])
    assert found[HTTPS] == [(1, SUGGESTED, CONNECTS_FROM)]


def test_a_list_of_suggestions_ends():
    many = [agent(i, card=HERE) for i in range(1, 31)]
    assert one(port(), many) == [(i, SUGGESTED, ADDRESS) for i in range(1, MAX_SUGGESTED + 1)]
    # Whoever counts comes first, wherever it is in the list.
    assert one(port(), many, before=[held(25)])[0] == (25, MATCHED, ADDRESS)


# --- what was found before ----------------------------------------------------------------------------


@pytest.mark.parametrize("days, state", [(0, MATCHED), (20.9, MATCHED), (21, SUGGESTED), (400, SUGGESTED)])
def test_a_silent_agent_keeps_its_match_for_three_weeks(days, state):
    silent = agent(1, "web01", card=HERE, last_seen=NOW - 30 * DAY)
    before = held(1, days=days, address=HERE, process="nginx")
    [[match]] = matches(port(), [silent], before=[before]).values()
    assert (match.state, match.method, match.evidence) == (state, ADDRESS, {"address": HERE, "process": "nginx"})
    assert match.confirmed_at == before.confirmed_at
    # Until another agent has the address.
    assert one(port(), [silent, agent(2, card=HERE)], before=[before]) == [(2, MATCHED, ADDRESS)]
    # Nor does it come back to counting by itself.
    assert one(port(), [silent], before=[before._replace(state=SUGGESTED)]) == [(1, SUGGESTED, ADDRESS)]


def test_an_agent_that_lost_the_address_goes_at_once():
    before = [held(1)]
    assert one(port(), [agent(1, card=())], before=before) == []
    assert one(port(), [agent(1, card=(), last_seen=NOW - 30 * DAY)], before=before) == []
    # Wazuh lists no card of it: nothing says the address went.
    assert one(port(), [agent(1)], before=before) == [(1, MATCHED, ADDRESS)]
    # The port says it is another computer.
    assert one(port(RDP, "SRV09"), [agent(1, "srv01")], before=before) == []


def test_servers_that_answer_in_turn():
    servers = [agent(1, "srv01"), agent(2, "srv02")]
    before = [held(1, HOST_NAME, days=1), held(2, HOST_NAME, days=2)]
    assert one(port(RDP, "SRV01"), servers, before=before) == [(1, MATCHED, HOST_NAME), (2, MATCHED, HOST_NAME)]
    # One that hasn't answered for three weeks isn't there any more.
    before = [held(1, HOST_NAME, days=1), held(2, HOST_NAME, days=21)]
    assert one(port(RDP, "SRV01"), servers, before=before) == [(1, MATCHED, HOST_NAME)]
    assert one(port(RDP, "SRV09"), servers, before=[held(2, HOST_NAME, SUGGESTED)]) == []


def test_a_port_that_gave_a_name_and_doesn_t_tonight():
    gateway, server = agent(1, "gw", card=HERE), agent(2, "srv01", card=())
    # The gateway may only pass it on: what the port said counts.
    before = [held(2, HOST_NAME, name="SRV01", days=3)]
    assert one(port(RDP), [gateway, server], before=before) == [(2, MATCHED, HOST_NAME), (1, SUGGESTED, ADDRESS)]
    # For three weeks.
    before = [held(2, HOST_NAME, name="SRV01", days=21)]
    assert one(port(RDP), [gateway, server], before=before) == [(1, MATCHED, ADDRESS), (2, SUGGESTED, HOST_NAME)]


def test_a_name_of_a_computer_without_an_agent_isn_t_given_every_night_either():
    gateway = agent(1, "gw", card=HERE, listens={SSH: "sshd"})
    passed_on = held(1, ADDRESS, SUGGESTED, days=20, address=HERE, other_name="SRV09")
    [[match]] = matches(port(), [gateway], before=[passed_on]).values()
    assert (match.state, match.confirmed_at) == (SUGGESTED, passed_on.confirmed_at)
    assert match.evidence == {"address": HERE, "listening": False, "other_name": "SRV09"}
    greeting = port(name="Welcome", source=host_names.BANNER)
    assert one(greeting, [gateway], before=[passed_on]) == [(1, SUGGESTED, ADDRESS)]
    # For three weeks, and not once Wazuh has said that it's this one's name.
    assert one(port(), [gateway], before=[passed_on._replace(confirmed_at=NOW - 21 * DAY)]) == [(1, MATCHED, ADDRESS)]
    assert one(port(), [agent(1, "gw", "srv09", card=HERE)], before=[passed_on]) == [(1, MATCHED, ADDRESS)]


def test_a_name_stored_before_copilot_kept_where_it_was_read():
    gateway, mail = agent(1, "gw", card=HERE), OpenPort(HTTPS, NOW, "mail.example.com", None)
    assert one(mail, [gateway]) == [(1, SUGGESTED, ADDRESS)]
    assert evidence(mail, [gateway]) == {"address": HERE, "other_name": "mail.example.com"}
    assert one(mail, [agent(1, "mail", card=HERE)]) == [(1, MATCHED, ADDRESS)]
    assert one(OpenPort(HTTPS, NOW, "Welcome to FTP", None), [gateway]) == [(1, MATCHED, ADDRESS)]
    # The next scan shows that it was a greeting.
    before = [held(1, ADDRESS, SUGGESTED, address=HERE, other_name="mail.example.com")]
    greeting = port(name="mail.example.com", source=host_names.BANNER)
    assert one(greeting, [gateway], before=before) == [(1, MATCHED, ADDRESS)]


def test_a_suggestion_stays_only_while_there_is_a_reason():
    for method in (CONNECTS_FROM, SAME_ADDRESS, BANNER):
        assert one(port(), [agent(1, connects=ELSEWHERE, listens={HTTPS: ""})], before=[held(1, method, SUGGESTED)]) == []


def test_where_agents_connect_from_when_velociraptor_can_t_be_asked():
    web = agent(1, listens={HTTPS: ""})
    said = held(1, CONNECTS_FROM, SUGGESTED, address=HERE, seen_by="velociraptor")
    assert one(port(), [web], before=[said], clients_read=False) == [(1, SUGGESTED, CONNECTS_FROM)]
    assert one(port(), [web], before=[said]) == []
    # What Wazuh says was read all the same.
    assert one(port(), [web], before=[held(1, CONNECTS_FROM, SUGGESTED, seen_by="wazuh")], clients_read=False) == []


def test_an_agent_that_isn_t_the_customer_s_any_more():
    assert one(port(), [], before=[held(1)], said=[Said(1, None, True, "ana", NOW)]) == []


# --- what people say ----------------------------------------------------------------------------------


def says(row_id, is_match=True, number=None, days=1):
    return Said(row_id, number, is_match, "ana", NOW - days * DAY)


def test_a_person_s_word_outweighs_everything():
    gateway, server = agent(1, "gw", card=HERE), agent(2, "srv01", last_seen=NOW - 300 * DAY)
    # What CoPilot would have said stays to be seen.
    assert one(port(), [gateway, server], said=[says(2)]) == [(2, MATCHED, MANUAL), (1, SUGGESTED, ADDRESS)]
    [[match, _]] = matches(port(), [gateway, server], said=[says(2)]).values()
    assert match.evidence == {"by": "ana", "at": "2026-12-20T03:00:00Z", "every_port": True}
    assert match.confirmed_at == NOW - DAY
    [[match, _]] = matches(port(), [gateway, server], said=[says(2, number=HTTPS)]).values()
    assert match.evidence == {"by": "ana", "at": "2026-12-20T03:00:00Z"}
    # The same agent, once.
    assert one(port(), [gateway, server], said=[says(1)]) == [(1, MATCHED, MANUAL)]


def test_an_agent_someone_ruled_out():
    gateway = agent(1, "gw", card=HERE, connects=HERE, listens={HTTPS: ""})
    assert one(port(), [gateway], said=[says(1, False)]) == []
    assert one(port(), [gateway], said=[says(1, False)], before=[held(1)]) == []
    assert one(port(), [gateway], said=[says(1, False, RDP)]) == [(1, MATCHED, ADDRESS)]
    # Of two that fit, the other one is left.
    assert one(port(), [gateway, agent(2, card=HERE)], said=[says(1, False, HTTPS)]) == [(2, MATCHED, ADDRESS)]


def test_what_was_said_of_one_port_outweighs_what_was_said_of_all():
    agents = [agent(1), agent(2)]
    found = look([port(HTTPS), port(SSH)], agents, said=[says(1), says(2, number=SSH)])
    assert found == {HTTPS: [(1, MATCHED, MANUAL)], SSH: [(2, MATCHED, MANUAL)]}
    found = look([port(HTTPS), port(SSH)], agents, said=[says(1), says(1, False, SSH)])
    assert found == {HTTPS: [(1, MATCHED, MANUAL)], SSH: []}
    found = look([port(HTTPS), port(SSH)], agents, said=[says(1, False), says(1, True, SSH)])
    assert found == {HTTPS: [], SSH: [(1, MATCHED, MANUAL)]}


def test_a_word_about_an_agent_that_left_takes_nobody_s_place():
    said = [says(1), says(2, number=SSH)]
    assert look([port(HTTPS), port(SSH)], [agent(1)], said=said) == {HTTPS: [(1, MATCHED, MANUAL)], SSH: [(1, MATCHED, MANUAL)]}
    [(row_id, state, method, *_)] = named([], said=[says(1), says(2, number=HTTPS)], agents=[1])
    assert (row_id, state, method) == (1, MATCHED, MANUAL)


def test_several_can_be_named():
    agents = [agent(1), agent(2), agent(3)]
    assert one(port(), agents, said=[says(3), says(1)]) == [(1, MATCHED, MANUAL), (3, MATCHED, MANUAL)]


# --- names --------------------------------------------------------------------------------------------


def named(led_to, said=(), agents=(1, 2, 3)):
    return [(m.agent_row_id, m.state, m.method, m.evidence, m.confirmed_at) for m in match_name(HTTPS, set(agents), said, led_to)]


def test_a_name_is_answered_by_whoever_answers_where_it_leads():
    led_to = [(HERE, held(1, process="nginx", days=3)), (ELSEWHERE, held(2, HOST_NAME, name="web02")), (ELSEWHERE, held(1))]
    assert named(led_to) == [
        (1, MATCHED, ADDRESS, {"process": "nginx", "via": HERE}, NOW - 3 * DAY),
        (2, MATCHED, HOST_NAME, {"name": "web02", "via": ELSEWHERE}, NOW),
    ]
    assert named([]) == []
    # An agent that was moved to another customer since, and one that someone ruled out for the name.
    assert named(led_to, agents=[2]) == named(led_to[1:2])
    assert named(led_to, said=[says(1, False)]) == named(led_to[1:2])


def test_a_person_can_name_the_agent_behind_a_name():
    [(first, state, method, evidence, _), (second, *rest)] = named([(HERE, held(1))], said=[says(3)])
    assert (first, state, method, evidence["by"]) == (3, MATCHED, MANUAL, "ana")
    assert (second, *rest[:2]) == (1, SUGGESTED, ADDRESS)
