"""Which Velociraptor artifacts the read-only ``velociraptor_collect`` block may start.

The collect block is **read-risk**: it runs inline in its wave, as the launcher, with no approval, no
self-approval check, no critical-asset confirmation and outside the per-run change cap. So it must only
ever start an artifact that reads a host. The Velociraptor collect seam (``start_collection_as``) holds
an analyst to the reviewed allowlist, but exempts admins and responders from it, and a host's artifact
list includes the command, script, quarantine and remediation artifacts. The catalogue hiding them was
the only thing in the way; this module is the check the block, the launch and the catalogue all apply.

Rules, in order (the error texts are fixed; the artifact name is never echoed):

1. Never a command, script, quarantine (the configured overrides included) or remediation artifact
   (``is_response_artifact``), compared case-insensitively.
2. An artifact on the reviewed analyst allowlist (``ANALYST_ARTIFACTS``) is read-only by review.
3. Anything else (only admins and responders get this far) is refused when its namespace or a word of
   its name marks a change to the endpoint or its agent: the ``Admin.`` and ``Server.`` namespaces
   (``Admin.Client.Uninstall``, ``Admin.Client.Upgrade.*``), or a word such as ``Install``, ``Rekey``,
   ``Delete``, ``Kill``, ``Execute`` (``Generic.Client.Rekey``, ``Windows.Sysinternals.SysmonInstall``).

Rule 3 is a denylist over Velociraptor's naming, not a review of each artifact's VQL: an artifact with an
innocent name that changes the host would pass it. A reviewed read-only allowlist for privileged callers
too would close that; it is a product decision (admins are offered every server artifact today). Anything
that changes an endpoint belongs in an approval-gated block (``velociraptor_command``,
``velociraptor_quarantine``, ``copilot_action``).
"""
from __future__ import annotations

import re
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Optional
from typing import Tuple

#: Fixed refusal texts (never the artifact name or upstream text).
RESPONSE_REFUSAL = (
    "This artifact changes the endpoint (a command, script, quarantine or remediation artifact); "
    "a read-only collect block can't run it. Use the approval-gated command, quarantine or CoPilot Action block."
)
STATE_CHANGE_REFUSAL = "This artifact can change the endpoint or its Velociraptor agent; a read-only collect block can't run it."

#: First name segments whose CLIENT artifacts administer the agent or the server.
_CHANGING_NAMESPACES: FrozenSet[str] = frozenset({"admin", "server"})
#: Words (camel-case and ``_`` split, compared lower case) that mark a change to the endpoint or its agent.
_CHANGING_WORDS: FrozenSet[str] = frozenset(
    {
        "install",
        "uninstall",
        "upgrade",
        "rekey",
        "delete",
        "kill",
        "quarantine",
        "unquarantine",
        "remediation",
        "remediate",
        "execute",
        "isolate",
        "unisolate",
        "cleanup",
        "wipe",
        "shutdown",
        "reboot",
        "restart",
        "deploy",
        "disable",
    },
)
_WORD_SPLIT = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|[_\-\s]+")


def _static_response_names() -> FrozenSet[str]:
    from app.connectors.velociraptor.schema.artifacts import CommandArtifactsEnum
    from app.connectors.velociraptor.schema.artifacts import QuarantineArtifactsEnum
    from app.connectors.velociraptor.services.talon_catalogue import SCRIPT_ARTIFACTS

    names = {a.value for a in CommandArtifactsEnum} | {a.value for a in QuarantineArtifactsEnum} | set(SCRIPT_ARTIFACTS)
    return frozenset(n.lower() for n in names)


def _is_response(name: str) -> bool:
    lowered = name.lower()
    if lowered in _static_response_names() or ".remediation." in lowered:
        return True
    from app.connectors.velociraptor.services.talon_catalogue import (
        is_response_artifact,
    )

    return is_response_artifact(name)  # also the deployment's configured quarantine overrides


def _words(name: str) -> FrozenSet[str]:
    words = set()
    for segment in name.split("."):
        words.update(w.lower() for w in _WORD_SPLIT.split(segment) if w)
    return frozenset(words)


def collect_refusal(name: str) -> Optional[str]:
    """Why the read-only collect block must not start ``name`` (a fixed text), or ``None`` when it may."""
    from app.connectors.velociraptor.services.collection_policy import ANALYST_ARTIFACTS

    artifact = (name or "").strip()
    if not artifact:
        return None  # the block reports a missing artifact itself
    if _is_response(artifact):
        return RESPONSE_REFUSAL
    if artifact in ANALYST_ARTIFACTS:
        return None
    if artifact.split(".", 1)[0].lower() in _CHANGING_NAMESPACES or _words(artifact) & _CHANGING_WORDS:
        return STATE_CHANGE_REFUSAL
    return None


def is_collectable(name: str) -> bool:
    """True when the read-only collect block may start ``name``."""
    return bool((name or "").strip()) and collect_refusal(name) is None


def launch_collect_refusal(graph) -> Optional[str]:
    """The first refusal for a collect block whose artifact is written into the graph (a literal), so such
    a run never starts. An artifact bound to an upstream block's output is checked when the block runs."""
    for node in getattr(graph, "nodes", None) or []:
        if getattr(node, "type", None) != "velociraptor_collect":
            continue
        artifact = (getattr(node, "inputs", None) or {}).get("artifact_name")
        if isinstance(artifact, str):
            refusal = collect_refusal(artifact)
            if refusal:
                return refusal
    return None


# --- PB-12: parameter values sent exactly as written --------------------------------------------------------------------

#: PB-12: the refusal for a parameter an analyst may leave only at its default, whose value holds a VQL escape. Fixed text:
#: the value is never echoed (the parameter name is the artifact's own, checked against its definition by core).
LITERAL_DEFAULT_REFUSAL = (
    "Parameter {name} can only be left at the artifact's default; Velociraptor reads values exactly as written (no backslash escapes)"
)


def _is_escaped(value: str) -> bool:
    """Whether VQL's string unescaping would change ``value`` (a backslash escape, or text it refuses). Pure."""
    from fastapi import HTTPException

    from app.connectors.velociraptor.utils.validation import vql_string_literal_value

    try:
        return vql_string_literal_value(value) != value
    except (HTTPException, ValueError, TypeError):
        return True


def _held_safe(artifact: str, held: bool) -> Optional[FrozenSet[str]]:
    """The parameters an analyst may set freely on ``artifact`` when the caller is held to the analyst policy and the
    artifact is on its allowlist; ``None`` otherwise (core admits the caller, or refuses the artifact itself)."""
    if not held:
        return None
    from app.connectors.velociraptor.services.collection_policy import ANALYST_ARTIFACTS

    return ANALYST_ARTIFACTS.get(artifact)


def needs_defaults(artifact: str, requested: Optional[Dict[str, Any]], held: bool) -> bool:
    """PB-12: whether ``literal_parameter_plan`` needs the artifact's parameter defaults: a held caller sets a parameter
    outside the artifact's freely settable ones to a value holding a VQL escape. Pure."""
    safe = _held_safe(artifact, held)
    if safe is None:
        return False
    return any(name not in safe and isinstance(value, str) and _is_escaped(value) for name, value in (requested or {}).items())


def literal_parameter_plan(
    artifact: str,
    requested: Dict[str, Any],
    held: bool,
    defaults: Optional[Dict[str, Optional[str]]],
) -> Tuple[Dict[str, Any], Optional[str]]:
    """PB-12: the parameters a collect block sends with ``literal_values`` (exactly as written), and a refusal or ``None``.

    Core's analyst policy lets a held caller set a parameter outside the artifact's free ones only to its default, but
    compares the VQL-unescaped value (``collection_policy.parameter_violation``), while a literal start sends the value as
    written. So for such a parameter whose value holds an escape: when the value as written *is* the default it is
    dropped (Velociraptor applies the default itself); otherwise, or when the defaults couldn't be read, it is refused,
    so a value whose unescaped form is the default but whose written form isn't (``a\\bc`` against ``abc``) never
    runs. Every other value, and every value of a caller core doesn't hold, passes through unchanged for core to judge.
    Pure."""
    safe = _held_safe(artifact, held)
    kept: Dict[str, Any] = {}
    for name, value in (requested or {}).items():
        if safe is None or name in safe or not isinstance(value, str) or not _is_escaped(value):
            kept[name] = value
            continue
        if defaults is None or name not in defaults:
            return {}, LITERAL_DEFAULT_REFUSAL.format(name=name)
        default = defaults[name]
        if value != ("" if default is None else str(default)):
            return {}, LITERAL_DEFAULT_REFUSAL.format(name=name)
        # the written value is the default: leave it to Velociraptor
    return kept, None
