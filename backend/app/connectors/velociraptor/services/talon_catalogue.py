"""The Velociraptor artifacts CoPilot collects for Talon v2 (talon-analyst D74; plan EA-4, EA-4b).

**This must match talon-analyst's chat catalogue** (``talon.endpoint_catalogue.CATALOGUE``, reviewed
in its PRs): every artifact name, the parameters the model may set, and the parameters its catalogue
pins with their values. A change there needs the same change here, or CoPilot refuses the proposal.
Mirrored from talon-analyst ``main`` at ``fb6991e``.

A Talon collection (an approved ``collect_artifact``) names an artifact here, exactly as written,
sets only its settable parameters, and sends every pinned parameter at its pinned value.

``LEVEL_2_ARTIFACTS`` are the other catalogue entries: what automation level 2 may collect
(talon-analyst plan AP-6a, SPEC D105), **by name only**, at the catalogue's pins and with nothing
settable (``level_2_violation``), once an admin approved the artifact for the deployment and listed
it in the customer's policy (``talon_collections``, ``talon_automation``).

``TALON_AUTO_RUN`` is the stricter **auto-run subset** (talon-analyst ``AUTO_RUN``, D77; plan EA-4b):
what an investigation collects without an approval, as the Talon service account, through
``POST /api/artifacts/collect/start``. Each entry is a ``TALON_CATALOGUE`` entry with nothing
settable (the model picks a kind, never a parameter) and the same pins, which turn the upload and
hashing switches off. The service account is held to the admin's allowlist of these names
(``talon_collections``), checked by ``auto_run_violation``. CoPilot's analyst allowlist
(``collection_policy.ANALYST_ARTIFACTS``) is a different list, for people: it isn't used here, and
admins and responders, who approve Talon's proposals, aren't held to it. Two further layers apply on
top: no command, script, quarantine or remediation artifact (``is_response_artifact``), and the
artifact and its dependencies must resolve to Velociraptor's built-in definitions in the host's org
(``collection_policy.enforce_built_in_definitions``).
"""
from dataclasses import dataclass
from dataclasses import field
from types import MappingProxyType
from typing import Collection
from typing import FrozenSet
from typing import Mapping
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.connectors.velociraptor.schema.artifacts import CommandArtifactsEnum
from app.connectors.velociraptor.schema.artifacts import QuarantineArtifactsEnum

OFF = "N"  # how talon-analyst sends a Velociraptor bool switch off


@dataclass(frozen=True)
class TalonArtifact:
    """One catalogue entry: what the model may set, and what is always sent."""

    settable: FrozenSet[str] = frozenset()
    pinned: Mapping[str, str] = field(default_factory=dict)


def _entry(settable: Sequence[str] = (), pinned: Optional[Mapping[str, str]] = None) -> TalonArtifact:
    return TalonArtifact(frozenset(settable), MappingProxyType(dict(pinned or {})))


TALON_CATALOGUE: Mapping[str, TalonArtifact] = MappingProxyType(
    {
        # --- Windows ---
        "Windows.System.Pslist": _entry(
            ("ProcessRegex", "PidRegex", "ExePathRegex", "CommandLineRegex", "UsernameRegex", "UntrustedAuthenticode"),
        ),
        "Windows.Network.Netstat": _entry(),
        "Windows.Network.NetstatEnriched": _entry(
            ("IPRegex", "PortRegex", "ProcessNameRegex", "ProcessPathRegex", "CommandLineRegex", "UsernameRegex"),
            {"DumpProcess": OFF, "KillProcess": OFF},
        ),
        "Windows.System.Services": _entry(("NameRegex", "DisplayNameRegex", "PathNameRegex", "Calculate_hashes", "CertificateInfo")),
        "Windows.System.TaskScheduler": _entry(("Username",), {"AlsoUpload": OFF, "UploadCommands": OFF}),
        "Windows.Sys.StartupItems": _entry((), {"AlsoUpload": OFF}),
        "Windows.Persistence.PermanentWMIEvents": _entry(("AllRootNamespaces",)),
        "Windows.System.DNSCache": _entry(),
        "Windows.Sys.Users": _entry(),
        "Windows.Forensics.Prefetch": _entry(("binaryRegex", "hashRegex", "IncludeFilesAccessed")),
        "Windows.EventLogs.EvtxHunter": _entry(("IocRegex", "WhitelistRegex", "PathRegex", "ChannelRegex", "ProviderRegex", "IdRegex")),
        # --- Linux ---
        "Linux.Sys.Pslist": _entry(("processRegex",)),
        "Linux.Network.Netstat": _entry(("StateRegex",)),
        "Linux.Sys.Users": _entry(),
        "Linux.Sys.LastUserLogin": _entry(("recent_x_days", "MaxCount", "excluded_users")),
        "Linux.Ssh.AuthorizedKeys": _entry((), {"AlsoUpload": OFF}),
        "Linux.Syslog.SSHLogin": _entry(),
    },
)

#: The auto-run subset (talon-analyst ``talon.endpoint_catalogue.AUTO_RUN``, mirrored from its ``main``
#: at ``690d55f``): process, network, service, scheduled-task and startup state, read-only, nothing
#: settable, the upload and hashing switches pinned off. Linux has processes and network only.
TALON_AUTO_RUN: Mapping[str, TalonArtifact] = MappingProxyType(
    {
        "Windows.System.Pslist": _entry(),
        "Linux.Sys.Pslist": _entry(),
        "Windows.Network.Netstat": _entry(),
        "Linux.Network.Netstat": _entry(),
        "Windows.System.Services": _entry((), {"Calculate_hashes": OFF, "CertificateInfo": OFF}),
        "Windows.System.TaskScheduler": _entry((), {"AlsoUpload": OFF, "UploadCommands": OFF}),
        "Windows.Sys.StartupItems": _entry((), {"AlsoUpload": OFF}),
    },
)

#: Automation level 2's artifacts (talon-analyst plan AP-6a, SPEC D105 b): every catalogue entry outside
#: the auto-run subset, ``Windows.Network.NetstatEnriched`` included (its ``DumpProcess`` and ``KillProcess``
#: pinned off). CoPilot classifies these as level 2 (``talon_automation.classify``).
LEVEL_2_ARTIFACTS: FrozenSet[str] = frozenset(name for name in TALON_CATALOGUE if name not in TALON_AUTO_RUN)

#: Artifacts that take code, a script or a VQL query.
SCRIPT_ARTIFACTS = frozenset(
    {"Windows.Execute.RemotePowerShellScript", "Linux.Execute.RemoteBashScript", "Generic.Client.VQL", "Windows.System.VBScript"},
)


def is_response_artifact(name: str) -> bool:
    """A command, script, quarantine (the configured overrides included) or remediation artifact:
    never a Talon collection, whatever the catalogue says. A command is ``endpoint_command`` (its
    own card and its hashed audit) and quarantine is ``quarantine_host``."""
    from app.connectors.velociraptor.services.artifacts import (
        resolve_quarantine_artifact,
    )

    quarantine = {a.value for a in QuarantineArtifactsEnum} | {resolve_quarantine_artifact(a.value) for a in QuarantineArtifactsEnum}
    commands = {a.value for a in CommandArtifactsEnum}
    return name in commands | SCRIPT_ARTIFACTS | quarantine or ".remediation." in name.lower()


def catalogue_violation(
    name: str,
    parameters: Sequence[Tuple[str, str]],
    catalogue: Mapping[str, TalonArtifact] = TALON_CATALOGUE,
    label: str = "collection",
) -> Optional[str]:
    """Why a Talon collection of ``name`` with ``parameters`` (``(key, value)`` pairs, each key
    once) isn't one CoPilot runs from ``catalogue``, or None."""
    entry = catalogue.get(name)
    if entry is None or is_response_artifact(name):
        return f"not an artifact in Talon's {label} catalogue"
    given = dict(parameters)
    for key in given:
        if key not in entry.settable and key not in entry.pinned:
            return f"parameter {key} can't be set for {name}"
    for key, value in entry.pinned.items():
        if given.get(key) != value:
            return f"parameter {key} must be sent as {value} for {name}"
    return None


def level_2_violation(name: str, parameters: Sequence[Tuple[str, str]]) -> Optional[str]:
    """Why the Talon service account may not start ``name`` with ``parameters`` at automation level 2,
    or None (talon-analyst SPEC D105 a): a catalogue artifact outside the auto-run subset, sent with
    exactly its pins and nothing else. Its settable parameters stay a person's: chat's approved
    collections set them, level 2 never does."""
    entry = TALON_CATALOGUE.get(name)
    if entry is None or name not in LEVEL_2_ARTIFACTS:
        return "not a level-2 artifact in Talon's catalogue"
    return catalogue_violation(name, parameters, {name: TalonArtifact(frozenset(), entry.pinned)}, "level-2")


def auto_run_violation(name: str, parameters: Sequence[Tuple[str, str]], allowed: Collection[str]) -> Optional[str]:
    """Why the Talon service account may not start ``name`` with ``parameters`` on the start route,
    or None: it must be on the admin's allowlist (``allowed``, auto-run names only), an auto-run
    artifact, and sent with exactly its pins (nothing else is settable)."""
    if name not in allowed or name not in TALON_AUTO_RUN:
        return "not an artifact on the Talon service account's allowlist"
    return catalogue_violation(name, parameters, TALON_AUTO_RUN, "auto-run")


__all__ = [
    "LEVEL_2_ARTIFACTS",
    "OFF",
    "SCRIPT_ARTIFACTS",
    "TALON_AUTO_RUN",
    "TALON_CATALOGUE",
    "TalonArtifact",
    "auto_run_violation",
    "catalogue_violation",
    "is_response_artifact",
    "level_2_violation",
]
