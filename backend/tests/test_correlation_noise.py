"""Noise classification for Linux/Tetragon security tooling (pure, no I/O)."""

from app.correlation.domain.engine import correlate
from app.correlation.domain.noise import NoiseClass
from app.correlation.domain.noise import SECURITY_TOOL_PATH
from tests.correlation_fixtures import facts
from tests.correlation_fixtures import tetragon_exec_event


def _tetragon(host, agent_id, binary, search_id):
    event = tetragon_exec_event(
        agent_name=host,
        agent_id=agent_id,
        data_process_exec_process_binary=binary,
        data_process_exec_process_exec_id=f"azhzLW5vZGUtMQ==:1000:{agent_id}",
    )
    return facts(event, title="LINUX PROCESS EXEC", asset=host, search_id=search_id, alert_id=int(agent_id), copilot_alert_id=int(agent_id))


def test_security_tool_path_matches_linux_agent_binaries():
    # normalize_path renders '/' as '\' and lowercases, so Linux paths look like this:
    assert SECURITY_TOOL_PATH.search("\\opt\\crowdstrike\\falcond")
    assert SECURITY_TOOL_PATH.search("\\var\\ossec\\bin\\wazuh-execd")
    assert SECURITY_TOOL_PATH.search("\\usr\\bin\\velociraptor")
    assert SECURITY_TOOL_PATH.search("\\usr\\sbin\\osqueryd")
    assert not SECURITY_TOOL_PATH.search("\\usr\\bin\\bash")
    assert not SECURITY_TOOL_PATH.search("\\home\\jdoe\\wazuh-notes")  # not an agent install path


def test_a_linux_tetragon_security_agent_on_two_hosts_is_tooling():
    # same agent signature on two hosts -> TOOLING (previously only Windows paths were caught)
    rows = [
        _tetragon("k8s-node-1", "1", "/opt/CrowdStrike/falcond", "edr-agent-001"),
        _tetragon("k8s-node-2", "2", "/opt/CrowdStrike/falcond", "edr-agent-001"),
    ]
    result = correlate(rows, {})
    classes = {result.noise.classify(g) for inc in result.incidents for g in inc.groups}
    assert classes == {NoiseClass.TOOLING}


def test_an_ordinary_linux_binary_on_two_hosts_is_not_tooling():
    rows = [
        _tetragon("k8s-node-1", "1", "/usr/bin/bash", "shell-exec-001"),
        _tetragon("k8s-node-2", "2", "/usr/bin/bash", "shell-exec-001"),
    ]
    result = correlate(rows, {})
    classes = {result.noise.classify(g) for inc in result.incidents for g in inc.groups}
    assert NoiseClass.TOOLING not in classes
