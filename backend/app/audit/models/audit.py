"""SQLModel table + action vocabulary for the SOC analyst audit log (issue #943).

This is a purpose-built, action-oriented audit trail — distinct from `log_entries`
(`app/db/universal_models.py:LogEntry`), which is an HTTP error log. The audit log records
*who did what, to which entity, when, and with what result*, with optional before/after
values, so the platform can answer accountability/compliance questions.

Design notes:
- `actor_user_id` is deliberately NOT a foreign key, and `actor_username` / `customer_code`
  are denormalized snapshots. An audit record must survive deletion or rename of the user
  or customer it references — a hard FK with cascade would erase history (the opposite of
  what an audit log is for).
- `old_value` / `new_value` are JSON so an action can capture a structured before/after
  (e.g. {"role_id": 2} -> {"role_id": 1}).
- The table is intended to be append-only. Do not expose a general-purpose purge/edit path
  on it (see the implementation plan); retention should be policy-driven, not ad hoc.
"""
from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import JSON
from sqlalchemy import Column
from sqlmodel import Field
from sqlmodel import SQLModel


class AuditAction(str, Enum):
    """Canonical action identifiers, namespaced as `<domain>.<verb>`.

    Phase 1 covers authentication, user/role management, connectors, agents, response
    actions, cases and the file data store. Add new members here as coverage grows — the
    value is the stable string persisted to the `action` column.
    """

    # Authentication
    AUTH_LOGIN = "auth.login"
    AUTH_LOGIN_FAILED = "auth.login_failed"
    AUTH_LOGOUT = "auth.logout"

    # Users / RBAC
    USER_CREATE = "user.create"
    USER_DELETE = "user.delete"
    USER_UPDATE = "user.update"
    USER_ROLE_CHANGE = "user.role_change"
    # An admin chose a user's password (temporary, reset or new account), and the user's own
    # change that replaces it (#1277)
    USER_PASSWORD_CHANGE_REQUIRED = "user.password_change_required"
    USER_PASSWORD_CHANGE = "user.password_change"
    # An account disabled or enabled again, by a SOC admin or a customer admin (#1296)
    USER_DISABLE = "user.disable"
    USER_ENABLE = "user.enable"
    # A SOC admin makes a portal user an administrator of one of their customers, or not (#1296)
    CUSTOMER_ADMIN_UPDATE = "customer_admin.update"
    # What a customer admin does to their customer's portal users from the portal (#1296)
    CUSTOMER_USER_INVITE = "customer_user.invite"
    CUSTOMER_USER_TOTP_RESET = "customer_user.totp_reset"
    CUSTOMER_USER_PASSWORD_RESET = "customer_user.password_reset"
    # A portal user made read-only on one of their customers, or allowed to change data again,
    # by a SOC admin or a customer admin (#1312)
    CUSTOMER_USER_READ_ONLY_UPDATE = "customer_user.read_only_update"
    # A user's own two-factor authentication, set up or turned off from their profile (#1298)
    USER_TOTP_ENABLE = "user.totp_enable"
    USER_TOTP_DISABLE = "user.totp_disable"

    # Connectors
    CONNECTOR_CREATE = "connector.create"
    CONNECTOR_UPDATE = "connector.update"
    CONNECTOR_DELETE = "connector.delete"
    # A customer's GravityZone told where to push its events (its Bitdefender connector).
    BITDEFENDER_PUSH_SETTINGS = "bitdefender.push_settings"

    # Agents / assets
    AGENT_DELETE = "agent.delete"
    AGENT_CRITICALITY_CHANGE = "agent.criticality_change"
    # The Velociraptor client set by hand on an agent, or unpinned: everything CoPilot does on the
    # agent's machine goes to that client. Refusals too, with the agents that have the client.
    AGENT_VELOCIRAPTOR_ID_CHANGE = "agent.velociraptor_id_change"
    # What the SOC records about an agent (#1410): role, services, owner, business unit and notes
    # (old and new values), and its tags one at a time.
    AGENT_ASSET_CONTEXT_UPDATE = "agent.asset_context_update"
    AGENT_ASSET_CONTEXT_DELETE = "agent.asset_context_delete"
    AGENT_ASSET_TAG_ADD = "agent.asset_tag_add"
    AGENT_ASSET_TAG_REMOVE = "agent.asset_tag_remove"
    # The rules that give agents their criticality by tag (#1434). Each level one changes is an
    # `agent.criticality_change` of its own, written in the same transaction.
    CRITICALITY_RULE_CREATE = "criticality_rule.create"
    CRITICALITY_RULE_UPDATE = "criticality_rule.update"
    CRITICALITY_RULE_DELETE = "criticality_rule.delete"

    # Velociraptor response actions
    RESPONSE_QUARANTINE = "response.quarantine"
    RESPONSE_COMMAND_EXECUTE = "response.command_execute"
    ARTIFACT_COLLECT = "artifact.collect"
    COPILOT_ACTION_INVOKE = "response.copilot_action_invoke"
    SYSMON_CONFIG_DEPLOY = "response.sysmon_deploy"
    # Sysmon-health rollout to a Windows group: sensor-health rules, watchdog/reload scripts, agent.conf wodles.
    SYSMON_HEALTH_APPLY = "response.sysmon_health_apply"
    # This CoPilot's default Sysmon config replaced (it pre-fills "Add new Configuration"). The row identifies the
    # config by its sha256 and size; the XML itself is never stored.
    SYSMON_CONFIG_DEFAULT_SAVE = "response.sysmon_default_save"
    # A signed SOCFortress release stored as that default (or an equal default adopted) by the default sync: the
    # scheduled job (actor "system", no user id) or an admin's Sync now. Identified by release number, commit and
    # sha256; the XML itself is never stored.
    SYSMON_DEFAULT_SYNC = "response.sysmon_default_sync"
    # A customer's own install folder set or cleared (the folder __INSTALLDIRNAME__ stands for in its paths,
    # app/active_response/services/sysmon_install_dir.py), with the old and new folder
    SYSMON_INSTALL_DIR_UPDATE = "response.sysmon_install_dir_update"
    # The weekly Sysmon noise statistics sent to SOCFortress (app/active_response/services/sysmon_stats/). Every row
    # identifies a report by week, customer pseudonym, payload sha256 and counts; no value, payload or license key.
    # A report POST (the scheduled job, actor "system", or an admin's Send now)
    SYSMON_STATS_SEND = "response.sysmon_stats_send"
    # A signed SOCFortress Wazuh rules release (app/wazuh_rule_packs/) stored, or refused: by the hourly check (actor
    # "system") or an admin's Check now or upload. Identified by release number, commit and hashes; no rule file.
    WAZUH_RULES_RELEASE_SYNC = "wazuh_rules.release_sync"
    # A pack's update dismissed or shown again on the SOCFortress packs tab (until the pack changes again)
    WAZUH_RULES_PACK_IGNORE = "wazuh_rules.pack_ignore"
    # SOCFortress packs deployed to the Wazuh manager (app/wazuh_rule_packs/services/deploy.py), or a deploy refused:
    # the release, every file written or deleted with its SHA-256 before and after, the outcome; never a rule file
    WAZUH_RULES_DEPLOY = "wazuh_rules.deploy"
    # A deployment rolled back: its files put back as they were before it, and the manager restarted on them
    WAZUH_RULES_ROLLBACK = "wazuh_rules.rollback"
    # A customer's sharing turned off or on, or its redaction hint (its own domains) changed
    SYSMON_STATS_SHARING = "response.sysmon_stats_sharing"
    # A withdraw request: SOCFortress asked to delete a customer's stored reports
    SYSMON_STATS_WITHDRAW = "response.sysmon_stats_withdraw"
    # The pause set after SOCFortress refused a report for its content, cleared by an admin
    SYSMON_STATS_RESUME = "response.sysmon_stats_resume"

    # Cases
    CASE_CREATE = "case.create"
    # Status changes and comments on alerts and cases, by the SOC or a portal user, so a customer's
    # audit log answers who closed what and who said what (#1298). A comment's text is never stored.
    CASE_STATUS_CHANGE = "case.status_change"
    CASE_COMMENT_CREATE = "case.comment_create"
    CASE_COMMENT_EDIT = "case.comment_edit"
    CASE_COMMENT_DELETE = "case.comment_delete"

    # Alert triage
    ALERT_VERDICT_SET = "alert.verdict_set"
    ALERT_VERDICT_CLEAR = "alert.verdict_clear"
    ALERT_STATUS_CHANGE = "alert.status_change"
    ALERT_COMMENT_CREATE = "alert.comment_create"
    ALERT_COMMENT_EDIT = "alert.comment_edit"
    ALERT_COMMENT_DELETE = "alert.comment_delete"

    # Customer PDF reports: generated, downloaded and deleted (#1298)
    REPORT_GENERATE = "report.generate"
    REPORT_DOWNLOAD = "report.download"
    REPORT_DELETE = "report.delete"

    # AI Analyst from the Customer Portal (#1215)
    AI_ANALYSIS_REQUEST = "ai_analysis.request"
    AI_REPORT_SETTINGS_UPDATE = "ai_report.settings_update"
    # The Customer Portal's Activity page switch, per customer (#1284).
    ACTIVITY_SETTINGS_UPDATE = "activity.settings_update"
    # The Customer Portal's Exposure page switch, per customer (#1289).
    EXPOSURE_SETTINGS_UPDATE = "exposure.settings_update"
    # The languages a customer's portal users may pick (#1310).
    PORTAL_LANGUAGES_SETTINGS_UPDATE = "portal_languages.settings_update"
    # The Customer Portal's Audit Log page switch, per customer (#1298).
    AUDIT_SETTINGS_UPDATE = "audit.settings_update"
    # "Ask the SOC" from the Customer Portal (#1305): a portal user's question (refusals as
    # failures), the SOC marking one answered by hand, and the per-customer switch.
    SOC_REQUEST_CREATE = "soc_request.create"
    SOC_REQUEST_ANSWER = "soc_request.answer"
    SOC_REQUEST_SETTINGS_UPDATE = "soc_request.settings_update"
    # Threat Intel enrichment of IOCs in the Customer Portal (#1318): a lookup that reached
    # VirusTotal or OpenCTI (failure when no source answered), and the per-customer switch.
    IOC_ENRICHMENT_LOOKUP = "ioc_enrichment.lookup"
    IOC_ENRICHMENT_SETTINGS_UPDATE = "ioc_enrichment.settings_update"

    # Talon v2 chat action proposals, decided and run in CoPilot (talon-analyst M5-11). A
    # quarantine run this way also records RESPONSE_QUARANTINE, from its own route.
    TALON_ACTION_APPROVE = "talon_action.approve"
    TALON_ACTION_DENY = "talon_action.deny"
    TALON_ACTION_EXECUTE = "talon_action.execute"
    # An admin's per-customer Talon budget override (talon-analyst M5-9a, FR-COST-4), with the old
    # and new ceilings; refused attempts are recorded as failures.
    TALON_BUDGET_UPDATE = "talon_budget.update"
    # The per-customer automation policy and the global automation switch (talon-analyst AP-2,
    # D85), with the old and new values (raising level 3 or 4: the admin's risk acknowledgement);
    # and each automated start the Talon service account was given a slot for, recorded in the
    # same transaction as its talon_automation_start row, before the flow starts.
    TALON_AUTOMATION_POLICY_UPDATE = "talon_automation.policy_update"
    TALON_AUTOMATION_START = "talon_automation.start"
    # A person's judgment of an automated start or dry run (talon-analyst AP-2b, D104): the evidence
    # levels 2-4 earn auto from. The gate's own changes (a promotion, a demotion, a new investigation
    # model) are talon_automation.policy_update rows, a demotion's with "agreement gate" as actor.
    TALON_AUTOMATION_JUDGMENT = "talon_automation.judgment"
    # A Talon memory forgotten from the AI Analyst page's Memory tab: a customer's one-off review
    # lesson or chat `remember` lesson, or one of the caller's own chat memories. Refusals (by
    # CoPilot or by talon-analyst) are recorded as failures.
    TALON_MEMORY_FORGET = "talon_memory.forget"
    # An ops finding acknowledged, muted or reopened, or an ops job run now, from the AI Analyst
    # page's Ops tab (talon-analyst D96, plan OJ-5). Every request sent to talon-analyst is recorded;
    # its refusals as failures, no answer as unknown.
    TALON_OPS_ACKNOWLEDGE = "talon_ops.acknowledge"
    TALON_OPS_MUTE = "talon_ops.mute"
    TALON_OPS_REOPEN = "talon_ops.reopen"
    TALON_OPS_RUN = "talon_ops.run"
    # The per-customer Talon portal chat settings (talon-analyst D97, PC-3): an admin's change, or
    # the chat turned off because the customer's AI reports were, with the old and new values.
    TALON_PORTAL_CHAT_UPDATE = "talon_portal_chat.update"

    # What the SOC records about a customer (talon-analyst D98), with the old and new values
    CUSTOMER_KNOWLEDGE_CREATE = "customer_knowledge.create"
    CUSTOMER_KNOWLEDGE_UPDATE = "customer_knowledge.update"
    CUSTOMER_KNOWLEDGE_DELETE = "customer_knowledge.delete"

    # Cloud security assessment with Prowler (#1328): a customer's cloud accounts (settings before
    # and after, never a credential), connection tests, scans started, cancelled or deleted, and
    # report downloads. Scheduled scans are the scheduler's and aren't recorded.
    CLOUD_ASSESSMENT_ACCOUNT_CREATE = "cloud_assessment.account_create"
    CLOUD_ASSESSMENT_ACCOUNT_UPDATE = "cloud_assessment.account_update"
    CLOUD_ASSESSMENT_ACCOUNT_DELETE = "cloud_assessment.account_delete"
    CLOUD_ASSESSMENT_CONNECTION_TEST = "cloud_assessment.connection_test"
    CLOUD_ASSESSMENT_SCAN_START = "cloud_assessment.scan_start"
    CLOUD_ASSESSMENT_SCAN_CANCEL = "cloud_assessment.scan_cancel"
    CLOUD_ASSESSMENT_SCAN_DELETE = "cloud_assessment.scan_delete"
    CLOUD_ASSESSMENT_REPORT_DOWNLOAD = "cloud_assessment.report_download"

    # External attack surface scanning (#1468): a customer's scan settings, the acknowledgement that
    # its end customer approved (with the version of the text the admin was shown), the domains, names
    # and ranges declared as its own, what is excluded, and the deployment's kill switch; the scans people
    # start and cancel, and what they decide about an asset. Each row is written in its change's own
    # transaction. Scheduled scans aren't audited.
    ATTACK_SURFACE_SETTINGS_UPDATE = "attack_surface.settings_update"
    ATTACK_SURFACE_APPROVAL_ACKNOWLEDGED = "attack_surface.approval_acknowledged"
    ATTACK_SURFACE_SEED_CREATE = "attack_surface.seed_create"
    ATTACK_SURFACE_SEED_DELETE = "attack_surface.seed_delete"
    ATTACK_SURFACE_EXCLUSION_CREATE = "attack_surface.exclusion_create"
    ATTACK_SURFACE_EXCLUSION_DELETE = "attack_surface.exclusion_delete"
    ATTACK_SURFACE_GLOBAL_UPDATE = "attack_surface.global_update"
    ATTACK_SURFACE_SCAN_START = "attack_surface.scan_start"
    ATTACK_SURFACE_SCAN_CANCEL = "attack_surface.scan_cancel"
    ATTACK_SURFACE_ASSET_RECHECK = "attack_surface.asset_recheck"
    ATTACK_SURFACE_ASSET_TRIAGE = "attack_surface.asset_triage"
    ATTACK_SURFACE_ASSET_CRITICALITY = "attack_surface.asset_criticality"
    ATTACK_SURFACE_ASSET_AGENTS = "attack_surface.asset_agents"
    ATTACK_SURFACE_ASSET_DISMISS = "attack_surface.asset_dismiss"
    ATTACK_SURFACE_ASSET_RESTORE = "attack_surface.asset_restore"

    # SOCFortress UBA per customer (#1241)
    UBA_MODE_CHANGE = "uba.mode_change"
    UBA_ROLLBACK = "uba.rollback"

    # File data store
    DATASTORE_FILE_CREATE = "datastore.file_create"
    DATASTORE_FILE_DELETE = "datastore.file_delete"


class AuditResult(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    # The action was asked for and no answer came back: it may or may not have happened (a Talon
    # memory forget that timed out).
    UNKNOWN = "unknown"


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_log"

    id: Optional[int] = Field(default=None, primary_key=True)
    timestamp: datetime = Field(default_factory=datetime.utcnow, index=True)

    # Actor — snapshot, no FK (record must outlive the user).
    actor_user_id: Optional[int] = Field(default=None, index=True)
    actor_username: Optional[str] = Field(default=None, max_length=256, index=True)

    # Tenant — string snapshot, no FK (record must outlive the customer).
    customer_code: Optional[str] = Field(default=None, max_length=50, index=True)

    # What happened.
    action: str = Field(max_length=128, index=True)
    entity_type: Optional[str] = Field(default=None, max_length=128, index=True)
    entity_id: Optional[str] = Field(default=None, max_length=256)
    result: str = Field(default=AuditResult.SUCCESS.value, max_length=32, index=True)

    # Optional structured before/after and context.
    old_value: Optional[dict] = Field(default=None, sa_column=Column(JSON, nullable=True))
    new_value: Optional[dict] = Field(default=None, sa_column=Column(JSON, nullable=True))
    source_ip: Optional[str] = Field(default=None, max_length=64)
    details: Optional[str] = Field(default=None, max_length=5024)
