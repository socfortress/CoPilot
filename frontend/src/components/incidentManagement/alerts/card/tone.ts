import type { BadgeColor } from "@/components/common/Badge.vue"
import type { AlertVerdict } from "@/types/incidentManagement/alerts"
import { statusColor } from "@/components/incidentManagement/common/status"

const BADGE_TONE: Record<BadgeColor, string> = {
	danger: "var(--error-color)",
	warning: "var(--warning-color)",
	success: "var(--success-color)",
	primary: "var(--primary-color)"
}

/** The dot colour of a workflow status: the badges' own colours, as CSS. Unknown values stay neutral. */
export function statusTone(status: string | null | undefined): string {
	const color = statusColor(status)
	return color ? BADGE_TONE[color] : "var(--fg-tertiary-color)"
}

/** A verdict's dot, as its badge used to colour it; untriaged has none. */
export function verdictTone(verdict: AlertVerdict | null): string | null {
	if (verdict === "TRUE_POSITIVE") return BADGE_TONE.danger
	if (verdict === "FALSE_POSITIVE") return BADGE_TONE.warning
	return null
}
