"""What the runner runs, found once at startup: Nmap and ProjectDiscovery's tools.

The image carries two copies of Nmap (README, "Nmap"): a plain ``nmap`` for version
detection and scripts, and a copy at NMAP_RAW carrying the ``cap_net_raw+eip`` file
capability for the SYN and UDP scans. The runner refuses to start without Nmap, or
without a way to open raw sockets, rather than fail every scan later. Running the
container as root with only ``NET_RAW`` also works (for Docker hosts that set
``no-new-privileges``): Nmap then needs no copy.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import struct
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from decimal import Decimal
from decimal import InvalidOperation
from pathlib import Path

from runner.settings import NMAP_RAW
from runner.settings import PD_TOOLS
from runner.settings import Settings

CAP_NET_RAW = 13
VFS_CAP_REVISION_MASK = 0xFF000000
VFS_CAP_REVISION_1 = 0x01000000
VFS_CAP_FLAGS_EFFECTIVE = 0x000001
NMAP_VERSION = re.compile(r"^Nmap version ([0-9][0-9A-Za-z.+-]{0,31})(?:\s|$)", re.MULTILINE)
TOOL_VERSION = re.compile(r"^[0-9][0-9A-Za-z.+-]{0,31}$")
VERSION_TIMEOUT_SECONDS = 30
# The Nmap versions CoPilot has tested the runner with (the lab checks of 17 December 2026):
# 7.993 built from source, recommended, and Debian 13's 7.95, the fallback. Script failure
# texts are known for these (runner/scripts.py, KNOWN_FAILURES). Any other version runs,
# with a warning.
TESTED_NMAP_VERSIONS = ("7.95", "7.993")


class ToolchainError(RuntimeError):
    """Why the runner can't start. Logged, never sent in an answer."""


@dataclass(frozen=True)
class Toolchain:
    # Version detection and scripts (unprivileged, ``--unprivileged -sT``).
    nmap_cmd: tuple[str, ...]
    # The SYN and UDP scans, which need raw sockets.
    nmap_raw_cmd: tuple[str, ...]
    nmap_version: str
    # "capability": nmap-raw's file capability; "root": the container runs as root with NET_RAW.
    raw_mode: str
    tools: dict[str, tuple[str, ...]]
    tool_versions: dict[str, str]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def public(self) -> dict:
        return {
            "nmap": {"version": self.nmap_version, "raw_mode": self.raw_mode},
            "tools": dict(self.tool_versions),
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class FileCapabilities:
    permitted: int
    effective: bool


def capability_set(status_text: str, name: str) -> int | None:
    """A capability set (``CapEff``, ``CapBnd``) from /proc/self/status, as an integer."""
    match = re.search(rf"^{name}:\s*([0-9a-fA-F]{{1,16}})\s*$", status_text, re.MULTILINE)
    return int(match.group(1), 16) if match else None


def no_new_privileges(status_text: str) -> bool:
    match = re.search(r"^NoNewPrivs:\s*([01])\s*$", status_text, re.MULTILINE)
    return bool(match and match.group(1) == "1")


def file_capabilities(raw: bytes | None) -> FileCapabilities | None:
    """The ``security.capability`` extended attribute (Linux's vfs_cap_data), read for its
    permitted set and its effective flag. None: no attribute, or one that can't be read."""
    if not raw or len(raw) < 12:
        return None
    (magic,) = struct.unpack_from("<I", raw, 0)
    revision = magic & VFS_CAP_REVISION_MASK
    permitted_low, _inheritable_low = struct.unpack_from("<II", raw, 4)
    permitted = permitted_low
    if revision != VFS_CAP_REVISION_1 and len(raw) >= 20:
        permitted_high, _inheritable_high = struct.unpack_from("<II", raw, 12)
        permitted |= permitted_high << 32
    return FileCapabilities(permitted=permitted, effective=bool(magic & VFS_CAP_FLAGS_EFFECTIVE))


def read_capability_xattr(path: str) -> bytes | None:
    try:
        return os.getxattr(path, "security.capability")
    except (AttributeError, OSError):
        return None


def has_net_raw(value: int | None) -> bool:
    return value is not None and bool(value >> CAP_NET_RAW & 1)


def carries_net_raw(path: str, read_xattr: Callable[[str], bytes | None] = read_capability_xattr) -> bool:
    """Whether a program carries ``cap_net_raw+eip``: in its permitted set, and effective.
    The image's build checks nmap-raw with this too (Dockerfile)."""
    caps = file_capabilities(read_xattr(path))
    return caps is not None and has_net_raw(caps.permitted) and caps.effective


def raw_socket_command(
    nmap_cmd: tuple[str, ...],
    raw_cmd: tuple[str, ...],
    *,
    euid: int,
    status_text: str,
    read_xattr: Callable[[str], bytes | None] = read_capability_xattr,
    executable: Callable[[str], bool] = lambda path: os.access(path, os.X_OK),
) -> tuple[str, tuple[str, ...]]:
    """How the runner gets raw sockets: ("root", plain nmap) or ("capability", nmap-raw)."""
    if euid == 0:
        if has_net_raw(capability_set(status_text, "CapEff")):
            return "root", nmap_cmd
        raise ToolchainError("The runner runs as root without NET_RAW: give the container cap_add: [NET_RAW].")
    if not executable(raw_cmd[0]):
        raise ToolchainError(
            f"{raw_cmd[0]} is missing or not executable: run the image as built, as its easm user (README, 'Nmap').",
        )
    if not carries_net_raw(raw_cmd[0], read_xattr):
        raise ToolchainError(
            f"{raw_cmd[0]} lacks the cap_net_raw+eip file capability, which this image gives it: "
            "it was lost on the way here (README, 'Nmap').",
        )
    if not has_net_raw(capability_set(status_text, "CapBnd")):
        raise ToolchainError("The container has no NET_RAW: give it cap_add: [NET_RAW].")
    if no_new_privileges(status_text):
        raise ToolchainError(
            "no-new-privileges is set, which cancels nmap-raw's file capability: exempt the runner, "
            "or run it as root with only NET_RAW (README, 'no-new-privileges').",
        )
    return "capability", raw_cmd


def nmap_version_from(output: str) -> str | None:
    match = NMAP_VERSION.search(output)
    return match.group(1) if match else None


async def read_nmap_version(nmap_cmd: tuple[str, ...], env: dict[str, str]) -> str | None:
    try:
        process = await asyncio.create_subprocess_exec(
            *nmap_cmd,
            "--version",
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        output, _ = await asyncio.wait_for(process.communicate(), VERSION_TIMEOUT_SECONDS)
    except (OSError, TimeoutError):
        return None
    if process.returncode != 0:
        return None
    return nmap_version_from(output[:65536].decode("utf-8", "replace"))


def version_number(version: str) -> Decimal | None:
    """Nmap's version as a number (7.993 comes after 7.95), its suffix (``SVN``) dropped."""
    match = re.match(r"^([0-9]+\.[0-9]+)", version)
    if not match:
        return None
    try:
        return Decimal(match.group(1))
    except InvalidOperation:
        return None


def version_warning(version: str) -> str | None:
    """``nmap_older_than_tested`` below the oldest tested version, ``nmap_untested_version``
    for any other version CoPilot hasn't tested, else None."""
    if version in TESTED_NMAP_VERSIONS:
        return None
    number = version_number(version)
    oldest = min(Decimal(tested) for tested in TESTED_NMAP_VERSIONS)
    if number is not None and number < oldest:
        return "nmap_older_than_tested"
    return "nmap_untested_version"


def manifest_versions(path: Path) -> dict[str, str]:
    """The tools' versions from the image's tools.json, which the build checked against
    each tool's own ``-version`` and its release checksum."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    versions = {}
    for tool, entry in (manifest.get("tools") or {}).items():
        version = entry.get("version") if isinstance(entry, dict) else None
        if tool in PD_TOOLS and isinstance(version, str) and TOOL_VERSION.match(version):
            versions[tool] = version
    return versions


def tool_env(settings: Settings, home: str) -> dict[str, str]:
    return {"PATH": settings.tool_path, "HOME": home, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", **settings.extra_env}


async def detect(settings: Settings) -> Toolchain:
    """Find Nmap, its version, a way to raw sockets and the ProjectDiscovery tools, or say
    why the runner can't start."""
    if settings.nmap_cmd:
        nmap_cmd = settings.nmap_cmd
    else:
        found = shutil.which("nmap", path=settings.tool_path)
        if not found:
            raise ToolchainError(
                "Nmap is not installed: this image was built without it. Use the published image, "
                "or build the Dockerfile's default target (README, 'Nmap').",
            )
        nmap_cmd = (found,)
    version = await read_nmap_version(nmap_cmd, tool_env(settings, str(settings.work_dir)))
    if version is None:
        raise ToolchainError("Nmap did not report its version: the image's Nmap doesn't run (README, 'Nmap').")
    try:
        status_text = Path("/proc/self/status").read_text(encoding="utf-8")
    except OSError:
        status_text = ""
    raw_mode, raw_cmd = raw_socket_command(nmap_cmd, settings.nmap_raw_cmd or (NMAP_RAW,), euid=os.geteuid(), status_text=status_text)
    warnings = []
    warning = version_warning(version)
    if warning:
        warnings.append(warning)
    if raw_mode == "capability" and has_net_raw(
        (file_capabilities(read_capability_xattr(nmap_cmd[0])) or FileCapabilities(0, False)).permitted,
    ):
        # Version detection and scripts parse what scanned hosts send: they should run without raw sockets.
        warnings.append("plain_nmap_has_capabilities")
    tools = {}
    for tool in PD_TOOLS:
        cmd = settings.tool_cmds.get(tool)
        if not cmd or not os.access(cmd[0], os.X_OK):
            raise ToolchainError(f"{tool} is missing from the image: rebuild it.")
        tools[tool] = cmd
    versions = manifest_versions(settings.tools_manifest)
    return Toolchain(
        nmap_cmd=nmap_cmd,
        nmap_raw_cmd=raw_cmd,
        nmap_version=version,
        raw_mode=raw_mode,
        tools=tools,
        tool_versions={tool: versions.get(tool, "unknown") for tool in PD_TOOLS},
        warnings=tuple(warnings),
    )
