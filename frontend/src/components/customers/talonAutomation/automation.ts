import type { TalonAutomationLevel, TalonAutomationMode } from "@/api/endpoints/talonAutomation"

/** What each level may run (talon-analyst D85). */
export const LEVEL_TEXT: Record<TalonAutomationLevel, { title: string; detail: string }> = {
	1: {
		title: "Read-only collections",
		detail: "Auto-run catalogue collections on the alert's own host: processes, network connections, services, scheduled tasks and startup items. They write nothing on the endpoint."
	},
	2: {
		title: "Wider collections and files",
		detail: "Catalogue artifacts an admin chooses, and single files under path rules. Collected files stay in CoPilot; the AI Analyst sees only their metadata and hash, never the contents."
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

/** Modes CoPilot accepts but that do nothing yet: tagged "Not available yet". */
export const UNAVAILABLE_MODES: readonly TalonAutomationMode[] = ["propose"]

export const MODE_TEXT: Record<TalonAutomationMode, { label: string; detail: string }> = {
	off: { label: "Off", detail: "Nothing at this level runs or is recorded." },
	shadow: {
		label: "Shadow",
		detail: "Would-have-run: every check runs and the exact request is recorded, but nothing runs on the host."
	},
	propose: {
		label: "Propose",
		detail: "Propose isn't built yet (AP-5): nothing runs or is recorded."
	},
	auto: {
		label: "Auto",
		detail: "Runs on the alert's own host as the Talon service user, within the caps, with every check in CoPilot."
	}
}

/**
 * The line under a level's modes. Auto at levels 2–4 is the admin's target under the agreement gate
 * (talon-analyst AP-2b, D104): it runs only once earned, or turned on without evidence.
 */
export function modeDetail(level: TalonAutomationLevel, mode: TalonAutomationMode): string {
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
	level_2_artifacts_per_alert: "Level 2 artifacts per alert",
	files_per_alert: "Files per alert",
	files_per_customer_day: "Files per customer per day",
	file_bytes_per_customer_day: "File bytes per customer per day",
	commands_per_alert: "Commands per alert",
	free_form_per_alert: "Free-form commands per alert",
	commands_per_customer_day: "Commands per customer per day"
}

export function capLabel(name: string): string {
	return CAP_LABELS[name] ?? name
}
