"""PB-1: email and identity starter templates (Office 365, Mimecast, Duo, UBA, BeyondTrust; PB-9: Office 365 OAuth
consent, admin role or MFA method changes).

An account is disabled only through the IAM tool chosen in the customer's Shuffle (category IAM), behind a prompt and
the approval gate. An alert launch fills a user only when the alert's event data carries one
(``domain.scenarios.TYPED_ONLY_ENTITIES``): the templates built on one say to type it in the run inputs otherwise and
are suggested only for an alert that carries it (``needs``). The containment question follows the event
search whatever it found, so a source named differently never hides it.
"""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List

from app.playbooks.services.scenario_templates.kit import TYPE_USER
from app.playbooks.services.scenario_templates.kit import any_tool
from app.playbooks.services.scenario_templates.kit import case
from app.playbooks.services.scenario_templates.kit import case_note
from app.playbooks.services.scenario_templates.kit import check
from app.playbooks.services.scenario_templates.kit import comment
from app.playbooks.services.scenario_templates.kit import edge
from app.playbooks.services.scenario_templates.kit import ent
from app.playbooks.services.scenario_templates.kit import extract
from app.playbooks.services.scenario_templates.kit import fmt
from app.playbooks.services.scenario_templates.kit import gate
from app.playbooks.services.scenario_templates.kit import host_block
from app.playbooks.services.scenario_templates.kit import intel
from app.playbooks.services.scenario_templates.kit import node
from app.playbooks.services.scenario_templates.kit import octi
from app.playbooks.services.scenario_templates.kit import present
from app.playbooks.services.scenario_templates.kit import ref
from app.playbooks.services.scenario_templates.kit import search
from app.playbooks.services.scenario_templates.kit import tag
from app.playbooks.services.scenario_templates.kit import template
from app.playbooks.services.scenario_templates.kit import vt

MALICIOUS = "last_analysis_stats.malicious"
#: PB-9: Office 365 audit operations that grant an app access, give an account an admin role or change its MFA methods,
#: by their Unified Audit Log names (``?`` stands for each space, so no quote is needed): an OAuth consent or permission
#: grant, a role member added, security info registered or deleted, and an "Update user." whose modified properties name
#: a StrongAuthentication setting (how Entra ID logs an MFA method change). No double quote and no brace.
O365_CONSENT_ROLE_MFA = (
    "data_office365_Operation:(Consent?to?application* OR Add?OAuth2PermissionGrant* OR Add?delegated?permission?grant* OR "
    "Add?app?role?assignment* OR Add?member?to?role* OR *security?info*) OR (data_office365_Operation:Update?user* AND "
    "data_office365_ModifiedProperties:*StrongAuthentication*)"
)
IAM_TOOL = "Uses the IAM tool chosen in this customer's Shuffle; Validate names any input still to set. The change waits for an approval."


def _source(vendor: str) -> str:
    return f"Change the Search events block's source to this customer's {vendor} event source if it is named differently."


def _sign_in() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "dis",
        "Disable this user account? Review the sign-in IP checks and the user's Office 365 events in the run first.",
        "Disable user",
        "Skip",
    )
    done = "User account disabled after a suspicious sign-in review, via a playbook."
    nodes = [
        present("has_user", "user"),
        search("events", "Office365", "", "7d", phrase=ent("user")),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        octi("octi", ent("ip")),
        intel("intel", ent("ip")),
        *gate_nodes,
        any_tool("disable", "shuffle_action_change", "IAM", "Disable user", ent("user")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("has_ip", "vt", "true"),
        edge("has_ip", "octi", "true"),
        edge("has_ip", "intel", "true"),
        edge("events", "dis_ask"),
        *gate_edges,
        edge("dis_go", "disable", "true"),
        edge("disable", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "o365-suspicious-sign-in",
        "Office 365 suspicious sign-in or impossible travel",
        "Use it on an Office 365 risky sign-in, impossible travel or unfamiliar location alert. It checks the sign-in IP "
        "in VirusTotal, OpenCTI and SOCFortress threat intel, searches the user's last 7 days of Office 365 events, then "
        "asks whether to disable the account; once approved it also opens a case and documents it. "
        + TYPE_USER
        + " "
        + IAM_TOOL
        + " "
        + _source("Office365"),
        scenario="email-identity",
        vendors=["office365"],
        kinds=["identity", "enrichment", "response", "prompt", "case"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


def _inbox_rule() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "dis",
        "Disable this user account? Review the user's inbox rule changes in the run first.",
        "Disable user",
        "Skip",
    )
    done = "User account disabled after a malicious inbox rule review, via a playbook."
    nodes = [
        present("has_user", "user"),
        search("events", "Office365", "New-InboxRule OR Set-InboxRule OR UpdateInboxRules", "7d", phrase=ent("user")),
        check("found", ref("events", "total"), "greater_than", "0"),
        tag("tag", "inbox-rule"),
        *gate_nodes,
        any_tool("disable", "shuffle_action_change", "IAM", "Disable user", ent("user")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("found", "tag", "true"),
        edge("events", "dis_ask"),
        *gate_edges,
        edge("dis_go", "disable", "true"),
        edge("disable", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "o365-malicious-inbox-rule",
        "Office 365 malicious inbox rule",
        "Use it on an inbox rule that forwards, deletes or hides mail. It searches the user's last 7 days of Office 365 "
        "events for inbox rule changes, tags the alert inbox-rule when there are any, then asks whether to disable the "
        "account; once approved it also opens a case and documents it. " + TYPE_USER + " " + IAM_TOOL + " " + _source("Office365"),
        scenario="email-identity",
        vendors=["office365"],
        kinds=["identity", "phishing", "response", "prompt", "case"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


def _mass_download() -> Dict[str, Any]:
    nodes = [
        present("has_user", "user"),
        search("events", "Office365", "FileDownloaded OR FileSyncDownloadedFull", "24h", phrase=ent("user")),
        fmt(
            "summary",
            "Office 365 file downloads by user {{1}} in the last 24 hours: {{2}}. Case opened via a playbook.",
            ent("user"),
            ref("events", "total"),
        ),
        case("case"),
        case_note("case_note", "case", ref("summary", "text")),
        tag("tag", "mass-download"),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("summary", "case"),
        edge("case", "case_note"),
        edge("case_note", "tag"),
    ]
    return template(
        "o365-mass-download",
        "Office 365 mass file download",
        "Use it on a SharePoint or OneDrive mass download alert. It counts the user's file download events over the last "
        "24 hours, always opens a case with the download count and tags the alert. It changes nothing on the account. "
        + TYPE_USER
        + " "
        + _source("Office365"),
        scenario="email-identity",
        vendors=["office365"],
        kinds=["identity", "case", "hunt"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


def _duo() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "dis",
        "Disable this user account? It may be under an MFA fatigue attack: review the denied and fraud pushes in the run.",
        "Disable user",
        "Skip",
    )
    # PB-12: no password reset. A tool's Reset Password usually takes the new password as an input, which CoPilot never
    # offers (a secret), and a category block it can't resolve refuses the whole launch (as ``shuffle-any-iam-disable-user``).
    done = "User account disabled after a review of denied or fraudulent Duo pushes, via a playbook."
    nodes = [
        present("has_user", "user"),
        search("events", "Duo", "denied OR fraud", "24h", phrase=ent("user")),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        intel("intel", ent("ip")),
        *gate_nodes,
        any_tool("disable", "shuffle_action_change", "IAM", "Disable user", ent("user")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("has_ip", "vt", "true"),
        edge("has_ip", "intel", "true"),
        edge("events", "dis_ask"),
        *gate_edges,
        edge("dis_go", "disable", "true"),
        edge("disable", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "duo-mfa-fatigue",
        "Duo MFA fatigue (push bombing)",
        "Use it on a Duo alert about many denied or fraud-reported pushes. It searches the user's denied and fraud Duo "
        "events over the last 24 hours, checks the source IP in VirusTotal and SOCFortress threat intel, then asks whether "
        "to disable the account; once approved it also opens a case and documents it. It never resets the password: a "
        "tool's Reset Password action usually takes the new password as an input, which CoPilot never offers (a secret), "
        "so reset it in the IAM tool itself. " + TYPE_USER + " " + IAM_TOOL + " " + _source("Duo"),
        scenario="email-identity",
        vendors=["duo"],
        kinds=["identity", "enrichment", "response", "prompt", "case"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


def _mimecast() -> Dict[str, Any]:
    nodes = [
        present("has_url", "url"),
        # VirusTotal takes no URL (CoPilot's lookup refuses one): it gets the link's domain, OpenCTI the whole link. The
        # extractor takes the link's host when it is a domain name (never an IP address), so the note names the one
        # VirusTotal was asked about (PB-12).
        extract("url_domain", ent("url"), "url_domain"),
        check("has_url_domain", ref("url_domain", "match"), "is_present"),
        vt("vt_url", ref("url_domain", "match")),
        octi("octi_url", ent("url")),
        fmt(
            "url_summary",
            "Link {{1}} checked via a playbook. VirusTotal engines flagging its domain {{2}} as malicious: {{3}}. OpenCTI " "score: {{4}}.",
            ent("url"),
            ref("url_domain", "match"),
            ref("vt_url", MALICIOUS),
            ref("octi_url", "score"),
        ),
        comment("url_note", ref("url_summary", "text")),
        present("has_hash", "hash"),
        vt("vt_hash", ent("hash")),
        octi("octi_hash", ent("hash")),
        fmt(
            "hash_summary",
            "Attachment {{1}} checked via a playbook. VirusTotal engines flagging it as malicious: {{2}}. OpenCTI score: " "{{3}}.",
            ent("hash"),
            ref("vt_hash", MALICIOUS),
            ref("octi_hash", "score"),
        ),
        comment("hash_note", ref("hash_summary", "text")),
        case("case"),
        case_note("case_note", "case", "Phishing email triaged via a playbook: the link and attachment checks are in the playbook run."),
    ]
    edges = [
        edge("has_url", "url_domain", "true"),
        edge("url_domain", "has_url_domain"),
        edge("has_url_domain", "vt_url", "true"),
        edge("has_url", "octi_url", "true"),
        edge("url_summary", "url_note"),
        edge("has_hash", "vt_hash", "true"),
        edge("has_hash", "octi_hash", "true"),
        edge("hash_summary", "hash_note"),
        edge("case", "case_note"),
    ]
    return template(
        "mimecast-phishing-with-case",
        "Mimecast phishing email with a case",
        "Use it on a Mimecast phishing, URL Protect or attachment alert. It checks the email's link (the URL in OpenCTI "
        "and its domain in VirusTotal) and its attachment hash in VirusTotal and OpenCTI, notes each verdict on the alert "
        "(one the alert doesn't carry is skipped), then opens a case for the email. A link with an IP address for a host "
        "names no domain: it is not sent to VirusTotal and gets no note, and its OpenCTI check stays in the playbook run. "
        "Nothing to pick before running.",
        scenario="email-identity",
        vendors=["mimecast"],
        kinds=["phishing", "enrichment", "case"],
        nodes=nodes,
        edges=edges,
    )


def _uba() -> Dict[str, Any]:
    nodes = [
        node("ad", "alert_details"),
        node("ac", "alert_comments"),
        present("has_user", "user"),
        search("events", "Wazuh", "", "7d", phrase=ent("user")),
        fmt(
            "summary",
            "UBA anomaly for user {{1}} reviewed via a playbook. Events naming the user in the last 7 days: {{2}}.",
            ent("user"),
            ref("events", "total"),
        ),
        comment("note", ref("summary", "text")),
        tag("tag", "uba-reviewed"),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("summary", "note"),
        edge("note", "tag"),
        edge("ad", "tag"),
        edge("ac", "tag"),
    ]
    return template(
        "uba-anomalous-user",
        "UBA anomalous user triage",
        "Use it on a SOCFortress UBA alert about an account behaving unusually. It reads the alert and its comments, "
        "counts the user's last 7 days of events, notes the count and tags the alert uba-reviewed. It changes nothing on "
        "the account; it comments on and tags the alert. " + TYPE_USER + " " + _source("Wazuh"),
        scenario="email-identity",
        vendors=["uba"],
        kinds=["identity", "triage", "hunt"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


def _beyondtrust() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "dis",
        "Disable this user account? Review the user's BeyondTrust sessions in the run first.",
        "Disable user",
        "Skip",
    )
    done = "User account disabled after a BeyondTrust remote session review, via a playbook."
    nodes = [
        present("has_user", "user"),
        search("events", "BeyondTrust", "", "7d", phrase=ent("user")),
        present("has_host", "host"),
        host_block("info", "agent_info"),
        present("has_ip", "ip"),
        vt("vt", ent("ip")),
        *gate_nodes,
        any_tool("disable", "shuffle_action_change", "IAM", "Disable user", ent("user")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("has_host", "info", "true"),
        edge("has_ip", "vt", "true"),
        edge("events", "dis_ask"),
        *gate_edges,
        edge("dis_go", "disable", "true"),
        edge("disable", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "beyondtrust-session-review",
        "BeyondTrust remote access session review",
        "Use it on a BeyondTrust remote support or privileged access session alert. It searches the user's last 7 days of "
        "BeyondTrust sessions, reads the target host's details and checks the source IP in VirusTotal, then asks whether "
        "to disable the account; once approved it also opens a case and documents it. "
        + TYPE_USER
        + " "
        + IAM_TOOL
        + " "
        + _source("BeyondTrust"),
        scenario="email-identity",
        vendors=["beyondtrust"],
        kinds=["identity", "enrichment", "response", "prompt", "case"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


def _consent_or_mfa() -> Dict[str, Any]:
    gate_nodes, gate_edges = gate(
        "dis",
        "Disable this user account? Review the consent, admin role and MFA method changes in the run first.",
        "Disable user",
        "Skip",
    )
    done = "User account disabled after a consent, admin role or MFA method change review, via a playbook."
    nodes = [
        present("has_user", "user"),
        search("events", "Office365", O365_CONSENT_ROLE_MFA, "7d", phrase=ent("user")),
        fmt(
            "summary",
            "Consent, admin role and MFA method changes for user {{1}} reviewed via a playbook. Matching Office 365 events in "
            "the last 7 days: {{2}}.",
            ent("user"),
            ref("events", "total"),
        ),
        comment("review_note", ref("summary", "text")),
        *gate_nodes,
        any_tool("disable", "shuffle_action_change", "IAM", "Disable user", ent("user")),
        comment("note", done),
        case("case"),
        case_note("case_note", "case", done),
    ]
    edges = [
        edge("has_user", "events", "true"),
        edge("summary", "review_note"),
        # The question follows the search whatever it found (a source named differently is no reason not to ask).
        edge("events", "dis_ask"),
        *gate_edges,
        edge("dis_go", "disable", "true"),
        edge("disable", "note"),
        edge("note", "case"),
        edge("case", "case_note"),
    ]
    return template(
        "o365-oauth-consent-or-mfa-change",
        "Office 365 OAuth consent, admin role or MFA method change",
        "Use it on an Office 365 alert about an OAuth app consent or permission grant, an admin role assignment or an MFA "
        "method change (security info registered or deleted, a StrongAuthentication setting updated). It searches the "
        "user's last 7 days of Office 365 events for consents, permission grants, role members added and MFA method "
        "changes, notes how many it found, then asks whether to disable the account; once approved it also opens a case "
        "and documents it. " + TYPE_USER + " " + IAM_TOOL + " " + _source("Office365"),
        scenario="email-identity",
        vendors=["office365"],
        kinds=["identity", "hunt", "response", "prompt", "case"],
        nodes=nodes,
        edges=edges,
        needs=["user"],
    )


IDENTITY: List[Dict[str, Any]] = [
    _sign_in(),
    _inbox_rule(),
    _mass_download(),
    _duo(),
    _mimecast(),
    _uba(),
    _beyondtrust(),
    _consent_or_mfa(),
]
