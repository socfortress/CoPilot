import type { NotificationTrigger } from "@/types/notifications"
import {
	ATTACK_SURFACE_TRIGGERS,
	AUTOMATION_TRIGGERS,
	CARD_TRIGGERS,
	isPortalTrigger,
	OPS_TRIGGER,
	SLA_TRIGGERS,
	WAZUH_RULES_TRIGGER
} from "@/types/notifications"

// The variables a notification template can reference, mirroring
// `build_context` in app/notifications/services/rendering.py.
//
// Kept as data rather than prose so the editor can show exactly what's
// available for the trigger being written against — a list that's wrong is
// worse than no list, because the operator finds out at send time when the
// route silently falls back to the channel default.

export interface TemplateVariable {
	name: string
	description: string
	// Shown in the editor's reference so the operator can see the shape without
	// running a preview.
	example?: string
}

// Available on every event regardless of trigger. These are a fixed contract:
// a typo in one is an error at render time, not an empty string.
export const COMMON_VARIABLES: TemplateVariable[] = [
	{ name: "severity", description: "Critical / High / Medium / Low / Informational", example: "High" },
	{
		name: "customer_code",
		description: "The customer this event belongs to. Empty on internal routes.",
		example: "ACME"
	},
	{ name: "summary", description: "The event's body text — the AI summary, or the alert's description." },
	{ name: "subject", description: "One-line title for the event." },
	{ name: "link_url", description: "Deep link into CoPilot. May be empty.", example: "https://…/alerts/4821" },
	{ name: "entity_type", description: "alert, case or case_task." },
	{ name: "entity_id", description: "Numeric id of that entity.", example: "4821" },
	{ name: "trigger", description: "Which trigger fired this.", example: "alert_created" },
	{
		name: "context.…",
		description:
			"Free-form per-event extras. A missing key renders empty rather than failing, because the same trigger " +
			"carries different keys on different events.",
		example: "context.asset_name"
	},
	{
		name: "branding.…",
		description:
			"The customer's logo and brand colours, resolved the same way a PDF report's are. Keys: logo, title, " +
			"accent, accent_strong, accent_text.",
		example: "branding.accent_strong"
	}
]

// Aliases kept from before templates were Jinja, so anything written against
// the old string-substitution renderer keeps working.
export const LEGACY_ALIASES: TemplateVariable[] = [
	{ name: "alert_id", description: "Alias for entity_id." },
	{ name: "alert_name", description: "The alert's name, falling back to subject." },
	{ name: "report_url", description: "Alias for link_url." }
]

// Only populated on the assignment triggers. Offered elsewhere too — they
// render empty rather than failing — but listing them under a trigger that
// never sets them would invite templates that always have a hole in them.
export const ASSIGNMENT_VARIABLES: TemplateVariable[] = [
	{ name: "assignee", description: "Who it was assigned to.", example: "jdoe" },
	{ name: "actor", description: "Who did the assigning.", example: "asmith" },
	{ name: "context.title", description: "Title of the alert, case or task." }
]

// Set by the SLA triggers (#1187), on alerts and cases alike. `assignee` is the item's
// assignee (empty when nobody has it); there is no actor — a clock ran out, nobody acted.
const SLA_VARIABLES: TemplateVariable[] = [
	{ name: "context.title", description: "Title of the alert or case running late." },
	{ name: "context.clock", description: "Which target: acknowledge or resolve.", example: "resolve" },
	{ name: "context.due_at", description: "When the target is (or was) due, UTC.", example: "2026-09-01 12:00" },
	{ name: "context.opened_at", description: "When the item reached CoPilot, UTC.", example: "2026-09-01 04:00" },
	{
		name: "context.remaining_minutes",
		description: "Minutes left before the target. At risk only; empty on a breach.",
		example: "45"
	},
	{
		name: "context.overdue_minutes",
		description: "Minutes past the target. Breached only; empty when at risk.",
		example: "20"
	},
	{ name: "context.status", description: "The item's status when the notice was sent.", example: "IN_PROGRESS" },
	{ name: "assignee", description: "Who has the item. Empty when unassigned.", example: "jdoe" }
]

// Set by the customer question trigger (#1305): a portal user asked the SOC about an
// alert or a case. `actor` is who asked; there is no assignee.
const QUESTION_VARIABLES: TemplateVariable[] = [
	{
		name: "context.question",
		description: "The question, cut at 500 characters.",
		example: "Is this sign-in our VPN?"
	},
	{ name: "context.urgency", description: "What the customer picked: low, normal or high.", example: "high" },
	{ name: "context.asked_by", description: "The portal user who asked.", example: "jane.doe" },
	{ name: "context.title", description: "Name of the case or alert the question is about." },
	{ name: "context.request_id", description: "The question's id in CoPilot.", example: "42" }
]

// Set by Talon's ops findings (talon-analyst D96). `why` and `recommendation` are a model's
// text: escaped in HTML and Markdown templates, as written anywhere else.
const OPS_VARIABLES: TemplateVariable[] = [
	{
		name: "context.title",
		description: "The finding's title, written by Talon's job.",
		example: "WKSTN-014: not seen by Wazuh for 5 days"
	},
	{ name: "context.ops_finding.job", description: "The ops job that found it.", example: "quiet_endpoints" },
	{ name: "context.ops_finding.kind", description: "What it found.", example: "wazuh_quiet" },
	{
		name: "context.ops_finding.severity",
		description: "Talon's severity: info, low, medium or high.",
		example: "medium"
	},
	{
		name: "context.ops_finding.customer_code",
		description: "The customer; empty for a platform finding.",
		example: "ACME"
	},
	{
		name: "context.ops_finding.evidence_summary",
		description: "The evidence's simple fields, one line, made by CoPilot."
	},
	{ name: "context.ops_finding.why", description: "Why it matters, by Talon's model: untrusted plain text." },
	{
		name: "context.ops_finding.recommendation",
		description: "What to do, by Talon's model or the job's hint: untrusted plain text."
	},
	{
		name: "context.ops_finding.first_seen",
		description: "When the job first found it, UTC.",
		example: "2026-10-22T06:00:00Z"
	},
	{
		name: "context.ops_finding.last_seen",
		description: "The latest run that found it, UTC.",
		example: "2026-10-24T06:00:00Z"
	},
	{ name: "context.ops_finding.ops_url", description: "Link to the finding on the AI Analyst page's Ops tab." },
	{ name: "context.ops_finding_json", description: "The whole block as compact JSON, for a webhook body." }
]

// Set by Talon automation's agreement gate (talon-analyst AP-2b, D104). Every value is CoPilot's own:
// the gate's numbers and reason, the customer's code and the investigation model's name.
const AUTOMATION_VARIABLES: TemplateVariable[] = [
	{
		name: "context.title",
		description: "The event's title.",
		example: "Talon automation: level 2 for ACME has earned auto"
	},
	{ name: "context.automation.customer_code", description: "The customer whose level changed.", example: "ACME" },
	{ name: "context.automation.level", description: "The automation level, 2 to 4.", example: "2" },
	{ name: "context.automation.state", description: "earned or demoted.", example: "earned" },
	{
		name: "context.automation.code",
		description: "Why it was demoted: SHOULD_NOT_HAVE_RUN, AGREEMENT_FELL or MODEL_CHANGED; empty when earned.",
		example: "SHOULD_NOT_HAVE_RUN"
	},
	{
		name: "context.automation.reason",
		description: "The reason in words.",
		example: "2 'should not have run' marks in the last 30 days"
	},
	{
		name: "context.automation.agreed",
		description: "Decisions that agreed with Talon, in the 90-day window, on the current model.",
		example: "12"
	},
	{ name: "context.automation.decided", description: "Decisions counted.", example: "12" },
	{
		name: "context.automation.lower_bound",
		description: "The agreement's lower bound (one-sided 95% Wilson); earned at or above the floor.",
		example: "0.816"
	},
	{ name: "context.automation.upper_bound", description: "The agreement's upper bound.", example: "1.0" },
	{ name: "context.automation.floor", description: "The level's floor: 0.80, 0.85 or 0.90.", example: "0.8" },
	{
		name: "context.automation.target_mode",
		description: "The mode an admin chose for the level.",
		example: "auto"
	},
	{
		name: "context.automation.effective_mode",
		description: "The mode CoPilot enforces now.",
		example: "propose"
	},
	{
		name: "context.automation.model",
		description: "The investigation model the evidence counts for; empty before Talon named one.",
		example: "claude-sonnet-5-5"
	},
	{ name: "context.automation.policy_version", description: "The policy's version after the change.", example: "6" },
	{
		name: "context.automation.settings_url",
		description: "Link to the customer's AI Automation section, when COPILOT_URL is set."
	}
]

// Set by a stored SOCFortress Wazuh rules release (#1447): the signed manifest's numbers, commit and pack titles.
const WAZUH_RULES_VARIABLES: TemplateVariable[] = [
	{
		name: "context.title",
		description: "The event's title.",
		example: "SOCFortress Wazuh rules: release 742 changed 2 packs"
	},
	{ name: "context.wazuh_rules.sequence", description: "The release's number.", example: "742" },
	{ name: "context.wazuh_rules.previous_sequence", description: "The release stored before it.", example: "736" },
	{
		name: "context.wazuh_rules.commit",
		description: "The Wazuh-Rules commit it was built from.",
		example: "6c283d4c…"
	},
	{
		name: "context.wazuh_rules.created_at",
		description: "When that commit was made (UTC).",
		example: "2026-12-14T04:43:18Z"
	},
	{ name: "context.wazuh_rules.changed_pack_count", description: "How many packs changed.", example: "2" },
	{
		name: "context.wazuh_rules.changed_packs",
		description: "The changed packs (at most 20), each with id and title.",
		example: '[{"id": "windows-sysmon", "title": "Windows Sysmon"}]'
	},
	{
		name: "context.wazuh_rules.packs_url",
		description: "The SOCFortress packs tab in CoPilot.",
		example: "https://copilot.example.com/agents/detection-rules?tab=packs"
	}
]

// Set by a scan of a customer's external attack surface (#1468). Never what a scanned host wrote about itself:
// an asset is an address or a name, and a title and its advice are CoPilot's.
const ATTACK_SURFACE_VARIABLES: TemplateVariable[] = [
	{
		name: "context.title",
		description: "The event's title.",
		example: "Attack surface: 2 new exposures on 2 assets (ACME)"
	},
	{ name: "context.attack_surface.customer_code", description: "The customer.", example: "ACME" },
	{
		name: "context.attack_surface.found_by",
		description: "The scan in words, with who started it when a person did.",
		example: "the daily scan"
	},
	{
		name: "context.attack_surface.count",
		description: "How many new services or exposures the scan found in all.",
		example: "2"
	},
	{
		name: "context.attack_surface.asset_count",
		description: "On how many addresses and names.",
		example: "2"
	},
	{
		name: "context.attack_surface.severities",
		description: "How many of the new exposures have each severity. Empty for services.",
		example: '{"High": 1, "Medium": 1}'
	},
	{
		name: "context.attack_surface.services",
		description:
			"The new services (at most 20) to loop over, each with asset, port, transport, name, returned and seen_at. Empty for exposures.",
		example: '[{"asset": "203.0.113.10", "port": 3389, "transport": "tcp", …}]'
	},
	{
		name: "context.attack_surface.exposures",
		description:
			"The new exposures (at most 20, the most severe first) to loop over, each with asset, port, transport, severity, title, remediation, rule, identified, returned and seen_at. Empty for services.",
		example: '[{"severity": "High", "title": "Remote Desktop is open to the internet", …}]'
	},
	{
		name: "context.attack_surface.profile",
		description: "sample, daily, weekly or udp.",
		example: "daily"
	},
	{
		name: "context.attack_surface.started",
		description: "schedule, manual (Scan now) or recheck (Check again now).",
		example: "schedule"
	},
	{
		name: "context.attack_surface.started_by",
		description: "Who started it; empty for a scheduled scan.",
		example: "ana"
	},
	{ name: "context.attack_surface.scan_id", description: "The run's last job.", example: "318" },
	{
		name: "context.attack_surface.page_url",
		description: "Link to the customer's Attack Surface page, when COPILOT_URL is set."
	}
]

// Set by an automatic investigation's card (talon-analyst AP-5-6). Every value is CoPilot's mirror of
// the card, checked against its own job, alert, agent and catalogue: never the model's reason.
const CARD_VARIABLES: TemplateVariable[] = [
	{
		name: "context.title",
		description: "The event's title.",
		example: "Talon card waiting: Windows.System.DNSCache on WKSTN-014 (ACME, alert 4821)"
	},
	{ name: "context.talon_card.state", description: "waiting or expiring.", example: "waiting" },
	{ name: "context.talon_card.customer_code", description: "The alert's customer.", example: "ACME" },
	{ name: "context.talon_card.alert_id", description: "The alert the investigation ran for.", example: "4821" },
	{
		name: "context.talon_card.job_id",
		description: "The investigation's job.",
		example: "copilot-inv-4821-1796290000000"
	},
	{ name: "context.talon_card.card_id", description: "The card's id in Approvals." },
	{ name: "context.talon_card.level", description: "The collection's automation level, 1 to 4.", example: "2" },
	{
		name: "context.talon_card.artifact",
		description: "The Velociraptor artifact it would collect; Generic.Collectors.File for a single file.",
		example: "Windows.System.DNSCache"
	},
	{ name: "context.talon_card.hostname", description: "The host it would collect from.", example: "WKSTN-014" },
	{
		name: "context.talon_card.model",
		description: "The investigation model that proposed it.",
		example: "claude-sonnet-5-5"
	},
	{
		name: "context.talon_card.downgrade",
		description:
			"Why Talon proposed it instead of running it on Auto: flagged, policy or other; empty when it didn't.",
		example: "flagged"
	},
	{
		name: "context.talon_card.proposed_at",
		description: "When Talon proposed it, UTC.",
		example: "2026-12-03T09:00:00Z"
	},
	{
		name: "context.talon_card.expires_at",
		description: "When it expires, UTC; after that it never runs.",
		example: "2026-12-04T09:00:00Z"
	},
	{ name: "context.talon_card.alert_url", description: "Link to the alert, when COPILOT_URL is set." },
	{
		name: "context.talon_card.approvals_url",
		description: "Link to the AI Analyst page's Approvals tab, when COPILOT_URL is set."
	}
]

const ALERT_VARIABLES: TemplateVariable[] = [
	{ name: "context.asset_name", description: "Host the alert fired on.", example: "WKSTN-014" },
	{ name: "context.rule_level", description: "Wazuh rule level, when the source provides one.", example: "12" },
	{ name: "context.iocs", description: "Indicators extracted by the investigation. Loop over it — often absent." }
]

// The AI investigation report. Resolved only when a template mentions
// `ai_report`, so listing it here is also what tells an operator the cost is
// opt-in. Absent on most alerts — every example guards accordingly.
const AI_REPORT_VARIABLES: TemplateVariable[] = [
	{
		name: "context.ai_report.html",
		description: "The full report rendered as HTML, tables included. Use in an html-format template; email only.",
		example: "{% if context.ai_report %}{{ context.ai_report.html }}{% endif %}"
	},
	{ name: "context.ai_report.markdown", description: "The raw markdown source of the report." },
	{ name: "context.ai_report.summary", description: "The report's short summary." },
	{ name: "context.ai_report.recommended_actions", description: "The AI's suggested next steps." },
	{
		name: "context.ai_report.severity",
		description: "The AI's assessment of the finding — often lower than the alert's own severity.",
		example: "Medium"
	},
	{
		name: "context.ai_report.iocs",
		description: "Indicators with verdicts. Each has .value, .type, .vt_verdict and .vt_score.",
		example: "{% for i in context.ai_report.iocs %}{{ i.value }} ({{ i.vt_verdict }}){% endfor %}"
	},
	{
		name: "context.ai_report_v1",
		description:
			"The report as the structured payload v1 block (summary, recommended actions, alert, capped IOCs). Empty when the customer's AI Report setting is off.",
		example: "{% if context.ai_report_v1 %}{{ context.ai_report_v1.ioc_count }} IOCs{% endif %}"
	},
	{
		name: "context.ai_report_v1_json",
		description:
			"The same block as compact JSON, ready to embed in a JSON body. null when there is none. Use in text templates.",
		example: '{"findings": {{ context.ai_report_v1_json }}}'
	}
]

// Set only by the analyst sign-off trigger.
const REVIEW_VARIABLES: TemplateVariable[] = [
	{ name: "context.reviewer", description: "Username of the analyst who signed off.", example: "asmith" },
	{ name: "context.verdict", description: "Their overall verdict, when they gave one.", example: "up" },
	{ name: "context.report_id", description: "Id of the report that was reviewed." }
]

// The temporary-password email (#999). These are top-level extras supplied by
// `build_extra_context` in app/auth/services/temp_password_email.py, not event
// fields — which is why none of them lives under `context.`.
//
// This trigger's list is EXCLUSIVE rather than additive: an alert variable has
// no meaning in a password email, and `severity` would render "Informational"
// at a recipient who is not being told about a finding at all.
const TEMP_PASSWORD_VARIABLES: TemplateVariable[] = [
	{ name: "user_name", description: "Username of the account the password was issued for.", example: "jdoe" },
	{ name: "user_email", description: "Address the email is being sent to.", example: "jdoe@example.com" },
	{
		name: "temp_password",
		description: "The temporary password itself. A template that omits it sends the user nothing usable.",
		example: "Xk4mR-9pLzAq2Vth"
	},
	{
		name: "login_url",
		description: "Sign-in URL, built from COPILOT_URL. Empty when that is unset — guard it with {% if %}.",
		example: "https://copilot.example.com/login"
	},
	{
		name: "customer_name",
		description: "The customer's display name, falling back to their code. Empty for a user scoped to several.",
		example: "Acme Corp"
	},
	{ name: "organization_name", description: "Alias for customer_name." },
	{
		name: "branding.…",
		description:
			"The customer's logo and brand colours, resolved the same way a PDF report's are. Keys: logo, title, " +
			"accent, accent_strong, accent_soft, accent_text.",
		example: "branding.accent_strong"
	}
]

// The Customer Portal's emails to its users (#1282): top-level extras supplied by
// `build_extra_context` in app/customer_portal/services/notification_email.py, plus the
// envelope fields that mean something there. EXCLUSIVE, like the password email's list:
// alert-route variables (IOCs, the AI report, the assignee) are never set on these.
const PORTAL_VARIABLES: TemplateVariable[] = [
	{ name: "user_name", description: "Username of the portal user the email is for.", example: "jdoe" },
	{
		name: "customer_name",
		description: "The customer's display name. Empty in a summary covering several customers.",
		example: "Acme Corp"
	},
	{ name: "organization_name", description: "Alias for customer_name." },
	{
		name: "subject",
		description: "The notification's title. In the daily summary, the summary's own title.",
		example: "The SOC is waiting on your reply: Suspicious login"
	},
	{ name: "summary", description: "The notification's text, or its title when it has none." },
	{ name: "severity", description: "The alert's severity; Informational for cases and reports.", example: "High" },
	{
		name: "link_url",
		description: "Where the item lives in the portal, from CUSTOMER_PORTAL_URL. Empty when that is unset.",
		example: "https://portal.example.com/alerts/4821"
	},
	{
		name: "portal_url",
		description: "The portal's address (CUSTOMER_PORTAL_URL). Empty when unset — guard it with {% if %}.",
		example: "https://portal.example.com"
	},
	{
		name: "items",
		description:
			"The notifications in this email — one, or the whole day in the summary. Each has title, body, " +
			"severity, url, created_at and event.",
		example: "{% for item in items %}…{% endfor %}"
	},
	{ name: "item_count", description: "How many notifications the email holds.", example: "3" },
	{
		name: "branding.…",
		description:
			"The customer's logo and brand colours, resolved the same way a PDF report's are. Keys: logo, title, " +
			"accent, accent_strong, accent_soft, accent_text.",
		example: "branding.accent_strong"
	}
]

const ASSIGNMENT_TRIGGERS: NotificationTrigger[] = ["alert_assigned", "case_assigned", "case_task_assigned"]

/** Variables worth showing for a given trigger, most relevant first. */
export function variablesForTrigger(trigger: NotificationTrigger | null): TemplateVariable[] {
	// Returned early and alone: this trigger shares the table and the renderer
	// with notifications but none of their variables, so appending the common
	// set would advertise `summary` and `link_url` as usable when they carry
	// alert-shaped placeholder text nobody wants in a credentials email.
	if (trigger === "temp_password_issued") return TEMP_PASSWORD_VARIABLES
	if (isPortalTrigger(trigger)) return PORTAL_VARIABLES

	// The report rides alert-shaped events: investigation_complete carries one,
	// and a manual send can attach one to any alert. Assignment triggers never
	// do, so listing it there would invite a template with a permanent hole.
	const specific = !trigger
		? [
				...ASSIGNMENT_VARIABLES,
				...ALERT_VARIABLES,
				...AI_REPORT_VARIABLES,
				...REVIEW_VARIABLES,
				...SLA_VARIABLES,
				...QUESTION_VARIABLES
			]
		: ASSIGNMENT_TRIGGERS.includes(trigger)
			? ASSIGNMENT_VARIABLES
			: SLA_TRIGGERS.includes(trigger)
				? SLA_VARIABLES
				: trigger === "customer_question"
					? QUESTION_VARIABLES
					: trigger === OPS_TRIGGER
						? OPS_VARIABLES
						: AUTOMATION_TRIGGERS.includes(trigger)
							? AUTOMATION_VARIABLES
							: CARD_TRIGGERS.includes(trigger)
								? CARD_VARIABLES
								: trigger === WAZUH_RULES_TRIGGER
									? WAZUH_RULES_VARIABLES
									: ATTACK_SURFACE_TRIGGERS.includes(trigger)
										? ATTACK_SURFACE_VARIABLES
										: trigger === "ai_report_reviewed"
											? [...REVIEW_VARIABLES, ...ALERT_VARIABLES, ...AI_REPORT_VARIABLES]
											: [...ALERT_VARIABLES, ...AI_REPORT_VARIABLES]

	// First mention wins: with no trigger picked, the assignment and SLA groups both
	// list `assignee` and `context.title`, and the reference must show each once.
	const seen = new Set<string>()
	return [...specific, ...COMMON_VARIABLES, ...LEGACY_ALIASES].filter(v => !seen.has(v.name) && !!seen.add(v.name))
}

// Small worked examples, so the first thing an operator sees isn't a blank box.
// Each one is valid against every trigger.
export const SNIPPETS: { label: string; source: string }[] = [
	{
		label: "Conditional",
		source: "{% if context.asset_name %}Asset: {{ context.asset_name }}{% endif %}"
	},
	{
		label: "Loop over IOCs",
		source: "{% for ioc in context.iocs %}• {{ ioc.value }} ({{ ioc.type }})\n{% endfor %}"
	},
	{
		label: "Fallback value",
		source: "{{ assignee or 'unassigned' }}"
	},
	{
		label: "Uppercase filter",
		source: "{{ severity | upper }}"
	},
	{
		label: "Link, when there is one",
		source: "{% if link_url %}Open in CoPilot: {{ link_url }}{% endif %}"
	},
	{
		label: "AI report, or the summary",
		source: "{% if context.ai_report %}{{ context.ai_report.html }}{% else %}{{ summary }}{% endif %}"
	}
]

// The password email's own snippets. Offering the alert ones here would put
// `context.iocs` in front of someone writing a credentials email — every one of
// them renders empty, and finding that out costs a real send.
export const TEMP_PASSWORD_SNIPPETS: { label: string; source: string }[] = [
	{
		label: "Greeting",
		source: "Hello {{ user_name }},"
	},
	{
		label: "The password",
		source: "Temporary password: {{ temp_password }}"
	},
	{
		label: "Sign-in link, when configured",
		source: "{% if login_url %}Sign in: {{ login_url }}{% endif %}"
	},
	{
		label: "Organization name, with fallback",
		source: "{{ customer_name or 'CoPilot' }}"
	},
	{
		label: "Brand colour",
		source: '<span style="color:{{ branding.accent_strong }}">…</span>'
	}
]

// The portal emails' own snippets (#1282).
export const PORTAL_SNIPPETS: { label: string; source: string }[] = [
	{
		label: "Greeting",
		source: "Hello {{ user_name }},"
	},
	{
		label: "Link to the item, when configured",
		source: '{% if link_url %}<a href="{{ link_url }}">Open it in the portal</a>{% endif %}'
	},
	{
		label: "Every notification",
		source: "{% for item in items %}• {{ item.title }}{% if item.url %} — {{ item.url }}{% endif %}\n{% endfor %}"
	},
	{
		label: "Organization name, with fallback",
		source: "{{ customer_name or 'your organization' }}"
	},
	{
		label: "Brand colour",
		source: '<span style="color:{{ branding.accent_strong }}">…</span>'
	}
]

/** Snippets worth offering for a given trigger. */
export function snippetsForTrigger(trigger: NotificationTrigger | null): { label: string; source: string }[] {
	if (trigger === "temp_password_issued") return TEMP_PASSWORD_SNIPPETS
	if (isPortalTrigger(trigger)) return PORTAL_SNIPPETS
	return SNIPPETS
}

/**
 * What the Subject field does for this trigger. The temporary-password and the portal's
 * emails only ever go out by email, so a word about Teams cards or other channels would mislead.
 */
export function subjectHintForTrigger(trigger: NotificationTrigger | null): string {
	if (trigger === "temp_password_issued")
		return "Used as the email's subject. Left empty, the email keeps its default subject."
	if (isPortalTrigger(trigger))
		return "Used as the email's subject. Left empty, the email takes the notification's own title."
	return "Used as the email subject and the Teams card title. Channels without a subject ignore it."
}
