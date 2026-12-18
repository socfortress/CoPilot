"""Install ProjectDiscovery's tools into the runner's image, checked.

The Dockerfile's ``tools`` stage runs it::

    python3 -I install_tools.py --manifest tools.json --arch amd64 --dest /opt/copilot-easm

For each tool in the manifest it downloads the tool's release zip from GitHub (the URL
must be the release's own), checks its SHA-256 against the manifest, takes out only the
binary and its licence, checks that the binary is a Linux program for the architecture
asked for, and that it says it is the manifest's version. Any difference stops the
build. It writes ``<dest>/tools/<tool>/<tool>``, the licence beside it, and
``<dest>/tools.json``, which the runner reads for the versions it reports.

Standard library only: it runs in the plain Python image, before anything is installed.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

TOOLS = ("subfinder", "dnsx", "cdncheck", "httpx", "tlsx")
# Docker's TARGETARCH, and the ELF machine each one runs.
ELF_MACHINES = {"amd64": 62, "arm64": 183}
LICENCE_NAMES = ("LICENSE.md", "LICENSE")
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
MAX_MEMBER_BYTES = 300 * 1024 * 1024
MAX_LICENCE_BYTES = 256 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 120
VERSION_TIMEOUT_SECONDS = 60
CHUNK = 1024 * 1024


class InstallError(RuntimeError):
    """Why the build stops."""


def release_url(tool: str, version: str, arch: str) -> str:
    return f"https://github.com/projectdiscovery/{tool}/releases/download/v{version}/{tool}_{version}_linux_{arch}.zip"


def checked_manifest(manifest: dict, arch: str) -> dict[str, dict]:
    """Each tool's version, licence, source, URL and SHA-256 for ``arch``, or InstallError."""
    if arch not in ELF_MACHINES:
        raise InstallError(f"unsupported architecture {arch!r}: expected one of {', '.join(ELF_MACHINES)}")
    tools = manifest.get("tools") if isinstance(manifest, dict) else None
    if not isinstance(tools, dict) or set(tools) != set(TOOLS):
        raise InstallError(f"the manifest must list exactly these tools: {', '.join(TOOLS)}")
    checked = {}
    for tool in TOOLS:
        entry = tools[tool]
        if not isinstance(entry, dict):
            raise InstallError(f"{tool}: not an object")
        version = entry.get("version")
        if not isinstance(version, str) or not VERSION.match(version):
            raise InstallError(f"{tool}: the version must look like 1.2.3")
        licence = entry.get("licence")
        if not isinstance(licence, str) or not licence.strip():
            raise InstallError(f"{tool}: the licence is missing")
        source = "https://github.com/projectdiscovery/" + tool
        if entry.get("source") != source:
            raise InstallError(f"{tool}: the source must be {source}")
        asset = (entry.get("assets") or {}).get(arch)
        if not isinstance(asset, dict):
            raise InstallError(f"{tool}: no asset for {arch}")
        url = asset.get("url")
        if url != release_url(tool, version, arch):
            raise InstallError(f"{tool}: the {arch} URL must be {release_url(tool, version, arch)}")
        sha256 = asset.get("sha256")
        if not isinstance(sha256, str) or not SHA256.match(sha256):
            raise InstallError(f"{tool}: the {arch} SHA-256 must be 64 lowercase hex characters")
        checked[tool] = {"version": version, "licence": licence, "source": entry["source"], "url": url, "sha256": sha256}
    return checked


def download(url: str, target: Path) -> str:
    """Save ``url`` to ``target`` and answer its SHA-256. GitHub redirects a release asset
    to its storage host; the checksum, not the host, is what the build trusts."""
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(url, headers={"User-Agent": "copilot-easm-build"})
    with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response, target.open("wb") as handle:
        while True:
            chunk = response.read(CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                raise InstallError(f"{url}: larger than {MAX_DOWNLOAD_BYTES} bytes")
            digest.update(chunk)
            handle.write(chunk)
    return digest.hexdigest()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _regular_member(archive: zipfile.ZipFile, name: str, limit: int) -> zipfile.ZipInfo | None:
    """The archive's top-level regular file ``name``: one entry at most, no link, within ``limit``."""
    matches = [info for info in archive.infolist() if info.filename == name]
    if not matches:
        return None
    if len(matches) > 1:
        raise InstallError(f"the archive holds {name} more than once")
    info = matches[0]
    # Unix archives carry the file type in the top bits; others carry none (0).
    file_type = stat.S_IFMT(info.external_attr >> 16)
    if info.is_dir() or (file_type and file_type != stat.S_IFREG):
        raise InstallError(f"{name} in the archive is not a regular file")
    if info.file_size > limit:
        raise InstallError(f"{name} in the archive is larger than {limit} bytes")
    return info


def _copy_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path, limit: int, mode: int) -> None:
    """Write one member to a path the script chose (never one from the archive), at most ``limit`` bytes."""
    written = 0
    with archive.open(info) as source, target.open("wb") as handle:
        while True:
            chunk = source.read(CHUNK)
            if not chunk:
                break
            written += len(chunk)
            if written > limit:
                raise InstallError(f"{info.filename} in the archive is larger than {limit} bytes")
            handle.write(chunk)
    target.chmod(mode)


def extract(zip_path: Path, tool: str, target_dir: Path) -> tuple[Path, Path]:
    """Take the binary and the licence out of a release zip; leave everything else."""
    with zipfile.ZipFile(zip_path) as archive:
        binary = _regular_member(archive, tool, MAX_MEMBER_BYTES)
        if binary is None:
            raise InstallError(f"{tool}: the archive has no {tool} binary at its top level")
        licence = None
        for name in LICENCE_NAMES:
            licence = _regular_member(archive, name, MAX_LICENCE_BYTES)
            if licence is not None:
                break
        if licence is None:
            raise InstallError(f"{tool}: the archive has no licence file")
        binary_path = target_dir / tool
        licence_path = target_dir / licence.filename
        _copy_member(archive, binary, binary_path, MAX_MEMBER_BYTES, 0o755)
        _copy_member(archive, licence, licence_path, MAX_LICENCE_BYTES, 0o644)
    return binary_path, licence_path


def check_elf(path: Path, arch: str) -> None:
    """A 64-bit little-endian Linux program for ``arch``: under QEMU a wrong one would still run."""
    with path.open("rb") as handle:
        header = handle.read(20)
    if len(header) < 20 or header[:4] != b"\x7fELF" or header[4] != 2 or header[5] != 1:
        raise InstallError(f"{path.name}: not a 64-bit little-endian ELF program")
    machine = int.from_bytes(header[18:20], "little")
    if machine != ELF_MACHINES[arch]:
        raise InstallError(f"{path.name}: built for ELF machine {machine}, not {arch}")


def version_matches(output: str, version: str) -> bool:
    """ProjectDiscovery's tools print ``Current Version: v2.17.0``, ``Current version: v1.4.0``
    or ``Current Version: 1.3.1`` (with colours), to stdout or stderr."""
    pattern = re.compile(rf"\bCurrent version: v?{re.escape(version)}(?![0-9A-Za-z.+-])", re.IGNORECASE)
    return bool(pattern.search(ANSI.sub("", output)))


def check_version(binary: Path, version: str) -> None:
    """Run ``<tool> -version -duc`` (no update check) in an empty home, and read its version."""
    with tempfile.TemporaryDirectory(prefix="pd-home-") as home:
        try:
            result = subprocess.run(
                [str(binary), "-version", "-duc"],
                env={"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8"},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=VERSION_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise InstallError(f"{binary.name}: could not run it to read its version ({type(error).__name__})") from error
    output = (result.stdout + result.stderr)[:65536].decode("utf-8", "replace")
    if result.returncode != 0 or not version_matches(output, version):
        raise InstallError(f"{binary.name}: did not report version {version} (exit {result.returncode})")


def install(manifest_path: Path, arch: str, dest: Path, *, fetch=download, run_version_check=check_version) -> dict:
    """Install every tool under ``dest``; answer the manifest written to ``dest/tools.json``."""
    tools = checked_manifest(json.loads(manifest_path.read_text(encoding="utf-8")), arch)
    tools_dir = dest / "tools"
    if tools_dir.exists():
        raise InstallError(f"{tools_dir} already exists")
    tools_dir.mkdir(parents=True, mode=0o755)
    try:
        installed = _install_all(tools, arch, tools_dir, fetch, run_version_check)
    except BaseException:
        # Nothing half-installed survives a failure: only what this run created goes.
        shutil.rmtree(tools_dir, ignore_errors=True)
        raise
    result = {"tools": installed}
    (dest / "tools.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(dest / "tools.json", 0o644)
    return result


def _install_all(tools: dict[str, dict], arch: str, tools_dir: Path, fetch, run_version_check) -> dict:
    installed = {}
    with tempfile.TemporaryDirectory(prefix="pd-download-") as scratch:
        for tool, entry in tools.items():
            zip_path = Path(scratch) / f"{tool}.zip"
            sha256 = fetch(entry["url"], zip_path)
            if sha256 != entry["sha256"]:
                raise InstallError(f"{tool}: SHA-256 {sha256} is not the manifest's {entry['sha256']}")
            target_dir = tools_dir / tool
            target_dir.mkdir(mode=0o755)
            binary, licence = extract(zip_path, tool, target_dir)
            check_elf(binary, arch)
            run_version_check(binary, entry["version"])
            installed[tool] = {
                "version": entry["version"],
                "licence": entry["licence"],
                "licence_file": licence.name,
                "source": entry["source"],
                "url": entry["url"],
                "sha256": entry["sha256"],
                "arch": arch,
            }
            print(f"{tool} {entry['version']} ({arch}): checksum, program and version checked", flush=True)
    return installed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--arch", required=True, help="Docker's TARGETARCH: amd64 or arm64")
    parser.add_argument("--dest", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        install(args.manifest, args.arch, args.dest)
    except (InstallError, OSError, ValueError, zipfile.BadZipFile, http.client.HTTPException) as error:
        print(f"install_tools: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
