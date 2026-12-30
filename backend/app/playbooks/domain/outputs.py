"""Typed output datapaths per block, and the kinds of value each input accepts (the SOAR datapath table).

Each block type documents its result ``data`` as ``DATA PATH | TYPE | CONTAINS`` rows (``OUTPUT_SCHEMA``), which
the builder's datapath picker reads. The contract:

- **Paths are dotted dict keys only**, walked exactly as ``services.executor._resolve_node_ref`` and ``_path_into``
  walk them. A path never holds an index and never ``*``: there is no wildcard in the engine.
- **A list is described by its ``item_fields``.** One item's field is reached as ``<list>.<n>.<field>`` (``n`` may
  be negative, ``-1`` = the last item) through a NodeRef, as an ItemRef ``<field>`` in a for-each, or as a Filter's
  item ``field``. ``item_fields`` are single keys.
- A key that contains a dot is never declared (the engine could not reach it).
- ``optional`` = absent from some ok results (a simulated versus a live run, a key only one outcome adds). A result
  that is not ok may carry only the value it looked up. Any value may be null.
- ``contains`` is picker metadata only (what kind of value this is: an IP, a host, a hash...). The executor,
  ``domain.taint``, the approvals and ``domain.collect_policy`` never read it, and a declared path is never trusted
  because it is declared.
- Entries follow the runner's own dict order, each parent immediately followed by its children.
- each type's inline ``output_fields`` stays the short picker list; each of its paths is declared here (checked at
  import by ``check_output_schema``).

Descriptions are one plain sentence: no example values, no links, no markup (``description_problems``, run by the
tests; never at import, so a wording slip can't stop the backend from starting). A list runner that cuts its list
adds ``truncated`` (R46): an **optional** object ``{field, kept, total}`` built by ``truncation`` and declared with
``_TRUNCATED`` (``_check_entry`` checks its shape). The comment write-backs output a boolean ``truncated`` (the
comment was cut), which stays a plain boolean row.

CF-7: ``block_status`` and ``block_error`` are reserved. Every block's result answers them (``BLOCK_OUTPUTS``: how the
block ended, from the fixed ``BLOCK_STATUS_VALUES``, and its fixed error text), read by the engine before the block's
data, so no table may declare a root of either name (checked at import). ``block_status`` is trusted
(``BLOCK_TRUSTED_PATHS``); ``block_error`` keeps the block's own taint.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import Optional
from typing import Tuple

#: Every ``OutputField.type``.
OUTPUT_TYPES: Tuple[str, ...] = ("string", "number", "boolean", "object", "list")
#: Every value ``contains`` (on an output or an input) may hold.
CONTAINS: Tuple[str, ...] = ("ip", "host", "domain", "hash", "url", "user", "cve", "case_id", "text")

#: One path segment: a dict key the engine can reach and a NodeRef path can name.
_SEGMENT = re.compile(r"[A-Za-z0-9_-]{1,64}")
#: A segment the engine would read as a list index: never declared as a key.
_INDEX = re.compile(r"-?\d+")
MAX_DEPTH = 6
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class OutputField:
    """One row of a block's output table."""

    path: str
    type: str
    description: str
    contains: Tuple[str, ...] = ()
    item_fields: Tuple[str, ...] = ()
    optional: bool = False


def _out(
    path: str,
    type_: str,
    description: str,
    *,
    contains: Tuple[str, ...] = (),
    item_fields: Tuple[str, ...] = (),
    optional: bool = False,
) -> OutputField:
    return OutputField(path, type_, description, tuple(contains), tuple(item_fields), optional)


HOST = ("host",)
IOC4 = ("ip", "domain", "hash", "url")
TEXT = ("text",)
CASE = ("case_id",)

_HOSTNAME = "The host name the block looked up."
_ALERT_ID = "The id of the alert this run was launched from."
_SIMULATED = "True when endpoint actions are simulated (lab switch); absent on a live run."

#: Wazuh's vulnerability fields (``WazuhAgentVulnerabilities``), in its order.
_VULN_FIELDS = (
    "severity",
    "version",
    "type",
    "name",
    "external_references",
    "detection_time",
    "cvss3_score",
    "published",
    "architecture",
    "cve",
    "status",
    "title",
)
#: Wazuh's SCA policy fields (``WazuhAgentScaResults`` field names: ``pass_count`` is the field, ``pass`` its alias).
_SCA_FIELDS = (
    "policy_id",
    "description",
    "fail",
    "start_scan",
    "references",
    "name",
    "pass_count",
    "score",
    "end_scan",
    "total_checks",
    "hash_file",
    "invalid",
)

#: OpenCTI's label fields (``OpenCTILabel``).
_OPENCTI_LABEL_FIELDS = ("value", "color")
#: OpenCTI's indicator fields (``OpenCTIIndicator``), in its order.
_OPENCTI_INDICATOR_FIELDS = (
    "id",
    "standard_id",
    "entity_type",
    "created_at",
    "updated_at",
    "created_by",
    "labels",
    "markings",
    "name",
    "description",
    "pattern",
    "pattern_type",
    "main_observable_type",
    "score",
    "confidence",
    "valid_from",
    "valid_until",
    "revoked",
)

#: The rows of a list runner's ``truncated`` note (R46): present only when the block cut its list.
_TRUNCATED: Tuple[OutputField, ...] = (
    _out(
        "truncated",
        "object",
        "Present only when the block cut its list: which list, how many items it kept and how many there were.",
        optional=True,
    ),
    _out("truncated.field", "string", "The name of the list that was cut."),
    _out("truncated.kept", "number", "How many items the list kept."),
    _out("truncated.total", "number", "How many items there were, as the source counted them."),
)


def truncation(field: str, kept: int, total: Any) -> Dict[str, Any]:
    """``{"truncated": {field, kept, total}}`` when a list of ``total`` items was cut to ``kept``, else ``{}``. Pure:
    a runner spreads it last into its data. ``total`` must be a whole number (never a bool) above ``kept``."""
    if not isinstance(total, int) or isinstance(total, bool) or not isinstance(kept, int) or isinstance(kept, bool):
        return {}
    if total <= kept:
        return {}
    return {"truncated": {"field": field, "kept": kept, "total": total}}


#: type -> its output table. Every registered type has an entry (``()`` = no output to bind).
OUTPUT_SCHEMA: Dict[str, Tuple[OutputField, ...]] = {
    # --- lookups ---------------------------------------------------------------------------------------
    "virustotal_ioc": (
        _out("ioc", "string", "The indicator that was looked up.", contains=("ip", "domain", "hash")),
        _out("last_analysis_stats", "object", "How many VirusTotal engines gave each verdict in the last analysis."),
        _out("last_analysis_stats.malicious", "number", "Engines that flagged it malicious."),
        _out("last_analysis_stats.suspicious", "number", "Engines that flagged it suspicious."),
        _out("last_analysis_stats.harmless", "number", "Engines that found it harmless."),
        _out("last_analysis_stats.undetected", "number", "Engines that detected nothing."),
        _out("last_analysis_stats.timeout", "number", "Engines that timed out."),
        _out("last_analysis_stats.confirmed-timeout", "number", "Engines whose timeout was confirmed (file hashes only).", optional=True),
        _out("last_analysis_stats.failure", "number", "Engines that failed to scan (file hashes only).", optional=True),
        _out("last_analysis_stats.type-unsupported", "number", "Engines that can't scan this file type (file hashes only).", optional=True),
        _out("reputation", "number", "VirusTotal's community reputation score."),
        _out("as_owner", "string", "The owner of the autonomous system (IP addresses only)."),
        _out("country", "string", "The country code VirusTotal gives (IP addresses only)."),
        _out("tags", "list", "VirusTotal's tags for the indicator."),
    ),
    "opencti_ioc": (
        # The whole ``OpenCTIObservable`` dump, in the model's field order (connectors/opencti/schema/opencti.py).
        _out("id", "string", "The observable's OpenCTI id."),
        _out("standard_id", "string", "The observable's STIX id."),
        _out("entity_type", "string", "The kind of observable in OpenCTI."),
        _out("created_at", "string", "When the observable was created in OpenCTI, as text."),
        _out("updated_at", "string", "When the observable was last updated in OpenCTI, as text."),
        _out("created_by", "string", "The name of the identity that authored the observable."),
        _out("labels", "list", "The observable's labels.", item_fields=_OPENCTI_LABEL_FIELDS),
        _out("markings", "list", "The observable's marking definitions, each as text."),
        _out("value", "string", "The observable's value in OpenCTI (null for a file: see hashes).", contains=("ip", "domain", "url")),
        _out("description", "string", "OpenCTI's description of the observable.", contains=TEXT),
        _out("score", "number", "OpenCTI's score for the observable."),
        _out("file_name", "string", "The file's name (files only)."),
        _out("hashes", "list", "The file's hashes (files only).", item_fields=("algorithm", "hash")),
        _out("indicators", "list", "The indicators based on the observable, at most 10.", item_fields=_OPENCTI_INDICATOR_FIELDS),
        _out("indicators_count", "number", "How many indicators are based on the matched observables in total."),
        _out("reports", "list", "The reports that contain the observable, at most 5.", item_fields=("id", "name", "published")),
        _out("reports_count", "number", "How many reports contain the matched observables in total."),
        _out("total", "number", "How many observables OpenCTI matched for the value in total."),
        _out("observables_count", "number", "How many matched observables the counts were summed across."),
    ),
    "event_search": (
        _out("total", "number", "How many events matched in the time range."),
        _out(
            "events",
            "list",
            "The matching events, newest first, at most 25; each also carries its event source's own fields, which vary.",
            item_fields=("_id", "_index"),
        ),
        _out("timerange", "string", "The relative time range searched."),
        *_TRUNCATED,
    ),
    "epss_cve": (
        _out("cve", "string", "The CVE that was looked up.", contains=("cve",)),
        _out("epss", "string", "The exploit probability between 0 and 1, as text."),
    ),
    "socfortress_intel": (
        _out("data", "object", "SOCFortress Threat Intel's record for the indicator (null when it has none)."),
        _out("data.comment", "string", "SOCFortress's comment on the indicator.", contains=TEXT),
        _out("data.ioc_source", "string", "The source of the record."),
        _out("data.report_url", "string", "Link to SOCFortress's report on the indicator."),
        _out("data.score", "number", "SOCFortress's severity score for the indicator."),
        _out("data.timestamp", "string", "When SOCFortress recorded the indicator, as text."),
        _out("data.type", "string", "The kind of indicator SOCFortress recorded."),
        _out("data.value", "string", "The indicator's value.", contains=IOC4),
        _out("data.virustotal_url", "string", "Link to VirusTotal's page for the indicator."),
        _out("success", "boolean", "Whether the lookup succeeded."),
        _out("message", "string", "SOCFortress's message about the lookup."),
    ),
    # --- host reads ------------------------------------------------------------------------------------
    "agent_info": (
        _out("hostname", "string", "The enrolled host's name.", contains=HOST),
        _out("agent_id", "string", "The host's Wazuh agent id."),
        _out("ip_address", "string", "The host's IP address as enrolled.", contains=("ip",)),
        _out("os", "string", "The host's operating system."),
        _out("customer_code", "string", "The customer the host belongs to."),
        _out("quarantined", "boolean", "Whether the host is quarantined."),
        _out("critical_asset", "boolean", "Whether the host is marked a critical asset."),
        _out("wazuh_last_seen", "string", "When Wazuh last saw the host, as text."),
        _out("velociraptor_last_seen", "string", "When Velociraptor last saw the host, as text."),
        _out("velociraptor_id", "string", "The host's Velociraptor client id."),
        _out("wazuh_agent_version", "string", "The host's Wazuh agent version."),
        _out("wazuh_agent_status", "string", "The host's Wazuh agent status."),
    ),
    "agent_vulnerabilities": (
        _out("hostname", "string", _HOSTNAME, contains=HOST),
        _out("severity", "string", "The severity that was listed."),
        _out("count", "number", "How many vulnerabilities Wazuh reported at that severity."),
        _out("vulnerabilities", "list", "The vulnerabilities, at most 50.", item_fields=_VULN_FIELDS),
        *_TRUNCATED,
    ),
    "agent_sca": (
        _out("hostname", "string", _HOSTNAME, contains=HOST),
        _out("count", "number", "How many SCA policies Wazuh reported."),
        _out("policies", "list", "Each policy's pass and fail counts and score, at most 50.", item_fields=_SCA_FIELDS),
        *_TRUNCATED,
    ),
    "agent_packages": (
        _out("hostname", "string", _HOSTNAME, contains=HOST),
        _out("search", "string", "The name filter that was applied (empty for none)."),
        _out("total", "number", "How many installed packages matched, counting every match."),
        _out("packages", "list", "The matching packages, at most 100.", item_fields=("name", "version", "vendor")),
        *_TRUNCATED,
    ),
    "host_cases": (
        _out("hostname", "string", _HOSTNAME, contains=HOST),
        _out("count", "number", "How many prior cases involve the host."),
        _out(
            "other_count",
            "number",
            "How many of those cases neither this run's alert nor this run is linked to (its own case is never an earlier one).",
        ),
        _out("cases", "list", "The prior cases, at most 50.", item_fields=("id", "case", "status", "severity", "created", "assigned_to")),
        *_TRUNCATED,
    ),
    # --- alert reads -----------------------------------------------------------------------------------
    "alert_details": (
        _out("alert_id", "number", _ALERT_ID),
        _out("alert_name", "string", "The alert's name.", contains=TEXT),
        _out("severity", "string", "The alert's effective severity."),
        _out(
            "severity_known",
            "boolean",
            "Whether the alert's source gave a severity; false when severity is the deployment's default.",
        ),
        _out("source", "string", "The alert's source."),
        _out("status", "string", "The alert's status."),
        _out("customer_code", "string", "The customer the alert belongs to."),
        _out(
            "created",
            "string",
            "When the alert last triggered (ingest moves it while the alert stays open), as UTC text without an offset.",
        ),
        _out("assigned_to", "string", "The analyst the alert is assigned to."),
        _out("assets", "number", "How many assets the alert has (a count, not a list)."),
        _out("iocs", "number", "How many indicators the alert has (a count, not a list)."),
        _out("ioc_list", "list", "The alert's indicators, each with its value and type.", item_fields=("value", "type")),
        _out("asset_list", "list", "The alert's assets, each with its name and agent id.", item_fields=("asset_name", "agent_id")),
    ),
    "alert_comments": (
        _out("count", "number", "How many comments the alert has."),
        _out("comments", "list", "The newest comments first, at most 50.", item_fields=("user_name", "comment", "created_at")),
        *_TRUNCATED,
    ),
    # --- Velociraptor collect --------------------------------------------------------------------------
    "velociraptor_collect": (
        _out("artifact", "string", "The artifact that was collected."),
        _out("hostname", "string", "The host it was collected from.", contains=HOST),
        _out("flow_id", "string", "The Velociraptor flow id; absent when simulated.", optional=True),
        _out("results", "list", "The artifact's rows, at most 100; their columns depend on the artifact."),
        _out("file_stored", "boolean", "Whether collected files were stored; absent when simulated.", optional=True),
        *_TRUNCATED,
        _out(
            "sources",
            "list",
            "The artifact's named sources the rows were read from, each row tagged _Source; absent for an artifact with one unnamed source.",
            optional=True,
        ),
        _out("sources_unread", "list", "Named sources the flow wrote that could not be read; absent when every one was.", optional=True),
        _out(
            "flow_state",
            "string",
            "How Velociraptor ended the flow (FINISHED or ERROR); absent when it could not be read.",
            optional=True,
        ),
        _out("simulated", "boolean", _SIMULATED, optional=True),
    ),
    # --- logic blocks ----------------------------------------------------------------------------------
    "decision": (
        _out("result", "boolean", "Whether the condition was met."),
        _out("value", "string", "The value that was evaluated."),
        _out("operator", "string", "The condition that was applied."),
        _out("compare", "string", "The value it was compared to."),
    ),
    "extract": (
        _out("kind", "string", "The kind of indicator that was extracted."),
        _out("match", "string", "The first indicator found (null when none).", contains=("ip", "domain", "hash", "url", "cve")),
    ),
    "format": (
        _out("text", "string", "The formatted text.", contains=TEXT),
        _out("values", "object", "The value bound to each placeholder."),
    ),
    "filter": (
        _out("items", "list", "The items that matched, at most 200."),
        _out("count", "number", "How many items matched."),
        *_TRUNCATED,
        _out(
            "source_truncated",
            "object",
            "Present only when the list searched was cut before it reached this block: how many items were searched of how many.",
            optional=True,
        ),
        _out("source_truncated.searched", "number", "How many items of the list were searched."),
        _out("source_truncated.total", "number", "How many items the list had."),
    ),
    "merge": (
        _out("items", "list", "The merged items, at most 200."),
        _out("count", "number", "How many items were merged."),
        *_TRUNCATED,
    ),
    "prompt": (
        _out("answer", "string", "The option the analyst chose.", contains=TEXT),
        _out("question", "string", "The question that was asked.", contains=TEXT),
        _out("options", "list", "The options that were offered."),
    ),
    "join": (),
    "subplaybook": (),
    # --- write-backs -----------------------------------------------------------------------------------
    "alert_comment": (
        _out("alert_id", "number", _ALERT_ID),
        _out("comment", "string", "The comment as posted, after redaction and escaping.", contains=TEXT),
        _out("redactions", "number", "How many secret-looking values were redacted."),
        _out("escaped", "boolean", "Whether the text was escaped because it carried fetched data."),
        _out("truncated", "boolean", "Whether the comment was cut to the maximum length."),
    ),
    "case_comment": (
        _out("case_id", "number", "The case that was commented on.", contains=CASE),
        _out("comment", "string", "The comment as posted, after redaction and escaping.", contains=TEXT),
        _out("redactions", "number", "How many secret-looking values were redacted."),
        _out("escaped", "boolean", "Whether the text was escaped because it carried fetched data."),
        _out("truncated", "boolean", "Whether the comment was cut to the maximum length."),
    ),
    "alert_status": (
        _out("alert_id", "number", _ALERT_ID),
        _out("status", "string", "The alert's new status."),
    ),
    "alert_tag": (
        _out("alert_id", "number", _ALERT_ID),
        _out("tag", "string", "The tag that was added.", contains=TEXT),
    ),
    "case_from_alert": (
        _out("alert_id", "number", _ALERT_ID),
        _out("case_id", "number", "The case that was opened.", contains=CASE),
    ),
    "alert_assign": (
        _out("alert_id", "number", _ALERT_ID),
        _out("assigned_to", "string", "The analyst the alert was assigned to."),
    ),
    "case_status": (
        _out("case_id", "number", "The case whose status was set.", contains=CASE),
        _out("status", "string", "The status that was asked for."),
        _out("requires_confirmation", "boolean", "True when the case was not closed over incomplete mandatory tasks.", optional=True),
        _out("message", "string", "Why the case was not closed; present only then.", optional=True),
    ),
    "alert_add_ioc": (
        _out("alert_id", "number", _ALERT_ID),
        _out("ioc_value", "string", "The indicator that was recorded.", contains=IOC4),
        _out("ioc_type", "string", "The indicator's type."),
    ),
    # --- change blocks (run only after approval) -------------------------------------------------------
    "velociraptor_quarantine": (
        _out("hostname", "string", "The host that was quarantined or released.", contains=HOST),
        _out("action", "string", "Whether the host was quarantined or released."),
        _out("result", "list", "Velociraptor's rows for the action; absent when simulated.", optional=True),
        _out("flow_state", "string", "ERROR when Velociraptor ended the flow in error (the action may have run).", optional=True),
        _out("simulated", "boolean", _SIMULATED, optional=True),
    ),
    "velociraptor_command": (
        _out("hostname", "string", "The host the command ran on.", contains=HOST),
        _out("shell", "string", "The shell artifact the command ran in."),
        _out("flow_id", "string", "The Velociraptor flow id; absent when simulated.", optional=True),
        _out("results", "list", "The command's output rows, at most 100; absent when simulated.", optional=True),
        *_TRUNCATED,
        _out(
            "flow_state",
            "string",
            "How Velociraptor ended the flow (FINISHED or ERROR); absent when it could not be read.",
            optional=True,
        ),
        _out("command", "string", "The command; present only when simulated.", optional=True),
        _out("output", "string", "A note that nothing ran; present only when simulated.", optional=True),
        _out("simulated", "boolean", _SIMULATED, optional=True),
    ),
    "copilot_action": (
        _out("action", "string", "The CoPilot Action that was invoked."),
        _out("hostname", "string", "The host it was invoked on.", contains=HOST),
        _out("responses", "list", "The action's responses; absent when simulated.", optional=True),
        _out("parameters", "object", "The parameters given; present only when simulated.", optional=True),
        _out("output", "string", "A note that nothing ran; present only when simulated.", optional=True),
        _out("simulated", "boolean", _SIMULATED, optional=True),
    ),
}


#: SB-16: a Shuffle workflow block's own result of each step (``domain.shuffle.step_results``), read as
#: ``step_results.<key>.result`` (the key is made from the step's label; the builder lists each workflow's keys).
_STEP_RESULT_ROWS: Tuple[OutputField, ...] = (
    _out(
        "step_results",
        "object",
        "Each step's own result under a key made from its label in the workflow (letters, digits and _; repeated labels "
        "numbered _2, _3 in the workflow's order), read as step_results.<key>.result beside its label, app, action and "
        "status, scrubbed like result and cut at 16 KB a step; once the steps together pass the block's limit, a step is "
        "listed without its result.",
        optional=True,
    ),
    _out(
        "step_results_truncated",
        "boolean",
        "Present when a step's result was cut or left out, or the run had more steps than are listed.",
        optional=True,
    ),
)


def _shuffle_outputs(kind: str, risk: str) -> Tuple[OutputField, ...]:
    """A Shuffle block's output (SH1): the run's status, id, result and steps, beside what it ran."""
    if kind == "action":
        ran: Tuple[OutputField, ...] = (
            _out("app_id", "string", "The Shuffle app's id."),
            _out("app", "string", "The Shuffle app's name."),
            _out("action", "string", "The app action that ran."),
        )
    else:
        ran = (
            _out("workflow_id", "string", "The Shuffle workflow's id."),
            _out("workflow_name", "string", "The Shuffle workflow's name."),
        )
    rows = (
        _out("status", "string", "How the Shuffle run ended, as Shuffle names it (SIMULATED when nothing ran)."),
        _out("execution_id", "string", "The Shuffle execution id; empty when simulated."),
        *ran,
        _out(
            "result",
            "object",
            "What the run returned: its JSON object, a value under value, or text under text. Secret-looking values, the "
            "Shuffle key and org id, the run's authorization and the whole argument CoPilot sent read [REDACTED]; the "
            "argument's own values (an IP, a hash, a host) are kept.",
        ),
        _out("result_truncated", "boolean", "True when the result was too large and was cut.", optional=True),
        _out("steps", "list", "Each step of the run, its label and its status.", item_fields=("label", "status")),
        *(_STEP_RESULT_ROWS if kind == "workflow" else ()),
        _out("may_have_run", "boolean", "Present when the run's outcome is unknown and it may have run.", optional=True),
        _out("timed_out", "boolean", "Present when CoPilot stopped waiting for the run.", optional=True),
        _out(
            "shuffle_waiting",
            "boolean",
            "Present when the run is waiting at a User Input step in Shuffle that nobody had answered.",
            optional=True,
        ),
        _out(
            "shuffle_stopped_at_input",
            "boolean",
            "Present when a read run reached a User Input step and CoPilot asked Shuffle to stop it.",
            optional=True,
        ),
    )
    if risk == "change":
        rows += (_out("simulated", "boolean", _SIMULATED, optional=True),)
    return rows


OUTPUT_SCHEMA.update(
    {f"shuffle_{kind}_{risk}": _shuffle_outputs(kind, risk) for kind in ("action", "workflow") for risk in ("read", "write", "change")},
)

#: SB-5: the Shuffle datastore blocks (the org's cache API; every value as Shuffle stores it, scrubbed).
OUTPUT_SCHEMA.update(
    {
        "shuffle_datastore_read": (
            _out("found", "boolean", "True when the key exists, or the category has keys."),
            _out("category", "string", "The datastore category that was read."),
            _out("key", "string", "The key that was read; absent when a category was listed.", optional=True),
            _out(
                "value",
                "string",
                "The value stored under the key, as text; absent when a category was listed. [REDACTED] when value_redacted is "
                "true (its key or category is named like a secret): the value itself is never sent.",
                contains=TEXT,
                optional=True,
            ),
            _out("value_json", "object", "The value as an object, when it is a JSON object.", optional=True),
            _out("value_truncated", "boolean", "True when the value was too large and was cut.", optional=True),
            _out("edited", "number", "When the key was last changed, as Shuffle records it.", optional=True),
            _out("value_bytes", "number", "The stored value's size in bytes, when the value is hidden.", optional=True),
            _out(
                "value_redacted",
                "boolean",
                "True when the value is hidden because its key or category is named like a secret.",
                optional=True,
            ),
            _out("value_redacted_reason", "string", "Why the value is hidden.", optional=True),
            _out(
                "items",
                "list",
                "The category's keys with their values, when a category was listed.",
                item_fields=(
                    "key",
                    "value",
                    "category",
                    "edited",
                    "value_truncated",
                    "value_bytes",
                    "value_redacted",
                    "value_redacted_reason",
                ),
                optional=True,
            ),
            _out("count", "number", "How many keys the list holds, when a category was listed.", optional=True),
            _out(
                "total",
                "number",
                "How many keys of the category Shuffle sent (more than the list holds when it was cut; when more is true and "
                "Shuffle has another page, the category holds more still).",
                optional=True,
            ),
            _out("more", "boolean", "True when the category holds more keys than were listed.", optional=True),
        ),
        "shuffle_datastore_write": (
            _out("key", "string", "The key the value was stored under."),
            _out("category", "string", "The datastore category it was stored in."),
            _out("value_bytes", "number", "The size of the stored value in bytes."),
            _out("replaced", "boolean", "True when the key already held a value, which this one replaced."),
        ),
        "shuffle_datastore_delete": (
            _out("key", "string", "The key that was deleted."),
            _out("category", "string", "The datastore category it was deleted from."),
            _out("deleted", "boolean", "True when Shuffle deleted the key; false when simulated."),
            _out("simulated", "boolean", _SIMULATED, optional=True),
        ),
    },
)

#: SB-6: "Recent runs of a Shuffle workflow" (Shuffle's executions listing; every string scrubbed, every result bounded).
OUTPUT_SCHEMA.update(
    {
        "shuffle_workflow_runs": (
            _out("workflow_id", "string", "The Shuffle workflow's id."),
            _out("workflow_name", "string", "The Shuffle workflow's name."),
            _out(
                "runs",
                "list",
                "The workflow's most recent runs, newest first, each with its steps' status and its scrubbed result.",
                item_fields=(
                    "execution_id",
                    "status",
                    "started_at",
                    "completed_at",
                    "duration_seconds",
                    "step_count",
                    "steps",
                    "steps_truncated",
                    "steps_listed",
                    "app_refused",
                    "result",
                    "result_truncated",
                ),
            ),
            _out("count", "number", "How many runs the list holds."),
            _out("limit", "number", "The most runs the block was asked to list."),
            _out("more", "boolean", "True when Shuffle holds more runs of the workflow than were listed."),
            _out(
                "dropped",
                "number",
                "How many entries of the listing were left out (another workflow's or organization's, or repeated).",
                optional=True,
            ),
            _out(
                "listing_truncated",
                "boolean",
                "Present when a later page of the listing could not be read, so only the first pages were used.",
                optional=True,
            ),
        ),
    },
)

#: SB-26: "Read a Shuffle file" (Shuffle's files API; every string scrubbed and bounded, the content of a text file only).
OUTPUT_SCHEMA.update(
    {
        "shuffle_file_read": (
            _out("found", "boolean", "True when the file is one of this organization's Shuffle files."),
            _out("file_id", "string", "The Shuffle file's id that was asked for."),
            _out("filename", "string", "The file's name in Shuffle, scrubbed and bounded.", contains=TEXT),
            _out("namespace", "string", "The Shuffle namespace (folder) the file is in; default when it has none."),
            _out("status", "string", "The file's status in Shuffle: active, deleted, uploading, created or unknown."),
            _out("size", "number", "The file's size in bytes, as Shuffle records it."),
            _out(
                "size_mismatch",
                "boolean",
                "Present when the bytes CoPilot read show that Shuffle's recorded size is wrong (the summary gives both).",
                optional=True,
            ),
            _out("content_type", "string", "The file's content type, as Shuffle records it."),
            _out("created_at", "string", "When the file was created in Shuffle (ISO 8601 UTC)."),
            _out("updated_at", "string", "When the file was last updated in Shuffle (ISO 8601 UTC)."),
            _out("workflow_id", "string", "The id of the Shuffle workflow that made the file, when Shuffle records one."),
            _out("workflow_name", "string", "That workflow's name, when CoPilot has read the customer's workflows."),
            _out("execution_id", "string", "Always empty: Shuffle does not record which run made a file."),
            _out("description", "string", "The file's description in Shuffle, scrubbed and bounded.", contains=TEXT),
            _out("tags", "list", "The file's tags in Shuffle (at most 10)."),
            _out("shuffle_md5", "string", "The MD5 Shuffle recorded for the file.", contains=("hash",)),
            _out("shuffle_sha256", "string", "The SHA-256 Shuffle recorded for the file.", contains=("hash",)),
            _out(
                "is_text",
                "boolean",
                "True when the content reads as text (UTF-8, or UTF-16 with its byte-order mark); empty when the content was not read.",
            ),
            _out(
                "content",
                "string",
                "The text file's content, at most 256 KB, with secrets replaced; empty for a file not readable as text or not read.",
                contains=TEXT,
            ),
            _out("content_truncated", "boolean", "True when the text file is longer than the content returned."),
            _out("content_encoding", "string", "How the text was read: utf-8 or utf-16.", optional=True),
            _out(
                "content_lossy",
                "boolean",
                "True when some bytes were not valid text in that encoding and are shown as replacement characters.",
                optional=True,
            ),
            _out(
                "content_unavailable_reason",
                "string",
                "Why the content is not returned (not readable as text, or a file that is not active).",
                optional=True,
            ),
            _out("bytes_read", "number", "How many bytes of the content CoPilot read."),
            _out("sha256", "string", "The SHA-256 CoPilot computed over the whole content.", contains=("hash",)),
            _out("hash_complete", "boolean", "True when the SHA-256 covers the whole content."),
            _out("hash_skipped_reason", "string", "Why no SHA-256 was computed.", optional=True),
            _out(
                "sha256_matches",
                "boolean",
                "True when CoPilot's SHA-256 equals the one Shuffle recorded, false when it differs; empty when either is missing.",
            ),
            _out("run_note", "string", "Says that Shuffle names the workflow that made a file, never the run.", optional=True),
            _out("details_truncated", "boolean", "Present when one of the file's texts was cut.", optional=True),
            _out(
                "file_id_from",
                "string",
                "The id of the Shuffle block of this run whose output gave the file id; absent when the id was chosen while building the playbook.",
                optional=True,
            ),
        ),
    },
)

#: The output of a block run once per item of a list (``foreach``): the engine's wrapper, not the block's own table.
FOREACH_OUTPUTS: Tuple[OutputField, ...] = (
    _out("count", "number", "How many items the block ran for."),
    _out("ok", "number", "How many of those runs ended ok."),
    _out("failed", "number", "How many of those runs ended in an error (an item a per-run limit stopped never ran and is not counted)."),
    _out("items", "list", "Each run's own output, in list order."),
    _out(
        "results",
        "list",
        "Each run's outcome, in list order (when a per-run limit stopped the block, one last row says so).",
        item_fields=("status", "summary", "error"),
    ),
    # SB-7: a Shuffle read block run once per item (at most 10) also lists every item, sent or not.
    _out(
        "runs",
        "list",
        "Shuffle blocks only: one row per item in list order, with the Shuffle run, its result or why it failed or was not "
        "sent; a Shuffle workflow's row also carries its step_results, at most 16 KB in all.",
        item_fields=("index", "item", "status", "result", "error", "execution_id"),
        optional=True,
    ),
    _out("not_sent", "number", "Shuffle blocks only: how many items were never sent to Shuffle.", optional=True),
    _out(
        "item_cap",
        "object",
        "Shuffle blocks only: present when the list was longer than a Shuffle block runs over, and so was cut.",
        optional=True,
    ),
    _out("item_cap.limit", "number", "Shuffle blocks only: the most items a Shuffle block runs over."),
    _out("item_cap.total", "number", "Shuffle blocks only: how many items the list held."),
    _out("item_cap.note", "string", "Shuffle blocks only: why the list was cut."),
    # RB-7: any other block's loop stops after an item whose answer every later item would get too.
    _out(
        "stopped",
        "object",
        "Not on Shuffle blocks (they say it in runs and not_sent): present when an item's answer would have been every later "
        "item's too (the service is limiting CoPilot's requests or is not configured in CoPilot), so the block stopped there "
        "with items left.",
        optional=True,
    ),
    _out("stopped.kind", "string", "Not on Shuffle blocks: why the block stopped, rate_limited or not_configured."),
    _out("stopped.reason", "string", "Not on Shuffle blocks: the fixed text of the answer that stopped the block."),
    _out("stopped.items_left", "number", "Not on Shuffle blocks: how many items were never run after the block stopped."),
    *_TRUNCATED,
)

# --- CF-7: every block's own result (block_status / block_error) ----------------------------------------
#: The two meta datapaths every block result exposes, beside its own table. The engine answers them before it reads the
#: block's data (``services.executor._resolve_node_ref``), so a block's own data can never shadow them, and no output
#: table may declare a root of either name (``check_output_schema``). They are not ``status`` / ``error`` on purpose:
#: ``status`` is a real datapath of several blocks (an alert's status, a Shuffle run's status).
BLOCK_STATUS_PATH = "block_status"
BLOCK_ERROR_PATH = "block_error"
BLOCK_META_PATHS: FrozenSet[str] = frozenset({BLOCK_STATUS_PATH, BLOCK_ERROR_PATH})
#: Every value a running block can read from ``block_status``: a fixed set, never free text. ``unknown`` is a block that
#: ended in an error after its side effect may have happened (``result_may_have_run``: a change action that did not
#: confirm its result, a Shuffle write or change whose run started): neither its normal path nor its failure path runs.
#: ``block_status_of`` also answers ``skipped`` for a block that never ended (skipped, deferred, decided, cancelled), but
#: no block ever runs on such a read (the engine skips or defers every reader of one), so it is not offered.
BLOCK_STATUS_VALUES: Tuple[str, ...] = ("success", "failed", "unknown")
#: ``block_status`` of a block that never ended; internal (never observed by a running reader, see above).
BLOCK_STATUS_NOT_ENDED = "skipped"
#: The meta datapaths that stay trusted whatever the block fetched (``block_status`` is engine-produced, from a fixed
#: set). ``block_error`` is the block's own fixed error text and keeps the block's own taint.
BLOCK_TRUSTED_PATHS: Tuple[str, ...] = (BLOCK_STATUS_PATH,)
#: Block types that never end in an error, so a failure edge may not leave them (``domain.validate``): a Join only
#: merges, a Prompt waits for an answer, and a Sub-playbook block is replaced by its own blocks at launch.
CANNOT_FAIL_TYPES: FrozenSet[str] = frozenset({"join", "prompt", "subplaybook"})
BLOCK_OUTPUTS: Tuple[OutputField, ...] = (
    _out(BLOCK_STATUS_PATH, "string", "How the block ended: success, failed, or unknown when it may have run but did not confirm it."),
    _out(BLOCK_ERROR_PATH, "string", "The block's error text when it failed, else empty.", contains=TEXT),
)


def result_may_have_run(status: str, data: Any) -> bool:
    """CF-7: whether a block that ended in ``error`` may still have had its side effect (its data carries
    ``may_have_run``: a change action whose failure can't tell "never sent" from "sent", a Shuffle write or change whose
    run started). Such a block's outcome is unknown, never a failure: an approver must never be steered into running a
    second endpoint action after one that may already have run. Pure."""
    return status == "error" and isinstance(data, dict) and bool(data.get("may_have_run"))


def block_status_of(status: str, data: Any = None) -> str:
    """A block result's status as ``block_status`` reads it. Pure: ``ok``, ``empty`` and ``blocked`` (it ran; a Decision
    that did not match still ran) are ``success``; ``error`` is ``failed``, or ``unknown`` when it may have run
    (``result_may_have_run``); anything else (skipped, deferred, decided, cancelled...) is ``BLOCK_STATUS_NOT_ENDED``,
    which no running block ever reads."""
    if status in ("ok", "empty", "blocked"):
        return "success"
    if status == "error":
        return "unknown" if result_may_have_run(status, data) else "failed"
    return BLOCK_STATUS_NOT_ENDED


# --- what each input accepts --------------------------------------------------------------------------
#: type -> input -> the kinds of value it accepts, for inputs ``entity_type`` can't describe. An input with an
#: ``entity_type`` in ``CONTAINS`` accepts that kind (every ``hostname`` input: ``host``; EPSS: ``cve``).
INPUT_CONTAINS: Dict[str, Dict[str, Tuple[str, ...]]] = {
    # No url: threat_intel.services.socfortress.determine_ioc_type refuses URLs with a 400.
    "virustotal_ioc": {"ioc": ("ip", "domain", "hash")},
    "opencti_ioc": {"ioc": ("ip", "domain", "url", "hash")},
    "socfortress_intel": {"ioc": IOC4},
    "alert_add_ioc": {"ioc_value": IOC4},
    "alert_comment": {"body": TEXT},
    "case_comment": {"case_id": CASE, "body": TEXT},
    "case_status": {"case_id": CASE},
    # PB-1: the event search's "Exact value": the alert's value a template pivots on, searched as one escaped phrase.
    "event_search": {"phrase": ("host", "ip", "user", "hash", "domain", "url")},
}

#: Inputs that accept any kind of value (empty ``contains``): a Decision or Format slot commonly takes a number or a
#: boolean, Extract reads indicators out of whatever it is given (events, command rows, a field), and a list slot takes a
#: whole list, so naming one kind would be untrue. What a slot needs as a *shape* is ``INPUT_TYPES``.
ANY_VALUE_INPUTS: FrozenSet[Tuple[str, str]] = frozenset(
    {("decision", "value"), ("filter", "source"), ("extract", "value")}
    | {("format", f"value{i}") for i in range(1, 7)}
    | {("merge", f"source{i}") for i in range(1, 5)}
    # SB-5: a datastore key is any text of its shape, and a value any text or JSON.
    | {("shuffle_datastore_read", "key"), ("shuffle_datastore_write", "key"), ("shuffle_datastore_write", "value")}
    | {("shuffle_datastore_delete", "key")}
    # SB-26: a Shuffle file id is any text of its shape (checked where it runs).
    | {("shuffle_file_read", "file_id")},
)

#: type -> input -> the value type (one of ``OUTPUT_TYPES``) the runner needs, for inputs that refuse anything else.
#: Filter and Merge answer "Source is not a list" to any other value, so the picker offers them list datapaths. An input
#: absent here takes any type (its value is read as text).
INPUT_TYPES: Dict[str, Dict[str, str]] = {
    "filter": {"source": "list"},
    "merge": {f"source{i}": "list" for i in range(1, 5)},
}


def input_contains(type_name: str, input_name: str, entity_type: Optional[str] = None) -> Tuple[str, ...]:
    """The kinds of value an input accepts; ``()`` = any value. A hint for the picker, never enforced."""
    return _input_contains_in(INPUT_CONTAINS, ANY_VALUE_INPUTS, type_name, input_name, entity_type)


def input_accepts_type(type_name: str, input_name: str) -> Optional[str]:
    """The value type an input needs (``"list"`` for a Filter or Merge source); ``None`` = any type. A picker hint: the
    runner itself refuses a value of another type."""
    return INPUT_TYPES.get(type_name, {}).get(input_name)


# --- checks ---------------------------------------------------------------------------------------------


def valid_path(path: str) -> bool:
    """A declarable path: 1..MAX_DEPTH dict keys, none of them an index, a wildcard or empty."""
    if not isinstance(path, str):
        return False
    parts = path.split(".")
    if not 1 <= len(parts) <= MAX_DEPTH:
        return False
    return all(_SEGMENT.fullmatch(p) and not _INDEX.fullmatch(p) for p in parts)


def _check_entry(type_name: str, entry: Tuple[OutputField, ...]) -> None:
    declared: Dict[str, OutputField] = {}
    for o in entry:
        where = f"{type_name}.{o.path}"
        if not valid_path(o.path):
            raise ValueError(f"Output {where!r}: a path is dotted keys only, no index, '*' or empty segment")
        if o.path in declared:
            raise ValueError(f"Output {where!r} is declared twice")
        if "." in o.path:
            parent = declared.get(o.path.rsplit(".", 1)[0])
            if parent is None or parent.type != "object":
                raise ValueError(f"Output {where!r}: its parent must be declared before it, as an object")
        if o.type not in OUTPUT_TYPES:
            raise ValueError(f"Output {where!r}: type {o.type!r} is not one of {OUTPUT_TYPES}")
        if any(c not in CONTAINS for c in o.contains):
            raise ValueError(f"Output {where!r}: contains has a kind outside {CONTAINS}")
        if o.contains and o.type not in ("string", "number"):
            raise ValueError(f"Output {where!r}: only a string or number may say what it contains")
        if o.item_fields and o.type != "list":
            raise ValueError(f"Output {where!r}: only a list has item fields")
        if len(set(o.item_fields)) != len(o.item_fields):
            raise ValueError(f"Output {where!r}: an item field is declared twice")
        for f in o.item_fields:
            if not (isinstance(f, str) and "." not in f and valid_path(f)):
                raise ValueError(f"Output {where!r}: item field {f!r} must be a single key")
        declared[o.path] = o
    _check_truncated(type_name, tuple(entry))


#: A list runner's ``truncated`` object: exactly these children, in this order, right after it.
_TRUNCATED_CHILDREN: Tuple[Tuple[str, str], ...] = (
    ("truncated.field", "string"),
    ("truncated.kept", "number"),
    ("truncated.total", "number"),
)


def _check_truncated(type_name: str, entry: Tuple[OutputField, ...]) -> None:
    """An object ``truncated`` row (R46) is optional and immediately followed by exactly ``field`` (string), ``kept``
    and ``total`` (numbers), none of them optional. A boolean ``truncated`` (the comment write-backs) is left alone."""
    for i, o in enumerate(entry):
        if o.path != "truncated" or o.type != "object":
            continue
        where = f"{type_name}.truncated"
        if not o.optional:
            raise ValueError(f"Output {where!r}: a list's truncated note must be optional (present only when it cut)")
        children = [c for c in entry if c.path.startswith("truncated.")]
        following = entry[i + 1 : i + 1 + len(_TRUNCATED_CHILDREN)]
        if [(c.path, c.type) for c in following] != list(_TRUNCATED_CHILDREN) or len(children) != len(_TRUNCATED_CHILDREN):
            raise ValueError(f"Output {where!r}: must be followed by exactly field (string), kept and total (numbers)")
        if any(c.optional for c in following):
            raise ValueError(f"Output {where!r}: its field, kept and total are not optional")


def check_output_schema(
    registry: Dict[str, Any],
    schema: Optional[Dict[str, Tuple[OutputField, ...]]] = None,
    inputs: Optional[Dict[str, Dict[str, Tuple[str, ...]]]] = None,
    any_value: Optional[FrozenSet[Tuple[str, str]]] = None,
    foreach: Optional[Tuple[OutputField, ...]] = None,
    input_types: Optional[Dict[str, Dict[str, str]]] = None,
) -> None:
    """Raise ``ValueError`` (naming the type and the path or input) on any misdeclaration. Run at import by
    ``nodes``, like ``check_taints``: a block can't be registered without its output table, an ``output_fields``
    path can't go undeclared, and an entity input can't go without saying what it accepts. Only structure is checked
    here (a wording slip must never stop the backend from starting): descriptions are linted by
    ``description_problems``, in the tests. ``registry`` is duck-typed (``.inputs``, ``.output_fields``; inputs
    ``.name``, ``.kind``, ``.entity_type``)."""
    schema = OUTPUT_SCHEMA if schema is None else schema
    inputs = INPUT_CONTAINS if inputs is None else inputs
    any_value = ANY_VALUE_INPUTS if any_value is None else any_value
    foreach = FOREACH_OUTPUTS if foreach is None else foreach
    input_types = INPUT_TYPES if input_types is None else input_types

    missing = sorted(set(registry) - set(schema))
    if missing:
        raise ValueError(f"Node types without an output schema: {missing}")
    extra = sorted(set(schema) - set(registry))
    if extra:
        raise ValueError(f"Output schema for unknown node types: {extra}")
    for type_name, entry in schema.items():
        _check_entry(type_name, tuple(entry))
        paths = {o.path for o in entry}
        for f in getattr(registry[type_name], "output_fields", None) or []:
            if f not in paths:
                raise ValueError(f"Output field {type_name}.{f} is not declared in OUTPUT_SCHEMA")
    _check_entry("foreach", tuple(foreach))
    _check_entry("block", BLOCK_OUTPUTS)
    # CF-7: block_status / block_error are every block's own result; no table may declare a root of either name.
    for type_name, entry in list(schema.items()) + [("foreach", tuple(foreach))]:
        for o in entry:
            if o.path.split(".", 1)[0] in BLOCK_META_PATHS:
                raise ValueError(f"Output {type_name}.{o.path!r}: block_status and block_error are reserved for every block's result")

    overlap = sorted(f"{t}.{i}" for t, by_input in inputs.items() for i in by_input if (t, i) in any_value)
    if overlap:
        raise ValueError(f"Inputs both typed and any-value: {overlap}")
    named = [(t, i, "INPUT_CONTAINS") for t, by_input in inputs.items() for i in by_input]
    named += [(t, i, "ANY_VALUE_INPUTS") for t, i in sorted(any_value)]
    for t, i, table in named:
        node_type = registry.get(t)
        node_input = next((x for x in getattr(node_type, "inputs", None) or [] if x.name == i), None)
        if node_input is None or node_input.kind != "entity":
            raise ValueError(f"{table} names {t}.{i}, which is not an entity input of a registered type")
    for t, by_input in inputs.items():
        for i, kinds in by_input.items():
            if not kinds or any(k not in CONTAINS for k in kinds):
                raise ValueError(f"INPUT_CONTAINS {t}.{i}: give at least one kind, each one of {CONTAINS}")
    for t, by_input in input_types.items():
        for i, type_ in by_input.items():
            node_type = registry.get(t)
            node_input = next((x for x in getattr(node_type, "inputs", None) or [] if x.name == i), None)
            if node_input is None or node_input.kind != "entity":
                raise ValueError(f"INPUT_TYPES names {t}.{i}, which is not an entity input of a registered type")
            if type_ not in OUTPUT_TYPES:
                raise ValueError(f"INPUT_TYPES {t}.{i}: type {type_!r} is not one of {OUTPUT_TYPES}")

    for t, node_type in registry.items():
        for node_input in getattr(node_type, "inputs", None) or []:
            if node_input.kind != "entity":
                continue
            kinds = _input_contains_in(inputs, any_value, t, node_input.name, node_input.entity_type)
            if not kinds and (t, node_input.name) not in any_value:
                raise ValueError(f"Entity input {t}.{node_input.name} says nothing about what it accepts")
            if node_input.entity_type in CONTAINS and node_input.entity_type not in kinds:
                raise ValueError(f"Entity input {t}.{node_input.name} must accept its entity type {node_input.entity_type!r}")


#: A link in a description: a scheme (``https://``) or a bare ``www.`` host. The word "HTTP" alone is fine.
_LINK = re.compile(r"://|\bwww\.", re.IGNORECASE)


def description_problems(
    schema: Optional[Dict[str, Tuple[OutputField, ...]]] = None,
    foreach: Optional[Tuple[OutputField, ...]] = None,
) -> List[str]:
    """Every description that is not one plain sentence: empty, carrying a control character or a link. Run by the
    tests, never at import."""
    schema = OUTPUT_SCHEMA if schema is None else schema
    foreach = FOREACH_OUTPUTS if foreach is None else foreach
    problems: List[str] = []
    for type_name, entry in list(schema.items()) + [("foreach", foreach), ("block", BLOCK_OUTPUTS)]:
        for o in entry:
            text = o.description if isinstance(o.description, str) else ""
            if not text.strip():
                problems.append(f"{type_name}.{o.path}: the description is empty")
            elif _CONTROL.search(text):
                problems.append(f"{type_name}.{o.path}: the description has a control character")
            elif _LINK.search(text):
                problems.append(f"{type_name}.{o.path}: the description has a link")
    return problems


def _input_contains_in(
    inputs: Dict[str, Dict[str, Tuple[str, ...]]],
    any_value: FrozenSet[Tuple[str, str]],
    type_name: str,
    input_name: str,
    entity_type: Optional[str],
) -> Tuple[str, ...]:
    """``input_contains`` over given tables (a check on a copy)."""
    if (type_name, input_name) in any_value:
        return ()
    explicit = inputs.get(type_name, {}).get(input_name)
    if explicit is not None:
        return tuple(explicit)
    if entity_type in CONTAINS:
        return (entity_type,)
    return ()


def missing_outputs(outputs: Tuple[OutputField, ...], data: Any) -> List[str]:
    """The declared, non-optional paths absent from ``data`` (dict keys only). A key present with null counts as
    present; a child is required only when its parent's value is a dict."""
    missing: List[str] = []
    for o in outputs:
        if o.optional:
            continue
        *parents, last = o.path.split(".")
        cur: Any = data
        for part in parents:
            cur = cur.get(part) if isinstance(cur, dict) else None
        if not isinstance(cur, dict):
            if not parents:
                missing.append(o.path)
            continue
        if last not in cur:
            missing.append(o.path)
    return missing
