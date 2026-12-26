"""What to fix first among what external scans found (#1468), the most urgent first. Pure: no FastAPI, no database.
``services/fixes.py`` reads what goes in, and shows what comes out.

**A row is one thing to fix on one server, not one port.** A web server answers at its address, at its IPv6 address and for two
hundred names, and is updated once. An exposure is the open findings of one rule on one server, or about one certificate.
Vulnerable software is a row for each agent that has it, but all that is a part of Windows there is one: one update fixes it.

**A row starts, from P1 to P5, where how bad it is puts it:**

- An exposure by its severity: Critical P1, High P2, Medium P3, Low P4, Informational P5.
- Vulnerable software at P1 when one of its vulnerabilities is on CISA's list of those that attackers are known to exploit.
  If none is, by how likely that is: P1 when one has an EPSS score of 10 % or more, P2 from 1 %. Or by the worst of their
  severities, when that is higher: Critical P2, High P3, Medium P4, else P5. So one that nobody is likely to exploit starts no
  higher than P2, however severe it is.

The criticality of what it is on then moves it one step at most, as it does an alert (``asset_context/utils/priority.py``).

**Within a priority**, what started higher comes first, and an exposure before software. Of software, what is known to be
exploited comes first, then what is likely to be, then what is only severe. In the first two the higher score comes first, and
then what is on the more critical server. All else goes by the server first.

**What people made of an address or a name moves nothing.** That one is expected to be there, or that its risk was accepted once,
doesn't say so of what is wrong there now.
"""

from collections import Counter
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from typing import Collection
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.agents.asset_context.utils.priority import PRIORITIES
from app.agents.asset_context.utils.priority import criticality_weight
from app.agents.asset_context.utils.priority import direction
from app.agents.asset_context.utils.priority import moved

EXPOSURE, SOFTWARE = "exposure", "software"

#: The EPSS scores from which a vulnerability is among the likeliest to be exploited within 30 days, or likelier than most.
#: FIRST names none to go by. On 2026-12-25, 4 % of all CVEs had the first and 35 % the second.
LIKELY, POSSIBLE = 0.1, 0.01

#: What a start goes by, in the order in which software comes: CISA's list, the EPSS score or the severity.
BY_KEV, BY_EPSS, BY_SEVERITY = BASES = ("kev", "epss", "severity")

#: Where the severity of an exposure starts, and that of the worst vulnerability in a piece of software. The worst come first.
_EXPOSED = {"critical": 1, "high": 2, "medium": 3, "low": 4, "informational": 5}
_VULNERABLE = {"critical": 2, "high": 3, "medium": 4, "low": 5, "unrated": 5}
_RATINGS = tuple(_VULNERABLE)


class Place(NamedTuple):
    """An open finding, and what it was found on."""

    finding_id: int
    customer_code: str
    rule: str
    severity: str
    service_id: int
    port: int
    #: The address or the name.
    asset: str
    #: Of those that a name leads to, always the same one.
    address: Optional[str]
    #: What has to be replaced, when that is a certificate.
    certificate: Optional[str]
    #: The level people gave the address or the name, and its triage.
    criticality: Optional[str]
    triage: str
    #: Whether the filters ask for it. And whether they do for an agent that is only suggested there: a row names those as long
    #: as none counts.
    hit: bool = True
    maybe: bool = False


class Software(NamedTuple):
    """Vulnerable software of an agent, behind its open ports."""

    id: int
    customer_code: str
    agent_row_id: int
    name: str
    #: The worst severity and the highest EPSS score of its vulnerabilities.
    severity: str
    epss: Optional[float]
    #: The weight of the highest level that people gave the addresses and names of its ports. None when they gave none.
    weight: Optional[int]
    #: Whether one of its vulnerabilities is on CISA's list, and whether it is a part of Windows.
    kev: bool = False
    windows: bool = False
    hit: bool = True


@dataclass(frozen=True)
class Fix:
    """A row: something to fix."""

    kind: str
    #: The lowest of its findings or of its software. With the kind, it says which row this is. It is another one once that is
    #: fixed, and the rest isn't.
    id: int
    customer_code: str
    #: The rule, or what the software is called.
    name: str
    severity: str
    epss: Optional[float]
    start: int
    #: What the start goes by.
    basis: str
    #: How much the most critical of what it is on counts.
    weight: int
    #: ``agents.id`` of those that count on its ports.
    agents: Tuple[int, ...]
    #: Those of an exposure, or the ids of the software.
    places: Tuple[Place, ...] = ()
    software: Tuple[int, ...] = ()
    hit: bool = True

    @property
    def key(self) -> Tuple[str, int]:
        return self.kind, self.id

    @property
    def number(self) -> int:
        return moved(self.start, self.weight)

    @property
    def priority(self) -> str:
        return PRIORITIES[self.number - 1]

    @property
    def change(self) -> Optional[str]:
        return direction(self.start, self.number)

    @property
    def order(self) -> Tuple[Any, ...]:
        """Sorts the most urgent first."""
        by_urgency = (self.number, self.start, self.kind != EXPOSURE, BASES.index(self.basis))
        score, critical, bad = -(self.epss or 0), -self.weight, _badness(self.severity)
        then = (critical, bad, score) if self.basis == BY_SEVERITY else (score, critical, bad)
        return (*by_urgency, *then, self.customer_code, self.name, self.id)


def _badness(severity: str) -> int:
    """Sorts what Wazuh rates vulnerabilities, the worst first."""
    return _RATINGS.index(severity) if severity in _RATINGS else len(_RATINGS)


def software_start(severity: str, epss: Optional[float], kev: bool) -> Tuple[int, str]:
    """Where vulnerable software starts, and what that goes by."""
    if kev:
        return 1, BY_KEV
    rated = _VULNERABLE.get(severity, len(PRIORITIES))
    scored = 1 if (epss or 0) >= LIKELY else 2 if (epss or 0) >= POSSIBLE else None
    return (rated, BY_SEVERITY) if scored is None or scored > rated else (scored, BY_EPSS)


def exposures(places: Iterable[Place], agents: Mapping[int, Sequence[int]], levels: Mapping[int, Optional[str]]) -> List[Fix]:
    """The rows of these findings. ``agents``: those that count on each port, by its id. ``levels``: their criticality."""
    together: Dict[Tuple[Any, ...], List[Place]] = defaultdict(list)
    for place in places:
        together[place.customer_code, place.rule, *_to_fix(place, agents.get(place.service_id, ()))].append(place)
    return [_exposure(found, agents, levels) for found in together.values()]


def is_asked_for(place: Place, agents: Collection[int]) -> bool:
    """Whether the filters ask for this port of a row, on whose ports these agents count."""
    return place.hit or (place.maybe and not agents)


def _to_fix(place: Place, agents: Sequence[int]) -> Tuple[str, Any]:
    """The certificate or the server. A server is its agent, or its address when none counts there."""
    if place.certificate:
        return "certificate", place.certificate
    return ("agent", min(agents)) if agents else ("address", place.address or place.asset)


def _exposure(places: List[Place], agents: Mapping[int, Sequence[int]], levels: Mapping[int, Optional[str]]) -> Fix:
    start, severity = min((_EXPOSED.get(place.severity, len(PRIORITIES)), place.severity) for place in places)
    weights, on = [], set()
    for place in places:
        its = agents.get(place.service_id, ())
        on.update(its)
        weights += [criticality_weight(levels.get(row_id)) for row_id in its]
        if place.criticality or not its:
            weights.append(criticality_weight(place.criticality))
    return Fix(
        kind=EXPOSURE,
        id=min(place.finding_id for place in places),
        customer_code=places[0].customer_code,
        name=places[0].rule,
        severity=severity,
        epss=None,
        start=start,
        basis=BY_SEVERITY,
        weight=max(weights),
        agents=tuple(sorted(on)),
        places=tuple(places),
        hit=any(is_asked_for(place, on) for place in places),
    )


def vulnerable(software: Iterable[Software], levels: Mapping[int, Optional[str]]) -> List[Fix]:
    """The rows of this software. ``levels``: the criticality of its agents."""
    together: Dict[Tuple[Any, ...], List[Software]] = defaultdict(list)
    for one in software:
        together[one.customer_code, one.agent_row_id, None if one.windows else one.id].append(one)
    return [_vulnerable(found, levels) for found in together.values()]


def _vulnerable(software: List[Software], levels: Mapping[int, Optional[str]]) -> Fix:
    severity = min((one.severity for one in software), key=_badness)
    epss = max((one.epss for one in software if one.epss is not None), default=None)
    start, basis = software_start(severity, epss, any(one.kev for one in software))
    on = software[0].agent_row_id
    return Fix(
        kind=SOFTWARE,
        id=min(one.id for one in software),
        customer_code=software[0].customer_code,
        name=min(one.name for one in software),
        severity=severity,
        epss=epss,
        start=start,
        basis=basis,
        weight=max(criticality_weight(levels.get(on)), *(one.weight or 0 for one in software)),
        agents=(on,),
        software=tuple(sorted(one.id for one in software)),
        hit=any(one.hit for one in software),
    )


def ranked(rows: Sequence[Fix], priorities: Collection[str] = ()) -> Tuple[List[Fix], Dict[str, int]]:
    """Those of these priorities, or all, the most urgent first. And how many of each priority there are to pick from."""
    counts = Counter(row.priority for row in rows)
    picked = [row for row in rows if not priorities or row.priority in priorities]
    return sorted(picked, key=lambda row: row.order), {priority: counts[priority] for priority in PRIORITIES}
