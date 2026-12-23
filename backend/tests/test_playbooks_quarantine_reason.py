"""The optional reason of a "Quarantine host" block: an analyst's own words to whoever approves it.

It is checked before a launch, never taken from what a block fetched, never sent to the host, and kept in the approval's
audit row. No network, no database.
"""

import pytest

from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.validate import validate_graph
from app.playbooks.schema.playbooks import EntityRef
from app.playbooks.schema.playbooks import GraphNode
from app.playbooks.schema.playbooks import NodeRef
from app.playbooks.schema.playbooks import PlaybookGraph
from app.playbooks.services.executor import _ApprovalPlan
from app.playbooks.services.executor import _approve_audit_value

QUARANTINE = "velociraptor_quarantine"


def _codes(reason=None):
    inputs = {"hostname": EntityRef(entity="host"), "action": "quarantine"}
    if reason is not None:
        inputs["reason"] = reason
    nodes = [
        GraphNode(id="s", type="agent_info", inputs={"hostname": EntityRef(entity="host")}),
        GraphNode(id="q", type=QUARANTINE, inputs=inputs),
    ]
    issues = validate_graph(PlaybookGraph(nodes=nodes, edges=[{"source": "s", "target": "q"}]))
    return [i.code for i in issues if i.severity == "error" and i.node_id == "q"]


@pytest.mark.parametrize("reason", [None, "", "Malicious PowerShell confirmed by the analyst", "two\nlines", "é" * 500])
def test_a_typed_reason_is_optional(reason):
    assert _codes(reason) == []


@pytest.mark.parametrize("reason", ["x" * 501, "safe\u202eelif", "a\x00b"])
def test_an_overlong_reason_or_one_with_hidden_characters_is_refused_before_a_launch(reason):
    assert _codes(reason) == ["quarantine_reason_not_allowed"]


def test_fetched_data_never_writes_the_reason():
    assert _codes(NodeRef(node="s", path="os")) == ["literal_or_entity_only"]


def test_the_block_does_nothing_else_with_the_reason():
    assert [i.name for i in REGISTRY[QUARANTINE].inputs if i.required] == ["hostname", "action"]


def _audited(node_type, **pending):
    plan = _ApprovalPlan(None, REGISTRY[node_type], node_type, {"hostname": "DC01", **pending}, False, False)
    return _approve_audit_value(plan, "q", "ok")


def test_the_approval_is_audited_with_the_reason():
    assert _audited(QUARANTINE, reason=" confirmed ")["reason"] == "confirmed"
    assert "reason" not in _audited(QUARANTINE, reason="  ")
    assert "reason" not in _audited(QUARANTINE)
    assert "reason" not in _audited("velociraptor_command", reason="not its input")
