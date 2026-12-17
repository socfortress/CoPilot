// An alert's priority (#1412): P1 (act first) to P5, from its severity and the highest criticality of the
// agents its assets are. The backend works it out (`alert_priority.decide`); these only show it.
import type { AlertPriority, AlertPriorityChange } from "@/types/incidentManagement/alerts"

export const PRIORITIES: AlertPriority[] = ["P1", "P2", "P3", "P4", "P5"]

/** The severity tones (`SEVERITY_TONE`) in the same order: P1 and P2 the error colour, as Critical and High. */
export const PRIORITY_TONE: Record<AlertPriority, string> = {
	P1: "var(--error-color)",
	P2: "var(--error-color)",
	P3: "var(--warning-color)",
	P4: "var(--success-color)",
	P5: "var(--info-color)"
}

export const PRIORITY_HELP =
	"From the severity and the criticality of the agents the alert's assets are: a Critical asset raises it one step; it is lowered one step only when every asset is Low."

export function isPriority(value: unknown): value is AlertPriority {
	return PRIORITIES.includes(value as AlertPriority)
}

/** The priority the severity alone gives, before an asset's criticality moved it its one step. */
export function basePriority(priority: AlertPriority, change: AlertPriorityChange | null | undefined): AlertPriority {
	const index = PRIORITIES.indexOf(priority)
	const step = change === "raised" ? 1 : change === "lowered" ? -1 : 0
	return PRIORITIES[Math.min(Math.max(index + step, 0), PRIORITIES.length - 1)]
}

/** What moved it, in words: the arrow beside the priority is never the only sign. */
export function priorityChangeLabel(change: AlertPriorityChange | null | undefined): string | null {
	if (change === "raised") return "Raised one step by an asset's criticality"
	if (change === "lowered") return "Lowered one step by its assets' criticality"
	return null
}
