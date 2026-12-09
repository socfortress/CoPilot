import type { TalonAutomationLevel, TalonAutomationMode } from "@/api/endpoints/talonAutomation"
import { formatBytes } from "@/utils/format"

/** What each level may run (talon-analyst D85). */
export const LEVEL_TEXT: Record<TalonAutomationLevel, { title: string; detail: string }> = {
	1: {
		title: "Read-only collections",
		detail: "Auto-run catalogue collections on the alert's own host: processes, network connections, services, scheduled tasks and startup items. They write nothing on the endpoint."
	},
	2: {
		title: "Wider collections",
		detail: "Catalogue artifacts an admin chooses for this customer, collected by name only: Talon never sets a filter or any other value. And single files, under path rules and a mode of their own."
	},
	3: {
		title: "Read-only commands",
		detail: "PowerShell or bash commands that CoPilot's copy of the command filter labels read-only, without file readers or environment dumps."
	},
	4: {
		title: "Free-form commands",
		detail: "Any command the filter accepts. A command with a risk label (delete or kill, registry or service, account change, persistence, shutdown, network fetch) never runs on auto."
	}
}

export const MODE_TEXT: Record<TalonAutomationMode, { label: string; detail: string }> = {
	off: { label: "Off", detail: "Nothing at this level runs or is recorded." },
	shadow: {
		label: "Shadow",
		detail: "Would-have-run: every check runs and the exact request is recorded, but nothing runs on the host."
	},
	// An investigation card (talon-analyst AP-5, D106). Talon makes cards only with its
	// `TALON_AUTOMATION_PROPOSE` on; while that is off, propose acts as shadow.
	propose: {
		label: "Propose",
		detail: "Each action becomes a card on the alert and on the AI Analyst page's Approvals tab, and nothing runs until a person approves it. While Talon's propose switch is off, it records what would have run, as shadow does."
	},
	auto: {
		label: "Auto",
		detail: "Runs on the alert's own host as the Talon service user, within the caps, with every check in CoPilot."
	}
}

/**
 * The line under a level's modes. At levels 2–4 people's decisions on propose's cards (or, while
 * Talon's propose switch is off, on what it records) are the agreement gate's evidence, and auto is
 * the admin's target under that gate (talon-analyst AP-2b, D104): it runs only once earned, or
 * turned on without evidence.
 */
export function modeDetail(level: TalonAutomationLevel, mode: TalonAutomationMode): string {
	if (mode === "propose" && level !== 1) {
		return `${MODE_TEXT.propose.detail} Either way, people's decisions on it count toward this level's agreement gate.`
	}
	if (mode === "auto" && level !== 1) {
		return "Auto is earned at this level: CoPilot runs it as propose until people's decisions on its actions agree with Talon often enough and an admin turns it on (or turns it on without evidence), and moves it back to propose by itself when the evidence stops holding."
	}
	return MODE_TEXT[mode].detail
}

/**
 * Readable labels for the caps CoPilot reports. The names, defaults and values always come from the
 * response (`cap_defaults`, `effective_caps`, `caps`); a name not listed here shows as itself.
 */
export const CAP_LABELS: Record<string, string> = {
	per_alert: "Level 1 collections per alert (per 2 hours)",
	per_host_hour: "Automated starts per host per hour",
	per_customer_hour: "Collections per customer per hour (levels 1–2)",
	level_2_artifacts_per_alert: "Level 2 artifacts per alert (per 2 hours)",
	files_per_alert: "Files per alert (per 2 hours)",
	files_per_customer_day: "Files per customer (any 24 hours)",
	file_bytes_per_customer_day: "File bytes per customer (any 24 hours)",
	commands_per_alert: "Commands per alert",
	free_form_per_alert: "Free-form commands per alert",
	commands_per_customer_day: "Commands per customer per day"
}

export function capLabel(name: string): string {
	return CAP_LABELS[name] ?? name
}

/** A cap in bytes as a size ("500MB"); null for the caps that count things. */
export function capSize(name: string, value: number): string | null {
	return name === "file_bytes_per_customer_day" ? formatBytes(value) : null
}

/**
 * Level 2's artifacts (talon-analyst AP-6a, SPEC D105), in words: fixed text, never Velociraptor's
 * descriptions. A name not listed shows as itself. What each is always sent with comes from CoPilot
 * (`level_2_catalogue`).
 */
export const LEVEL_2_ARTIFACT_TEXT: Record<string, { label: string; note?: string }> = {
	"Windows.System.DNSCache": { label: "DNS cache" },
	"Windows.Sys.Users": { label: "Local user accounts" },
	"Windows.Persistence.PermanentWMIEvents": { label: "WMI event persistence" },
	"Windows.Forensics.Prefetch": {
		label: "Prefetch: programs that ran",
		note: "A busy host's prefetch can be cut at CoPilot's 1 MB limit per collection."
	},
	"Windows.EventLogs.EvtxHunter": {
		label: "Event log hunt",
		note: "Runs unfiltered, since Talon names the artifact only: it scans every event log, within CoPilot's time, CPU and size limits."
	},
	"Windows.Network.NetstatEnriched": { label: "Network connections with process details" },
	"Linux.Sys.Users": { label: "Local user accounts (Linux)" },
	"Linux.Sys.LastUserLogin": { label: "Recent logins (Linux)" },
	"Linux.Ssh.AuthorizedKeys": { label: "SSH authorized keys" },
	"Linux.Syslog.SSHLogin": { label: "SSH logins from syslog" }
}

/** Shown while no level-2 artifact is approved for this CoPilot (one sentence: no inline markup to space). */
export const NONE_APPROVED_TEXT =
	"No level-2 artifacts are approved for this CoPilot yet. An admin approves them once, for every customer, with level_2_artifacts on the Talon collection setting (PUT /api/talon/v2/settings/collections)."

export function level2Label(name: string): string {
	return LEVEL_2_ARTIFACT_TEXT[name]?.label ?? name
}
