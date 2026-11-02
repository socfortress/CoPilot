"""The whole pipeline over a batch of alerts: extract, group, model noise, link, assemble, score.

Pure: the services hand it facts and identity graphs and persist what comes back. The same
function runs a replay over weeks of history and a scheduler tick over the last minute's
alerts (with the noise model built from the trailing baseline instead of the batch).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence

from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.extract import ExtractedAlert
from app.correlation.domain.extract import extract
from app.correlation.domain.extract import is_catch_all
from app.correlation.domain.groups import GroupPolicy
from app.correlation.domain.groups import RepeatGroup
from app.correlation.domain.groups import group_repeats
from app.correlation.domain.identity import IdentityGraph
from app.correlation.domain.linking import Incident
from app.correlation.domain.linking import Link
from app.correlation.domain.linking import LinkPolicy
from app.correlation.domain.linking import assemble
from app.correlation.domain.linking import campaign_links
from app.correlation.domain.linking import co_occurrence_links
from app.correlation.domain.linking import strong_links
from app.correlation.domain.noise import NoiseModel
from app.correlation.domain.noise import NoisePolicy
from app.correlation.domain.profiles import BUILTIN_PROFILES
from app.correlation.domain.profiles import SourceProfile
from app.correlation.domain.scoring import IncidentScore
from app.correlation.domain.scoring import ScorePolicy
from app.correlation.domain.scoring import score_incident


@dataclass
class Correlation:
    alerts: List[ExtractedAlert]
    groups: List[RepeatGroup]
    noise: NoiseModel
    links: List[Link]
    #: Links found but not used: refused by an incident's span cap, or weak ones while
    #: ``LinkPolicy.join_weak`` is off. Shown as "related", never merged.
    refused: List[Link]
    incidents: List[Incident]
    scores: Dict[int, IncidentScore]


def correlate(
    facts: Iterable[AlertFacts],
    identities: Mapping[str, IdentityGraph],
    *,
    profiles: Sequence[SourceProfile] = BUILTIN_PROFILES,
    group_policy: GroupPolicy = GroupPolicy(),
    link_policy: LinkPolicy = LinkPolicy(),
    noise: Optional[NoiseModel] = None,
    noise_policy: NoisePolicy = NoisePolicy(),
    score_policy: ScorePolicy = ScorePolicy(),
    critical_assets: Mapping[str, FrozenSet[str]] = {},
    by_rule: Callable[[str], bool] = is_catch_all,
) -> Correlation:
    """``identities`` and ``critical_assets`` are keyed by customer code.

    Without ``noise`` the noise model is built from this batch, which is right for a replay
    over weeks and wrong for a one-minute tick: pass the baseline's model there.
    ``by_rule`` picks the alert titles told apart by the rule beneath them (catch-alls).
    """
    alerts = [extract(f, profiles, by_rule) for f in facts]
    # Prevalence is a property of the alerts (assets, days, counts per signature), not of
    # how they are grouped, so a first pass with the regular window is enough to build it.
    model = noise or NoiseModel.from_groups(group_repeats(alerts, identities, group_policy), noise_policy)
    groups = group_repeats(alerts, identities, group_policy, model.is_noisy_signature)
    links = strong_links(groups, model) + co_occurrence_links(groups, model, link_policy) + campaign_links(groups, model, link_policy)
    incidents, refused = assemble(groups, links, link_policy)
    scores = {i.id: score_incident(i, model, critical_assets.get(i.customer_code, frozenset()), score_policy) for i in incidents}
    return Correlation(alerts, groups, model, links, refused, incidents, scores)
