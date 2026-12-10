"""The noise model and the incident score, end to end through ``correlate`` (no I/O)."""

from app.correlation.domain.engine import correlate
from app.correlation.domain.noise import NoiseClass
from app.correlation.domain.scoring import Band
from tests.correlation_support import alert
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


def factors(result, incident):
    return {f.name: f.points for f in result.scores[incident.id].factors}


def test_an_account_created_then_added_to_admin_groups_in_one_session_scores_high():
    session = {"data_win_eventdata_subjectLogonId": "0x5a5a5a"}
    story = [
        alert(
            wazuh_event(rule_id="60109", level=8, tactics="Persistence", technique="T1136", **session),
            title="WINDOWS - USER - ACCOUNT - CREATED",
        ),
        alert(
            wazuh_event(rule_id="60159", level=12, tactics="Defense Evasion, Privilege Escalation", technique="T1484", **session),
            title="WAZUH SYSLOG LEVEL ALERT",
            when=at(minutes=2),
        ),
        alert(
            wazuh_event(rule_id="60166", level=12, tactics="Defense Evasion, Privilege Escalation", technique="T1484", **session),
            title="WAZUH SYSLOG LEVEL ALERT",
            when=at(minutes=2),
        ),
    ]
    result = correlate(story, {})
    assert len(result.incidents) == 1
    incident = result.incidents[0]
    assert result.scores[incident.id].band in (Band.HIGH, Band.CRITICAL)
    assert {"severity", "detections", "tactics", "strong_link", "rare"} <= set(factors(result, incident))


def test_one_rule_mapped_to_two_tactics_is_not_progression():
    result = correlate([alert(wazuh_event(tactics="Defense Evasion, Privilege Escalation"), title="A")], {})
    assert "tactics" not in factors(result, result.incidents[0])


def test_the_fleets_background_scores_low_and_says_why():
    noise = [
        alert(
            wazuh_event(host=f"WS-{h}", agent_id=str(h), data_win_eventdata_sourceImage="C:\\Windows\\System32\\svchost.exe"),
            title="WAZUH SYSLOG LEVEL ALERT",
            when=at(days=d),
        )
        for h in range(5)
        for d in range(5)
    ]
    result = correlate(noise, {})
    assert {result.noise.classify(g) for g in result.groups} == {NoiseClass.FLEET}
    assert len(result.groups) == 5  # one per host: background folds across the days
    for incident in result.incidents:
        assert result.scores[incident.id].band is Band.LOW
        assert "background" in factors(result, incident)


def test_a_security_agent_doing_its_job_is_tooling():
    tool = [
        alert(
            wazuh_event(host=f"WS-{h}", agent_id=str(h), data_win_eventdata_sourceImage="C:\\Program Files\\Sophos\\Scanner.exe"),
            title="WAZUH SYSLOG LEVEL ALERT",
        )
        for h in range(2)
    ]
    result = correlate(tool, {})
    assert {result.noise.classify(g) for g in result.groups} == {NoiseClass.TOOLING}
    assert all("tooling" in factors(result, i) for i in result.incidents)


def test_a_lone_tooling_lookalike_is_not_trusted():
    lone = [alert(wazuh_event(data_win_eventdata_sourceImage="C:\\ProgramData\\Sophos\\update.exe"), title="WAZUH SYSLOG LEVEL ALERT")]
    result = correlate(lone, {})
    assert result.noise.classify(result.groups[0]) is NoiseClass.RARE


def test_spread_to_three_assets_counts_more_than_two():
    def campaign(hosts):
        facts = [alert(wazuh_event(host=f"WS-{h}", agent_id=str(h)), title="X", when=at(hours=h)) for h in range(hosts)]
        result = correlate(facts, {})
        assert len(result.incidents) == 1
        return factors(result, result.incidents[0])["campaign"]

    assert campaign(2) < campaign(3)


def test_reaching_a_late_kill_chain_stage_boosts_the_score():
    # a single ransomware Impact (or data-Exfiltration) detection: no progression breadth,
    # but reaching the damaging end is its own signal.
    impact = correlate([alert(wazuh_event(tactics="Impact", technique="T1486"), title="RANSOMWARE FILE ENCRYPTION")], {})
    exfil = correlate([alert(wazuh_event(tactics="Exfiltration", technique="T1041"), title="DATA EXFILTRATION OVER C2")], {})
    assert factors(impact, impact.incidents[0]).get("late_stage") == 12
    assert "tactics" not in factors(impact, impact.incidents[0])  # one detection -> no progression; late_stage is independent
    assert factors(exfil, exfil.incidents[0]).get("late_stage") == 12


def test_an_early_stage_incident_has_no_late_stage_boost():
    result = correlate([alert(wazuh_event(tactics="Execution", technique="T1059"), title="EXEC")], {})
    assert "late_stage" not in factors(result, result.incidents[0])
