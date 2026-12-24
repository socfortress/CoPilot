"""Which of a customer's agents answers on an open port (#1468). Pure: an address's open ports, the agents with
what Wazuh and Velociraptor know of them, what people said and what was stored before go in, and each port's
agents come out.

**What counts by itself** (``MATCHED``), the surest first:

- a person said so;
- the port gives the computer's own name, and one agent has it;
- the port gives no name, and one agent has the address on a network card. A name beats that, because a machine
  that passes a port on to another has the address too.

**Everything else is suggested, and waits for a person**: a wrong match tags the wrong server. That is an agent
that connects from the address and is the only one there to listen on the port, one that is matched to another
port of the address and listens on this one too, and one that a greeting names. So is one whose name shares only its
first 15 characters with the port's (``CUT``), and every one of several that fit: nothing says which. Only one that
counted before goes on counting.

**An agent has to be alive**: it reported to Wazuh in the two days before the port was last seen open. For the
computer the port names, three weeks do. It is there, whatever has become of its agent, and one with the same name
at another site mustn't take its place meanwhile.

**What was found before stays for three weeks** (``KEPT``) while nothing can tell, as when its agent is silent or
the port gives no name tonight, and is a suggestion after that. A computer's name stays as long when the port gives
another one, since a load balancer's servers answer in turn. A match goes at once when something says otherwise: the
address isn't on the agent's card any more, or another agent counts now.
"""

from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Callable
from typing import Container
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from app.attack_surface.utils.host_names import BANNER as GREETING
from app.attack_surface.utils.host_names import NETBIOS_LENGTH
from app.attack_surface.utils.host_names import STATED
from app.attack_surface.utils.host_names import HostName
from app.attack_surface.utils.host_names import any_same
from app.attack_surface.utils.host_names import parse
from app.attack_surface.utils.host_names import same_computer
from app.attack_surface.utils.host_names import same_name

MATCHED = "matched"
SUGGESTED = "suggested"

#: How CoPilot knows. Stored with every match: never rename one.
MANUAL = "manual"
HOST_NAME = "host_name"
ADDRESS = "address"
CONNECTS_FROM = "connects_from"
SAME_ADDRESS = "same_address"
BANNER = "banner"

#: In the evidence of a website's agent: the address it was taken from.
VIA = "via"
#: In that of an agent with the address: the computer that the port gave the name of.
OTHER_NAME = "other_name"
#: In that of an agent found by name: only the first 15 characters are the same, where Windows cuts a name off.
CUT = "cut"

#: Who says where an agent connects from.
VELOCIRAPTOR = "velociraptor"
WAZUH = "wazuh"

ALIVE = timedelta(days=2)
KEPT = timedelta(days=21)
MAX_SUGGESTED = 10

#: ``tcp`` or ``udp``, and its number.
Port = Tuple[str, int]


@dataclass(frozen=True)
class Agent:
    row_id: int
    last_seen: datetime
    #: Its name in Wazuh, which someone may have chosen.
    label: Optional[HostName] = None
    #: The computer's own name, by Wazuh's inventory.
    machine: Optional[HostName] = None
    #: Those of the scanned addresses that are on its network cards. None when Wazuh lists no card of it at all.
    cards: Optional[FrozenSet[str]] = None
    #: Those of the scanned addresses that it connects from, with who says so.
    connects_from: Mapping[str, str] = field(default_factory=dict)
    #: The ports it answers other machines on, with the process, ``''`` when that isn't known. None when Wazuh
    #: lists no port of it at all.
    listens: Optional[Mapping[Port, str]] = None

    def is_called(self, name: HostName) -> bool:
        """Whether this is the computer with that name. What Wazuh calls it counts only until its own name is known."""
        return same_computer(name, self.machine) if self.machine else any_same(name, [self.label])

    def has_all_of(self, name: HostName) -> bool:
        """Whether one of its names is that one to the end. The beginning can be another computer's whole name."""
        return any(own is not None and same_name(name, own) for own in (self.machine, self.label))


class Agents:
    """A customer's agents. ``clients_read``: whether Velociraptor could be asked where its clients connect from."""

    def __init__(self, agents: Iterable[Agent] = (), clients_read: bool = True) -> None:
        self.by_id: Dict[int, Agent] = {}
        self.clients_read = clients_read
        self._on_card: Dict[str, List[Agent]] = defaultdict(list)
        self._connecting: Dict[str, List[Agent]] = defaultdict(list)
        self._by_host: Dict[str, List[Agent]] = defaultdict(list)
        for agent in agents:
            self.add(agent)

    def add(self, agent: Agent) -> None:
        """In id order: that is the order in which several that fit are suggested."""
        self.by_id[agent.row_id] = agent
        for address in agent.cards or ():
            self._on_card[address].append(agent)
        for address in agent.connects_from:
            self._connecting[address].append(agent)
        for host in {host for name in (agent.label, agent.machine) if name for host in _hosts(name)}:
            self._by_host[host].append(agent)

    def on_card(self, address: str) -> Sequence[Agent]:
        return self._on_card.get(address, ())

    def connecting_from(self, address: str) -> Sequence[Agent]:
        return self._connecting.get(address, ())

    def with_host(self, name: HostName) -> List[Agent]:
        """The agents that could be called that, by either of their names."""
        found = {agent.row_id: agent for host in _hosts(name) for agent in self._by_host.get(host, ())}
        return [agent for _, agent in sorted(found.items()) if any_same(name, (agent.label, agent.machine))]


def _hosts(name: HostName) -> Set[str]:
    """What an agent is looked up by: its host, and as much of it as a NetBIOS name holds."""
    return {name.host, name.host[:NETBIOS_LENGTH]}


@dataclass(frozen=True)
class OpenPort:
    port: Port
    #: When a scan last saw it open.
    seen: datetime
    #: The computer's name as the port gave it, and where that was read.
    name: Optional[str] = None
    source: Optional[str] = None

    @property
    def stated(self) -> Optional[HostName]:
        """The name, when it is the computer's own word for itself."""
        return parse(self.name) if self.source in STATED else None


class Said(NamedTuple):
    """What a person said: that an agent answers on a port, or that it doesn't. ``port`` None is every port."""

    agent_row_id: int
    port: Optional[Port]
    is_match: bool
    by: Optional[str]
    at: datetime


class Held(NamedTuple):
    """A stored match. ``confirmed_at`` is when it was last seen to hold."""

    agent_row_id: int
    state: str
    method: str
    evidence: Optional[Dict[str, Any]]
    confirmed_at: datetime


@dataclass(frozen=True)
class Match:
    agent_row_id: int
    state: str
    method: str
    evidence: Dict[str, Any]
    #: When it was last seen to hold. None is now.
    confirmed_at: Optional[datetime] = None

    @property
    def counts(self) -> bool:
        return self.state == MATCHED


def chosen(said: Iterable[Said], port: Port) -> Tuple[Dict[int, Said], Set[int]]:
    """The agents people named for a port, and those they ruled out. What was said of the port itself outweighs what
    was said of them all: naming another agent for it takes the place of those named for every port."""
    said = list(said)
    own = {one.agent_row_id: one for one in said if one.port == port}
    every = {one.agent_row_id: one for one in said if one.port is None}
    named = {row_id: one for row_id, one in own.items() if one.is_match}
    if not named:
        named = {row_id: one for row_id, one in every.items() if one.is_match and row_id not in own}
    return named, {row_id for row_id, one in {**every, **own}.items() if not one.is_match}


def _known(**evidence: Any) -> Dict[str, Any]:
    return {name: value for name, value in evidence.items() if value not in (None, "")}


def _by_hand(named: Iterable[Said]) -> List[Match]:
    """What people said, as matches."""
    return [
        Match(
            one.agent_row_id,
            MATCHED,
            MANUAL,
            _known(by=one.by, at=f"{one.at.isoformat()}Z", every_port=one.port is None or None),
            one.at,
        )
        for one in named
    ]


def _beside(named: List[Match], found: Iterable[Match]) -> List[Match]:
    """What people said, and beside it what CoPilot would have said by itself. It only suggests that."""
    ids = {match.agent_row_id for match in named}
    return named + [replace(match, state=SUGGESTED) for match in found if match.counts and match.agent_row_id not in ids]


def _limited(matches: List[Match]) -> List[Match]:
    counting = [match for match in matches if match.counts]
    return counting + [match for match in matches if not match.counts][:MAX_SUGGESTED]


# --- an address -------------------------------------------------------------------------------------


def match_address(
    address: str,
    ports: Iterable[OpenPort],
    agents: Agents,
    said: Iterable[Said],
    held: Mapping[Port, Sequence[Held]],
    now: datetime,
) -> Dict[Port, List[Match]]:
    """The agents behind each open port of an address, those that count first."""
    # One that isn't the customer's any more mustn't take the place of what was said of every port.
    said = [one for one in said if one.agent_row_id in agents.by_id]
    looks = [_Look(address, port, agents, said, held.get(port.port, ()), now) for port in ports]
    found = {look.port.port: look.surest() for look in looks}
    # An agent on one port of the address can answer on the others.
    elsewhere: Dict[int, Port] = {}
    for port, matches in sorted(found.items()):
        for match in matches:
            if match.counts:
                elsewhere.setdefault(match.agent_row_id, port)
    for look in looks:
        if not found[look.port.port]:
            found[look.port.port] = look.weaker(elsewhere)
    return {port: _limited(matches) for port, matches in found.items()}


class _Look:
    """One open port, and who could be behind it."""

    def __init__(
        self,
        address: str,
        port: OpenPort,
        agents: Agents,
        said: Iterable[Said],
        held: Sequence[Held],
        now: datetime,
    ) -> None:
        self.address = address
        self.port = port
        self.agents = agents
        named, self.ruled_out = chosen(said, port.port)
        self.named = [one for _, one in sorted(named.items())]
        self.held = held
        self.now = now
        self.stated = port.stated

    # --- who fits ---------------------------------------------------------------------------------

    def _possible(self, agents: Iterable[Agent], silent_for: timedelta = ALIVE) -> List[Agent]:
        """Those that nobody ruled out, and that reported to Wazuh not longer than that before the port was seen."""
        since = self.port.seen - silent_for
        return [agent for agent in agents if agent.last_seen >= since and agent.row_id not in self.ruled_out]

    def surest(self) -> List[Match]:
        """What counts, or the several that could."""
        found = self._found()
        if self.named:
            return _beside(_by_hand(self.named), found)
        kept = self._kept(found)
        # The port gave its computer's name not long ago. Tonight it didn't, and that isn't the one with the address.
        if any(match.counts and match.method == HOST_NAME for match in kept):
            found = [replace(match, state=SUGGESTED) if match.method == ADDRESS else match for match in found]
        return found + kept

    def _found(self) -> List[Match]:
        here = self._possible(self.agents.on_card(self.address))
        if self.stated is None:
            found = self._one_of(here, ADDRESS, self._on_card)
            return [self._named_another(self.agents.by_id[match.agent_row_id]) or match for match in found]
        called = self._possible((agent for agent in self.agents.with_host(self.stated) if agent.is_called(self.stated)), KEPT)
        if called:
            both = [agent for agent in called if self.address in (agent.cards or ())]
            whole = both if len(both) == 1 else [agent for agent in called if agent.has_all_of(self.stated)]
            return self._one_of(whole or called, HOST_NAME, self._by_name, enough=bool(whole))
        return [self._passing_on(agent, self.port.name) for agent in here]

    def _passing_on(self, agent: Agent, name: Optional[str], confirmed_at: Optional[datetime] = None) -> Match:
        """An agent with the address, when another computer answers: it may only pass the port on."""
        return Match(agent.row_id, SUGGESTED, ADDRESS, {**self._on_card(agent), OTHER_NAME: name}, confirmed_at)

    def _named_another(self, agent: Agent) -> Optional[Match]:
        """The same for a name that the port doesn't give this time: it doesn't give it every night."""

        def is_another(name: Optional[str]) -> bool:
            other = parse(name)
            return other is not None and not agent.is_called(other)

        if self.port.source is None and is_another(self.port.name):
            # Stored before CoPilot kept where a name was read. The next scan tells whether it was only a greeting's.
            return self._passing_on(agent, self.port.name)
        for row in self.held:
            name = (row.evidence or {}).get(OTHER_NAME) if row.agent_row_id == agent.row_id else None
            if name != self.port.name and is_another(name) and self.now - row.confirmed_at < KEPT:
                return self._passing_on(agent, name, row.confirmed_at)
        return None

    def _one_of(
        self,
        agents: List[Agent],
        method: str,
        evidence: Callable[[Agent], Dict[str, Any]],
        enough: bool = True,
    ) -> List[Match]:
        """The one agent there is counts, when what speaks for it is ``enough``. Of several, and when it isn't, only
        one that counted before."""
        before = {row.agent_row_id for row in self.held if row.state == MATCHED and row.method != MANUAL}
        sure = agents if enough and len(agents) == 1 else [agent for agent in agents if agent.row_id in before]
        counting = sure[0] if len(sure) == 1 else None
        return [Match(agent.row_id, MATCHED if agent is counting else SUGGESTED, method, evidence(agent)) for agent in agents]

    def _on_card(self, agent: Agent) -> Dict[str, Any]:
        return {"address": self.address, **self._listening(agent)}

    def _listening(self, agent: Agent) -> Dict[str, Any]:
        """Whether the agent answers on the port by itself. One that doesn't may pass it on to another machine."""
        if agent.listens is None:
            return {}
        if self.port.port in agent.listens:
            return _known(listening=True, process=agent.listens[self.port.port])
        # Wazuh doesn't list every UDP port.
        return {"listening": False} if self.port.port[0] == "tcp" else {}

    def _by_name(self, agent: Agent) -> Dict[str, Any]:
        # Wazuh may call the agent something else, and then nobody would see why it fits.
        inventory = agent.machine if agent.label is None or not same_computer(self.stated, agent.label) else None
        more = {} if agent.has_all_of(self.stated) else {CUT: True}
        if self.address in (agent.cards or ()):
            more = self._on_card(agent)
        return _known(name=self.port.name, source=self.port.source, inventory_name=str(inventory or ""), **more)

    # --- what was found before --------------------------------------------------------------------

    def _kept(self, found: List[Match]) -> List[Match]:
        """What isn't found this time, and what nothing says is wrong."""
        ids, counts = {match.agent_row_id for match in found}, any(match.counts for match in found)
        kept = []
        for row in self.held:
            agent = self.agents.by_id.get(row.agent_row_id)
            if agent is None or row.agent_row_id in ids | self.ruled_out:
                continue
            state = self._still(row, agent, counts)
            if state:
                kept.append(Match(row.agent_row_id, state, row.method, row.evidence or {}, row.confirmed_at))
        return kept

    def _still(self, row: Held, agent: Agent, counts: bool) -> Optional[str]:
        """What a stored match is now, or None when it is over. ``counts``: whether another agent does."""
        if row.method not in (HOST_NAME, ADDRESS):
            return None
        lately = row.state == MATCHED and self.now - row.confirmed_at < KEPT
        if self.stated is not None and not agent.is_called(self.stated):
            return MATCHED if lately and row.method == HOST_NAME else None
        if row.method == ADDRESS and agent.cards is not None and self.address not in agent.cards:
            return None
        if self.stated is not None:
            # The port gives its name, and its agent has been silent for too long to be found by it.
            return None if counts else SUGGESTED
        # Its name can still be right when another agent has the address: that one may only pass the port on.
        if counts and row.method == ADDRESS:
            return None
        return MATCHED if lately else SUGGESTED

    # --- who could be -----------------------------------------------------------------------------

    def weaker(self, elsewhere: Mapping[int, Port]) -> List[Match]:
        """Suggestions, when nothing better is known. ``elsewhere``: the agents that count on other ports."""
        if self.stated is not None:
            return []  # it's a computer CoPilot has no agent on
        found: Dict[int, Match] = {}

        def suggest(agents: Iterable[Agent], method: str, evidence: Callable[[Agent], Dict[str, Any]]) -> None:
            possible = self._possible(agents)
            if len(possible) == 1:
                [agent] = possible
                found.setdefault(agent.row_id, Match(agent.row_id, SUGGESTED, method, evidence(agent)))

        def listening(agents: Iterable[Agent]) -> List[Agent]:
            return [agent for agent in agents if self.port.port in (agent.listens or ())]

        def of_other_port(agent: Agent) -> Dict[str, Any]:
            transport, number = elsewhere[agent.row_id]
            return {**self._on_card(agent), "transport": transport, "port": number}

        connecting = listening(self.agents.connecting_from(self.address))
        suggest(connecting, CONNECTS_FROM, lambda agent: {**self._on_card(agent), "seen_by": agent.connects_from[self.address]})
        suggest(listening(self.agents.by_id[row_id] for row_id in elsewhere), SAME_ADDRESS, of_other_port)
        greeted = parse(self.port.name) if self.port.source == GREETING else None
        if greeted is not None:
            suggest(self.agents.with_host(greeted), BANNER, lambda agent: {"name": self.port.name})
        if not self.agents.clients_read:
            self._keep_unasked(found)
        return [match for _, match in sorted(found.items())]

    def _keep_unasked(self, found: Dict[int, Match]) -> None:
        """What Velociraptor said the last time it could be asked."""
        for row in self.held:
            evidence = row.evidence or {}
            known = row.agent_row_id in self.agents.by_id and row.agent_row_id not in self.ruled_out
            if known and row.method == CONNECTS_FROM and evidence.get("seen_by") == VELOCIRAPTOR:
                found.setdefault(row.agent_row_id, Match(row.agent_row_id, SUGGESTED, CONNECTS_FROM, evidence, row.confirmed_at))


# --- a website's name -------------------------------------------------------------------------------


def match_name(port: Port, agents: Container[int], said: Iterable[Said], led_to: Iterable[Tuple[str, Held]]) -> List[Match]:
    """A name is answered by whoever answers on the same port of the addresses it leads to. ``led_to``: those
    addresses, each with an agent that counts there. ``agents``: the ids of the customer's."""
    named, ruled_out = chosen((one for one in said if one.agent_row_id in agents), port)
    found: Dict[int, Match] = {}
    for address, row in led_to:
        if row.agent_row_id in agents and row.agent_row_id not in ruled_out:
            evidence = {**(row.evidence or {}), VIA: address}
            found.setdefault(row.agent_row_id, Match(row.agent_row_id, MATCHED, row.method, evidence, row.confirmed_at))
    by_hand = _by_hand(one for _, one in sorted(named.items()))
    return _limited(_beside(by_hand, found.values()) if by_hand else list(found.values()))
