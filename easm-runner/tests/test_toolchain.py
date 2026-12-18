"""Finding Nmap, its raw sockets and the tools at startup, and the settings read from the environment."""

import asyncio
import json
import os
import struct
import sys
from dataclasses import replace

import pytest

from runner import toolchain
from runner.settings import DEFAULT_USER_AGENT
from runner.settings import Settings
from runner.toolchain import ToolchainError
from runner.toolchain import file_capabilities
from runner.toolchain import raw_socket_command
from tests.support import nmap_command

NMAP = ("/usr/local/bin/nmap",)
RAW = ("/usr/local/libexec/copilot-easm/nmap-raw",)
NET_RAW = 1 << 13
# /proc/self/status of a container with only NET_RAW added, without no-new-privileges.
STATUS = "Name:\tpython\nCapEff:\t0000000000000000\nCapBnd:\t0000000000002000\nNoNewPrivs:\t0\n"


def xattr(permitted=NET_RAW, effective=True, revision=2):
    magic = (revision << 24) | (1 if effective else 0)
    if revision == 1:
        return struct.pack("<III", magic, permitted & 0xFFFFFFFF, 0)
    data = struct.pack("<IIIII", magic, permitted & 0xFFFFFFFF, 0, permitted >> 32, 0)
    return data + (struct.pack("<I", 0) if revision == 3 else b"")


def choose(status=STATUS, euid=1000, cap=None, executable=True):
    return raw_socket_command(NMAP, RAW, euid=euid, status_text=status, read_xattr=lambda _path: cap, executable=lambda _path: executable)


@pytest.mark.parametrize("revision", [1, 2, 3])
def test_the_capability_attribute_is_read_in_every_revision(revision):
    caps = file_capabilities(xattr(revision=revision))
    assert caps.permitted == NET_RAW and caps.effective
    assert not file_capabilities(xattr(effective=False, revision=revision)).effective
    assert file_capabilities(None) is None
    assert file_capabilities(b"\x00" * 4) is None


def test_nmap_raw_with_its_capability_gives_raw_sockets():
    assert choose(cap=xattr()) == ("capability", RAW)


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"executable": False, "cap": xattr()}, "missing or not executable"),
        ({"cap": None}, "lacks the cap_net_raw"),
        ({"cap": xattr(effective=False)}, "lacks the cap_net_raw"),
        ({"cap": xattr(permitted=1 << 12)}, "lacks the cap_net_raw"),
        ({"cap": xattr(), "status": STATUS.replace("0000000000002000", "0000000000000000")}, "no NET_RAW"),
        ({"cap": xattr(), "status": STATUS.replace("NoNewPrivs:\t0", "NoNewPrivs:\t1")}, "no-new-privileges"),
    ],
)
def test_the_runner_says_why_it_has_no_raw_sockets(kwargs, message):
    with pytest.raises(ToolchainError, match=message):
        choose(**kwargs)


def test_the_build_checks_nmap_raws_capability_as_startup_does():
    assert toolchain.carries_net_raw(RAW[0], lambda _path: xattr())
    assert not toolchain.carries_net_raw(RAW[0], lambda _path: None)
    assert not toolchain.carries_net_raw(RAW[0], lambda _path: xattr(effective=False))
    assert not toolchain.carries_net_raw(RAW[0], lambda _path: xattr(permitted=1 << 12))


def test_root_with_net_raw_uses_plain_nmap():
    status = STATUS.replace("CapEff:\t0000000000000000", "CapEff:\t0000000000002000")
    assert choose(euid=0, status=status) == ("root", NMAP)
    with pytest.raises(ToolchainError, match="without NET_RAW"):
        choose(euid=0)


@pytest.mark.parametrize(
    "output, version",
    [
        ("Nmap version 7.993 ( https://nmap.org )\nPlatform: x86_64-pc-linux-gnu\n", "7.993"),
        ("Nmap version 7.95SVN ( https://nmap.org )\n", "7.95SVN"),
        ("nmap 7.95\n", None),
        ("Nmap version ; rm -rf /\n", None),
    ],
)
def test_the_nmap_version_is_read_from_its_own_words(output, version):
    assert toolchain.nmap_version_from(output) == version


def test_a_version_is_read_by_running_nmap(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    assert asyncio.run(toolchain.read_nmap_version(nmap_command(), env)) == "7.993"
    assert asyncio.run(toolchain.read_nmap_version((str(tmp_path / "nothing"),), env)) is None
    assert asyncio.run(toolchain.read_nmap_version((sys.executable, "-c", "import sys; sys.exit(3)"), env)) is None


def test_tool_versions_come_from_the_images_manifest(tmp_path):
    manifest = tmp_path / "tools.json"
    manifest.write_text(
        json.dumps(
            {
                "tools": {
                    "httpx": {"version": "1.13.1"},
                    "tlsx": {"version": "1.5.0; echo"},
                    "nuclei": {"version": "3.0.0"},
                    "dnsx": "1.3.1",
                },
            },
        ),
    )
    assert toolchain.manifest_versions(manifest) == {"httpx": "1.13.1"}
    assert toolchain.manifest_versions(tmp_path / "missing.json") == {}


def test_detect_finds_every_tool(settings, monkeypatch):
    monkeypatch.setattr(toolchain, "raw_socket_command", lambda nmap, raw, **_: ("capability", raw))
    settings.tools_manifest.write_text(json.dumps({"tools": {"subfinder": {"version": "2.17.0"}}}))
    found = asyncio.run(toolchain.detect(settings))
    assert found.nmap_version == "7.993"
    assert found.raw_mode == "capability"
    assert found.nmap_raw_cmd == settings.nmap_raw_cmd
    assert found.tool_versions == {"subfinder": "2.17.0", "dnsx": "unknown", "cdncheck": "unknown", "httpx": "unknown", "tlsx": "unknown"}
    assert found.public()["nmap"] == {"version": "7.993", "raw_mode": "capability"}


def test_detect_refuses_a_missing_tool(settings, monkeypatch, tmp_path):
    monkeypatch.setattr(toolchain, "raw_socket_command", lambda nmap, raw, **_: ("capability", raw))
    settings = replace(settings, tool_cmds={**settings.tool_cmds, "tlsx": (str(tmp_path / "nothing"),)})
    with pytest.raises(ToolchainError, match="tlsx is missing"):
        asyncio.run(toolchain.detect(settings))


def test_detect_refuses_an_nmap_that_reports_no_version(settings, tmp_path):
    settings = replace(settings, nmap_cmd=(sys.executable, "-c", "print('hello')"))
    with pytest.raises(ToolchainError, match="did not report its version"):
        asyncio.run(toolchain.detect(settings))


@pytest.mark.parametrize(
    "version, warning",
    [
        ("7.993", None),
        ("7.95", None),
        ("7.94SVN", "nmap_older_than_tested"),
        ("7.92", "nmap_older_than_tested"),
        ("7.80", "nmap_older_than_tested"),
        ("7.991", "nmap_untested_version"),
        ("7.994", "nmap_untested_version"),
        ("8.0", "nmap_untested_version"),
        ("odd", "nmap_untested_version"),
    ],
)
def test_a_version_copilot_has_not_tested_is_a_warning(version, warning):
    assert toolchain.version_warning(version) == warning


def test_detect_reports_an_untested_version_as_a_warning(settings, monkeypatch, tmp_path):
    monkeypatch.setattr(toolchain, "raw_socket_command", lambda nmap, raw, **_: ("capability", raw))
    world = tmp_path / "old-nmap.json"
    world.write_text(json.dumps({"version": "7.92"}))
    settings = replace(settings, extra_env={**settings.extra_env, "FAKE_NMAP_WORLD": str(world)})
    found = asyncio.run(toolchain.detect(settings))
    assert found.nmap_version == "7.92"
    assert found.public()["warnings"] == ["nmap_older_than_tested"]


# --- Settings ----------------------------------------------------------------------------

ENV = (
    "EASM_RUNNER_TOKEN",
    "EASM_WORK_DIR",
    "EASM_MAX_CONCURRENT",
    "EASM_PACKET_BUDGET",
    "EASM_SCAN_TIMEOUT",
    "EASM_HTTP_USER_AGENT",
    "EASM_PUBLIC_ADDRESSES",
    "EASM_RESOLVERS",
    "HTTPS_PROXY",
    "https_proxy",
)


@pytest.fixture
def clean_env(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_settings_defaults(clean_env):
    settings = Settings.from_env()
    assert settings.token is None and not settings.token_configured
    assert (settings.max_concurrent, settings.packet_budget, settings.scan_timeout) == (2, 300, 172800)
    assert settings.user_agent == DEFAULT_USER_AGENT
    assert settings.nmap_cmd is None
    assert str(settings.work_dir) == "/work"
    assert settings.test_public_networks == ()
    assert settings.extra_env == {}


def test_settings_from_the_environment(clean_env):
    clean_env.setenv("EASM_RUNNER_TOKEN", "k" * 32)
    clean_env.setenv("EASM_PACKET_BUDGET", "2000")
    clean_env.setenv("EASM_PUBLIC_ADDRESSES", "203.0.113.250, 2001:DB8::1")
    clean_env.setenv("EASM_RESOLVERS", "192.0.2.53")
    clean_env.setenv("EASM_HTTP_USER_AGENT", "Example MSSP scanner (security@example.com)")
    clean_env.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    settings = Settings.from_env()
    assert settings.token_configured
    assert settings.packet_budget == 2000
    assert settings.public_addresses == ("203.0.113.250", "2001:db8::1")
    assert settings.resolvers == ("192.0.2.53",)
    assert settings.user_agent == "Example MSSP scanner (security@example.com)"
    assert settings.passthrough_env == {"HTTPS_PROXY": "http://proxy.example.com:3128"}


@pytest.mark.parametrize(
    "name, value",
    [
        ("EASM_PACKET_BUDGET", "lots"),
        ("EASM_PACKET_BUDGET", "5"),
        ("EASM_MAX_CONCURRENT", "9"),
        ("EASM_SCAN_TIMEOUT", "10"),
        ("EASM_PUBLIC_ADDRESSES", "203.0.113.250, example.com"),
        ("EASM_RESOLVERS", ",".join(f"192.0.2.{n}" for n in range(1, 18))),
        ("EASM_HTTP_USER_AGENT", 'Scanner "quoted"'),
        ("EASM_HTTP_USER_AGENT", "Scanner\\path"),
        ("EASM_HTTP_USER_AGENT", "Scännér"),
        ("EASM_HTTP_USER_AGENT", "x" * 257),
    ],
)
def test_bad_settings_stop_the_runner(clean_env, name, value):
    clean_env.setenv(name, value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_the_raw_socket_check_reads_this_process(monkeypatch):
    # On a host with /proc, the real status text parses; elsewhere there is none.
    if os.path.exists("/proc/self/status"):
        text = open("/proc/self/status", encoding="utf-8").read()
        assert toolchain.capability_set(text, "CapBnd") is not None
    assert toolchain.capability_set("", "CapEff") is None
    assert not toolchain.no_new_privileges("")
