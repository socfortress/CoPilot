"""The image's build scripts: build/install_tools.py and build/check_no_nmap.py."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import json
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from runner.settings import PD_TOOLS
from runner.toolchain import manifest_versions

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"easm_build_{name}", BUILD / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


install_tools = load("install_tools")
check_no_nmap = load("check_no_nmap")

MANIFEST = json.loads((ROOT / "tools.json").read_text(encoding="utf-8"))
ELF_AMD64 = b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + (62).to_bytes(2, "little") + b"\x00" * 44
ELF_ARM64 = b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + (183).to_bytes(2, "little") + b"\x00" * 44


def release_zip(tool: str, *, binary: bytes = ELF_AMD64, licence_name: str = "LICENSE.md", extra: dict | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(tool, binary)
        if licence_name:
            archive.writestr(licence_name, "MIT License\n")
        archive.writestr("README.md", "readme\n")
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return buffer.getvalue()


def manifest_for(zips: dict[str, bytes], arch: str = "amd64") -> dict:
    """The repository's manifest, with each tool's checksum swapped for its test archive's."""
    manifest = copy.deepcopy(MANIFEST)
    for tool, data in zips.items():
        manifest["tools"][tool]["assets"][arch]["sha256"] = hashlib.sha256(data).hexdigest()
    return manifest


def fake_fetch(zips: dict[str, bytes]):
    def fetch(url: str, target: Path) -> str:
        tool = url.rsplit("/", 1)[1].split("_", 1)[0]
        target.write_bytes(zips[tool])
        return hashlib.sha256(zips[tool]).hexdigest()

    return fetch


def write_manifest(tmp_path: Path, manifest: dict) -> Path:
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


# --- the manifest ------------------------------------------------------------------


def test_the_manifest_lists_the_tools_the_runner_runs():
    assert tuple(MANIFEST["tools"]) == PD_TOOLS == install_tools.TOOLS
    for arch in ("amd64", "arm64"):
        checked = install_tools.checked_manifest(MANIFEST, arch)
        assert {entry["licence"] for entry in checked.values()} == {"MIT"}


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda m: m["tools"].pop("tlsx"), "exactly these tools"),
        (lambda m: m["tools"].update(nuclei={}), "exactly these tools"),
        (lambda m: m["tools"]["httpx"].update(version="1.13"), "version"),
        (lambda m: m["tools"]["httpx"].update(licence=" "), "licence"),
        (lambda m: m["tools"]["httpx"].update(source="https://github.com/someone/httpx"), "source"),
        (lambda m: m["tools"]["httpx"]["assets"].pop("amd64"), "no asset"),
        (
            lambda m: m["tools"]["httpx"]["assets"]["amd64"].update(url="https://example.com/httpx_1.13.1_linux_amd64.zip"),
            "URL must be",
        ),
        (lambda m: m["tools"]["httpx"]["assets"]["amd64"].update(sha256="ABC"), "SHA-256"),
    ],
)
def test_a_manifest_that_strays_is_refused(change, message):
    manifest = copy.deepcopy(MANIFEST)
    change(manifest)
    with pytest.raises(install_tools.InstallError, match=message):
        install_tools.checked_manifest(manifest, "amd64")


def test_only_the_two_architectures_are_known():
    with pytest.raises(install_tools.InstallError, match="unsupported architecture"):
        install_tools.checked_manifest(MANIFEST, "")
    with pytest.raises(install_tools.InstallError, match="unsupported architecture"):
        install_tools.checked_manifest(MANIFEST, "386")


# --- installing ----------------------------------------------------------------------


def test_install_takes_the_binary_and_the_licence_and_writes_what_the_runner_reads(tmp_path):
    zips = {tool: release_zip(tool, licence_name="LICENSE" if tool == "tlsx" else "LICENSE.md") for tool in PD_TOOLS}
    checked = []
    dest = tmp_path / "opt"
    result = install_tools.install(
        write_manifest(tmp_path, manifest_for(zips)),
        "amd64",
        dest,
        fetch=fake_fetch(zips),
        run_version_check=lambda binary, version: checked.append((binary.name, version)),
    )
    assert [name for name, _ in checked] == list(PD_TOOLS)
    for tool in PD_TOOLS:
        tool_dir = dest / "tools" / tool
        licence = "LICENSE" if tool == "tlsx" else "LICENSE.md"
        assert sorted(path.name for path in tool_dir.iterdir()) == sorted([tool, licence])
        assert stat.S_IMODE((tool_dir / tool).stat().st_mode) == 0o755
        assert stat.S_IMODE((tool_dir / licence).stat().st_mode) == 0o644
        assert result["tools"][tool]["licence_file"] == licence
    assert manifest_versions(dest / "tools.json") == {tool: MANIFEST["tools"][tool]["version"] for tool in PD_TOOLS}


def test_a_checksum_that_differs_stops_the_build_and_leaves_nothing(tmp_path):
    zips = {tool: release_zip(tool) for tool in PD_TOOLS}
    manifest = manifest_for(zips)
    zips["dnsx"] = release_zip("dnsx", extra={"other": b"x"})
    dest = tmp_path / "opt"
    with pytest.raises(install_tools.InstallError, match="dnsx: SHA-256"):
        install_tools.install(write_manifest(tmp_path, manifest), "amd64", dest, fetch=fake_fetch(zips), run_version_check=lambda *_: None)
    assert not (dest / "tools").exists()
    assert not (dest / "tools.json").exists()


def test_an_existing_tools_directory_is_never_touched(tmp_path):
    dest = tmp_path / "opt"
    (dest / "tools").mkdir(parents=True)
    (dest / "tools" / "keep").write_text("mine")
    with pytest.raises(install_tools.InstallError, match="already exists"):
        install_tools.install(write_manifest(tmp_path, MANIFEST), "amd64", dest, fetch=None, run_version_check=None)
    assert (dest / "tools" / "keep").read_text() == "mine"


def test_a_binary_for_another_architecture_is_refused(tmp_path):
    zips = {tool: release_zip(tool, binary=ELF_ARM64) for tool in PD_TOOLS}
    with pytest.raises(install_tools.InstallError, match="not amd64"):
        install_tools.install(
            write_manifest(tmp_path, manifest_for(zips)),
            "amd64",
            tmp_path / "opt",
            fetch=fake_fetch(zips),
            run_version_check=lambda *_: None,
        )


@pytest.mark.parametrize(
    "build, message",
    [
        (lambda: release_zip("httpx", binary=b"#!/bin/sh\necho hi\n"), "not a 64-bit"),
        (lambda: release_zip("httpx", licence_name=""), "no licence"),
        (lambda: _zip({"bin/httpx": ELF_AMD64, "LICENSE.md": b"MIT"}), "no httpx binary"),
        (lambda: _zip({"../httpx": ELF_AMD64, "LICENSE.md": b"MIT"}), "no httpx binary"),
        (lambda: _zip({"httpx": ELF_AMD64, "LICENSE.md": b"MIT"}, links={"httpx"}), "not a regular file"),
    ],
)
def test_an_archive_that_is_not_a_plain_release_is_refused(tmp_path, build, message):
    target = tmp_path / "out"
    target.mkdir()
    archive = tmp_path / "httpx.zip"
    archive.write_bytes(build())
    with pytest.raises(install_tools.InstallError, match=message):
        binary, _ = install_tools.extract(archive, "httpx", target)
        install_tools.check_elf(binary, "amd64")
    assert not (tmp_path / "httpx").exists()


def _zip(members: dict[str, bytes], links: set[str] = frozenset()) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            if name in links:
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, data)
    return buffer.getvalue()


@pytest.mark.parametrize(
    "output, version",
    [
        ("[\x1b[34mINF\x1b[0m] Current Version: v2.17.0\n[INF] Subfinder Config Directory: /home/x\n", "2.17.0"),
        ("  projectdiscovery.io\n\n[\x1b[34mINF\x1b[0m] Current Version: 1.3.1\n", "1.3.1"),
        ("[\x1b[34mINF\x1b[0m] Current version: v1.4.0\n", "1.4.0"),
        ("[INF] Current Version: v1.13.1\n", "1.13.1"),
        ("   |_| |____|___/_/\\_\\\tv1.5.0\n[INF] Current version: v1.5.0\n", "1.5.0"),
    ],
)
def test_each_tools_version_line_is_read(output, version):
    assert install_tools.version_matches(output, version)


@pytest.mark.parametrize("output", ["[INF] Current Version: v1.13.10\n", "[INF] Current Version: v1.13.1-dev\n", "httpx v1.13.1\n", ""])
def test_a_different_or_missing_version_is_not_taken(output):
    assert not install_tools.version_matches(output, "1.13.1")


def test_the_version_check_runs_the_program_in_an_empty_home(tmp_path):
    script = tmp_path / "httpx"
    script.write_text('#!/bin/sh\n[ "$1 $2" = "-version -duc" ] || exit 9\necho "[INF] Current Version: v1.13.1 $HOME" >&2\n')
    script.chmod(0o755)
    install_tools.check_version(script, "1.13.1")
    with pytest.raises(install_tools.InstallError, match="did not report version 1.13.2"):
        install_tools.check_version(script, "1.13.2")


# --- no part of Nmap ------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "usr/local/bin/nmap",
        "/usr/bin/nmap",
        "usr/local/libexec/copilot-easm/nmap-raw",
        "usr/local/share/nmap/nmap-services",
        "usr/share/nmap/scripts/http-title.nse",
        "usr/share/nmap/nselib/",
        "usr/share/nmap/nse_main.lua",
        "usr/share/man/man1/nmap.1.gz",
        "usr/share/doc/nmap-common/copyright",
        "usr/bin/ncat",
        "usr/bin/nping",
        "var/lib/dpkg/info/nmap-common.list",
        "opt/NMAP",
    ],
)
def test_any_part_of_nmap_is_found(path):
    assert check_no_nmap.is_nmap_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "opt/easm-runner/runner/nmap_xml.py",
        "opt/easm-runner/runner/__pycache__/nmap_xml.cpython-312.pyc",
        "opt/copilot-easm/tools/httpx/httpx",
        "usr/lib/python3.12/ssl.py",
        "usr/local/libexec/copilot-easm/",
    ],
)
def test_the_runners_own_files_are_not_nmap(path):
    assert not check_no_nmap.is_nmap_path(path)


def test_the_runner_package_itself_passes():
    found, seen = check_no_nmap.find_nmap(check_no_nmap.walk(str(ROOT / "runner")))
    assert found == []
    assert seen > 10


def test_both_ways_of_looking_report_what_they_find(tmp_path, capsys):
    (tmp_path / "usr" / "share" / "nmap").mkdir(parents=True)
    (tmp_path / "usr" / "share" / "nmap" / "nmap-os-db").write_text("x")
    (tmp_path / "opt").mkdir()
    (tmp_path / "opt" / "ok.txt").write_text("x")
    assert check_no_nmap.main(["--root", str(tmp_path)]) == 1
    assert "nmap-os-db" in capsys.readouterr().err
    listing = tmp_path / "listing.txt"
    listing.write_text("opt/\nopt/ok.txt\n", encoding="utf-8")
    assert check_no_nmap.main(["--list", str(listing)]) == 0
    result = subprocess.run(
        [sys.executable, "-I", str(BUILD / "check_no_nmap.py"), "--list", "-"],
        input="usr/\nusr/bin/\nusr/bin/nmap\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "usr/bin/nmap" in result.stderr


def test_a_listing_that_failed_is_not_a_pass(tmp_path, capsys):
    listing = tmp_path / "listing.txt"
    listing.write_text("", encoding="utf-8")
    assert check_no_nmap.main(["--list", str(listing)]) == 0
    assert check_no_nmap.main(["--list", str(listing), "--min-paths", "1000"]) == 1
    assert "the listing failed" in capsys.readouterr().err
