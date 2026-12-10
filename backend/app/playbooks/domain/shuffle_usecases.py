"""SB-27: Shuffle's use-cases as CoPilot starter templates. Pure: no I/O, no Shuffle call.

What Shuffle serves, from its public source (the copies CoPilot holds in the SB-5 / SB-15 checkouts):

- ``main.go`` routes ``GET /api/v1/workflows/usecases`` to ``LoadUsecases`` (``shared.go``), which ignores the caller's
  organization and its authentication ("FIXME: Load for the specific org") and writes back ``GetUsecaseData()``: one
  static list for every organization. The body of ``GetUsecaseData`` is **not** in the source CoPilot holds (only its
  two callers are), so the list's real content can't be checked here.
- The answer's shape is ``UsecaseLinks`` (``structs.go``): ``[{name, color, list: [{name, priority, type, last, items,
  description, video, blogpost, reference_image, matches: [Workflow], keywords, keyword_matches}]}]``.
- The only ``type`` / ``last`` values Shuffle's own code compares (exact, lower case) are ``USECASE_KINDS``: a tool
  category the use-case starts from, and the one it ends in.
- Never called (writes or other surfaces): ``/workflows/usecases/{key}`` and ``/usecases/{key}`` (``HandleGetUsecase``
  stores the org's Interests with ``SetOrg``), ``POST /workflows/usecases`` (``UpdateUsecases``), ``/partner_usecases``,
  ``/partners/{id}/usecases``, and ``POST`` / ``DELETE /usecases/{key}``.

The rule is fail closed. Only the structured ``type`` and ``last`` are read to choose a template, matched exactly
against ``USECASE_KINDS`` (case folded, no alias: Shuffle compares exact lower case). A use-case is offered only for the
pairs in ``USECASE_PAIRS``: it starts where a CoPilot alert comes from (SIEM or EDR) and ends in a destination whose
one action is clear and isn't an endpoint, identity or firewall change (Cases: CoPilot opens its own case; Communication:
send a message; Intel: look up the IOCs). Anything else is listed as not offered with a fixed reason, never guessed. A
use-case's name, group and description are untrusted text: scrubbed (SB-13) and bounded, and never used to choose a
template.
"""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from app.playbooks.domain import shuffle as S

#: Shuffle's use-case list (the one GET CoPilot makes; never a key, never a write).
USECASES_PATH = "/api/v1/workflows/usecases"
#: The most bytes of the answer CoPilot reads (over it: ``USECASES_TOO_LARGE``).
USECASES_CAP = 1024 * 1024
#: The whole read's deadline (connect, send, the whole body).
USECASES_DEADLINE_SECONDS = 15.0
#: How long one org's mapped list is kept.
USECASES_CACHE_SECONDS = 300.0
#: The most groups and use-cases read from one answer (past them: ``truncated``).
USECASE_GROUPS_MAX = 20
USECASES_SCAN_MAX = 200
#: The most characters kept of a use-case's name, its group's name, its description and a category it names.
USECASE_NAME_MAX = 100
USECASE_GROUP_MAX = 60
USECASE_DESCRIPTION_MAX = 500
USECASE_KIND_MAX = 40
#: The field -> the most characters CoPilot keeps of it (answered as ``text_limits``, so the UI can say where a field
#: flagged ``<field>_cut`` was cut).
USECASE_TEXT_LIMITS: Dict[str, int] = {
    "name": USECASE_NAME_MAX,
    "group": USECASE_GROUP_MAX,
    "description": USECASE_DESCRIPTION_MAX,
    "type": USECASE_KIND_MAX,
    "last": USECASE_KIND_MAX,
}

#: The tool categories Shuffle's own code compares a use-case's ``type`` / ``last`` against (exact, lower case).
USECASE_KINDS: Tuple[str, ...] = ("iam", "siem", "edr", "communication", "assets", "cases", "network", "intel")
#: Where a Response Builder playbook starts: an alert, which comes from a SIEM or an EDR.
USECASE_ALERT_SOURCES = frozenset({"siem", "edr"})
#: The destinations CoPilot can express without inferring a change: open a case, send a message, look up IOCs.
RECIPE_DESTINATIONS = frozenset({"cases", "communication", "intel"})
#: ``(type, last)`` -> recipe key. Exactly these six are offered.
USECASE_PAIRS: Dict[Tuple[str, str], str] = {
    ("siem", "cases"): "case",
    ("edr", "cases"): "case",
    ("siem", "communication"): "notify",
    ("edr", "communication"): "notify",
    ("siem", "intel"): "intel",
    ("edr", "intel"): "intel",
}

#: The source a ``shuffle_usecase`` template carries (never a ``/library`` id or source).
USECASE_SOURCE = "shuffle_usecase"
#: The id prefix of a use-case template (``shuffle-usecase:<recipe>``): deliberately not resolvable by
#: ``/library/{id}`` or a sub-playbook block.
USECASE_ID_PREFIX = "shuffle-usecase:"

USECASES_RATE_LIMITED = "Shuffle is rate-limiting this organization; its use-cases were not read"
USECASES_UNSUPPORTED = "This Shuffle has no use-case list"
USECASES_TOO_LARGE = "Shuffle's use-case list is too large for CoPilot to read"
USECASES_NOTE = (
    "Shuffle serves one use-case list to every organization; CoPilot offers those it can express with its own vetted "
    "blocks. Nothing runs until an analyst launches it, and changes wait for approval."
)
USECASE_CATEGORY_UNKNOWN = "The use-case names a tool category CoPilot doesn't know, so it is not offered"
USECASE_SOURCE_UNSUPPORTED = (
    "A CoPilot playbook starts from a CoPilot alert; this use-case starts from another kind of tool, so it is not offered"
)
USECASE_TEMPLATE_INVALID = "CoPilot's template for this use-case did not pass its checks, so it is not offered"
#: Why a use-case ending in a tool whose action CoPilot won't guess is not offered, by that tool's category (``last``).
#: ``action_unspecified_reason`` ends it: with the starter template that does the action with approval, else generically.
ACTION_UNSPECIFIED_PREFIX: Dict[str, str] = {
    "edr": "The use-case names the EDR tool, not the action, and CoPilot never infers an endpoint change",
    "network": "The use-case names the network tool, not the action, and CoPilot never infers a firewall change",
    "iam": "The use-case names the identity tool, not the action, and CoPilot never infers an identity change",
}
_ACTION_GENERIC_PREFIX = "The use-case names the tool it ends in, not the action, and CoPilot never infers a change to that tool"
#: ``last`` -> the slug of the starter template (``services.library.STARTER_TEMPLATES``) that does its action with
#: approval; a not-offered row links it as ``suggested_template`` (``template:<slug>``).
ACTION_STARTERS: Dict[str, str] = {
    "edr": "shuffle-any-edr-isolate-host",
    "network": "shuffle-any-network-block-ip",
    "iam": "shuffle-any-iam-disable-user",
}


def action_unspecified_reason(dest: str, starter_name: Optional[str] = None) -> str:
    """The fixed reason a use-case ending in ``dest`` (an action CoPilot won't infer) is not offered: naming
    ``starter_name`` (a starter template's own fixed name) as the template that does it with approval, else saying it is
    not offered. Pure."""
    prefix = ACTION_UNSPECIFIED_PREFIX.get(dest, _ACTION_GENERIC_PREFIX)
    if starter_name:
        return f"{prefix}; the starter template {starter_name} does it with approval"
    return f"{prefix}, so it is not offered"


USECASES_UNSUPPORTED_CODE = "shuffle_usecases_unsupported"
USECASES_TOO_LARGE_CODE = "shuffle_usecases_too_large"
CODE_CATEGORY_UNKNOWN = "usecase_category_unknown"
CODE_ACTION_UNSPECIFIED = "usecase_action_unspecified"
CODE_SOURCE_UNSUPPORTED = "usecase_source_unsupported"
CODE_TEMPLATE_INVALID = "usecase_template_invalid"
NOT_OFFERED_CODES = (CODE_CATEGORY_UNKNOWN, CODE_ACTION_UNSPECIFIED, CODE_SOURCE_UNSUPPORTED, CODE_TEMPLATE_INVALID)

#: Every fixed text this module answers with (checked with ``domain.errors.is_safe_text`` by the tests); a reason
#: naming a starter template is ``action_unspecified_reason`` with that starter's own fixed name.
FIXED_TEXTS: Tuple[str, ...] = (
    USECASES_RATE_LIMITED,
    USECASES_UNSUPPORTED,
    USECASES_TOO_LARGE,
    USECASES_NOTE,
    USECASE_CATEGORY_UNKNOWN,
    USECASE_SOURCE_UNSUPPORTED,
    USECASE_TEMPLATE_INVALID,
) + tuple(dict.fromkeys(action_unspecified_reason(dest) for dest in USECASE_KINDS))


def usecase_text(value: Any, limit: int, secrets: Tuple[str, ...]) -> Tuple[str, bool]:
    """``(text, cut)``: a use-case's string as CoPilot shows it, scrubbed as SB-28's notifications are (the secrets in
    any case, anything secret-looking, URL and path queries, ``credential=value``, e-mail addresses), cleaned of hidden
    and reordering characters and capped at ``limit``. Anything but a string is ``""``. Pure."""
    if not isinstance(value, str):
        return "", False
    return S._notification_text(value, limit, secrets)


def usecase_kind(value: Any) -> Optional[str]:
    """The ``USECASE_KINDS`` entry ``value`` names (stripped, case folded, exact), else ``None``. Pure."""
    if not isinstance(value, str) or len(value) > USECASE_KIND_MAX:
        return None
    folded = value.strip().casefold()
    return folded if folded in USECASE_KINDS else None


def usecase_recipe(type_: Any, last: Any) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """``(recipe key, None, None)`` for a use-case CoPilot offers, else ``(None, code, fixed reason)``: an unknown
    category first, then a destination whose action CoPilot won't infer (the generic reason: the service names the
    starter template, ``ACTION_STARTERS``), then a pair that doesn't start from an alert source. Pure."""
    source = usecase_kind(type_)
    dest = usecase_kind(last)
    if source is None or dest is None:
        return None, CODE_CATEGORY_UNKNOWN, USECASE_CATEGORY_UNKNOWN
    if dest not in RECIPE_DESTINATIONS:
        return None, CODE_ACTION_UNSPECIFIED, action_unspecified_reason(dest)
    recipe = USECASE_PAIRS.get((source, dest))
    if recipe is None:
        return None, CODE_SOURCE_UNSUPPORTED, USECASE_SOURCE_UNSUPPORTED
    return recipe, None, None


def _kind_text(value: Any, secrets: Tuple[str, ...]) -> Tuple[Optional[str], bool]:
    """``(text, cut)``: how a use-case's ``type`` / ``last`` is shown: the known kind, else Shuffle's (scrubbed, capped)
    text, else ``None``."""
    kind = usecase_kind(value)
    if kind is not None:
        return kind, False
    text, cut = usecase_text(value, USECASE_KIND_MAX, secrets)
    return (text or None), bool(text and cut)


def project_usecases(raw: Any, secrets: Tuple[str, ...]) -> Dict[str, Any]:
    """Shuffle's ``UsecaseLinks`` as CoPilot reads it: ``{items, listed, dropped, duplicates, truncated}``. Each item is
    ``{name, group, description, type, last, *_cut}``: only the group's ``name`` and the use-case's ``name``,
    ``description``, ``type`` and ``last`` are read (never ``color``, ``video``, ``blogpost``, ``reference_image``,
    ``items``, ``matches`` (other orgs' workflows), ``keywords``, ``keyword_matches`` or ``priority``), every string
    scrubbed of ``secrets`` and bounded. ``listed``: the use-cases read; ``dropped``: a group or use-case that isn't an
    object, or a use-case with no name; ``duplicates``: the same (name, type, last) seen again; ``truncated``: more than
    ``USECASE_GROUPS_MAX`` groups or ``USECASES_SCAN_MAX`` use-cases. Each item says which of its texts CoPilot cut
    (``name_cut``, ``group_cut``, ``description_cut``, ``type_cut``, ``last_cut``; the limits are ``USECASE_TEXT_LIMITS``).
    Shuffle's order is kept. Raises ``ValueError``
    when ``raw`` isn't a list. Pure."""
    if not isinstance(raw, list):
        raise ValueError("not a use-case list")
    items: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, Optional[str], Optional[str]]] = set()
    listed = dropped = duplicates = groups = 0
    truncated = False
    for group in raw:
        if not isinstance(group, dict) or not isinstance(group.get("list"), list):
            dropped += 1
            continue
        if groups >= USECASE_GROUPS_MAX:
            truncated = True
            break
        groups += 1
        group_name, group_cut = usecase_text(group.get("name"), USECASE_GROUP_MAX, secrets)
        for entry in group["list"]:
            if listed >= USECASES_SCAN_MAX:
                truncated = True
                break
            listed += 1
            if not isinstance(entry, dict):
                dropped += 1
                continue
            name, name_cut = usecase_text(entry.get("name"), USECASE_NAME_MAX, secrets)
            if not name.strip():
                dropped += 1
                continue
            type_, type_cut = _kind_text(entry.get("type"), secrets)
            last, last_cut = _kind_text(entry.get("last"), secrets)
            key = (S.norm_label(name), (type_ or "").casefold() or None, (last or "").casefold() or None)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            description, description_cut = usecase_text(entry.get("description"), USECASE_DESCRIPTION_MAX, secrets)
            items.append(
                {
                    "name": name,
                    "group": group_name,
                    "description": description,
                    "type": type_,
                    "last": last,
                    "name_cut": bool(name_cut),
                    "group_cut": bool(group_cut),
                    "description_cut": bool(description_cut),
                    "type_cut": type_cut,
                    "last_cut": last_cut,
                },
            )
        if truncated:
            break
    return {"items": items, "listed": listed, "dropped": dropped, "duplicates": duplicates, "truncated": truncated}
