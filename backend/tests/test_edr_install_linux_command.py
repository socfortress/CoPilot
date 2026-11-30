"""The Linux EDR install command installs its prerequisite on SUSE too.

The command's first step installs dos2unix with the host's package manager. It knew only apt
and yum, so on SUSE servers it stopped with "Neither apt nor yum package manager found", although
the installer script it downloads supports zypper. The step now has a zypper branch.

The step runs under bash with stub package managers on PATH, so nothing is installed. No
database, no network.

Run with: cd backend && ../.venv/bin/python -m pytest tests/test_edr_install_linux_command.py
"""

import os
import shutil
import subprocess
from pathlib import Path

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402

from app.customer_provisioning.services.edr_install import LINUX_TEMPLATE  # noqa: E402

BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not installed")

# Logs its own name and arguments. PATH holds nothing but the stubs, hence ${0##*/}, not basename.
STUB = '#!/bin/sh\necho "${0##*/} $*" >> "$CALLS_LOG"\n'


def _prerequisite_step() -> str:
    """The package-manager step of the command: everything up to the `fi` that closes it."""
    step, separator, _ = LINUX_TEMPLATE.partition(" fi; ")
    assert separator, "the prerequisite step no longer ends with 'fi; '"
    return step + " fi"


def _run_step(tmp_path: Path, package_managers: list[str]) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Run the step with only `package_managers` and sudo on PATH; return the result and the calls made."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in package_managers:
        (bin_dir / name).write_text(STUB)
        (bin_dir / name).chmod(0o755)
    (bin_dir / "sudo").write_text('#!/bin/sh\nexec "$@"\n')
    (bin_dir / "sudo").chmod(0o755)
    calls_log = tmp_path / "calls.log"

    result = subprocess.run(
        [BASH, "-c", _prerequisite_step()],
        env={"PATH": str(bin_dir), "CALLS_LOG": str(calls_log)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    calls = calls_log.read_text().splitlines() if calls_log.exists() else []
    return result, calls


def test_suse_host_installs_dos2unix_with_zypper(tmp_path):
    result, calls = _run_step(tmp_path, ["zypper"])

    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == ["zypper install -y dos2unix"]


@pytest.mark.parametrize(
    ("package_managers", "expected_calls"),
    [
        (["apt"], ["apt update", "apt install -y sudo dos2unix"]),
        (["yum"], ["yum install -y dos2unix"]),
        # Precedence is unchanged: apt, then yum, then zypper.
        (["apt", "yum", "zypper"], ["apt update", "apt install -y sudo dos2unix"]),
        (["yum", "zypper"], ["yum install -y dos2unix"]),
    ],
)
def test_apt_and_yum_hosts_are_unchanged(tmp_path, package_managers, expected_calls):
    result, calls = _run_step(tmp_path, package_managers)

    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == expected_calls


def test_host_without_a_supported_package_manager_stops(tmp_path):
    result, calls = _run_step(tmp_path, [])

    assert result.returncode == 1
    assert calls == []
    assert "zypper" in result.stdout


def test_whole_command_is_valid_bash():
    result = subprocess.run([BASH, "-n", "-c", LINUX_TEMPLATE], capture_output=True, text=True, timeout=30)

    assert result.returncode == 0, result.stderr
