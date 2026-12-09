/**
 * Vulnerabilities by EPSS and asset criticality (#1424), and by tag (#1434): how the Vulnerabilities page
 * and the CSV reports name, order and show them. Pure.
 */
import type { VulnerabilitiesListFilter } from "./types.d"
import type { AssetCriticality } from "@/types/agents"
import type {
	VulnerabilityCounts,
	VulnerabilityFilters,
	VulnerabilityReport,
	VulnerabilitySearchItem,
	VulnerabilitySort
} from "@/types/vulnerabilities"
import { CRITICALITY_OPTIONS, NOT_SET, NOT_SET_LABEL } from "@/components/agents/assetContext/criticality"
import { VulnerabilitySeverity } from "@/types/vulnerabilities"

/** What a CVE without a score shows: EPSS doesn't know it, which isn't 0. */
export const NO_SCORE = "—"

export const FILTER_LABELS: Record<keyof VulnerabilityFilters, string> = {
	customer_codes: "Customer",
	severity: "Severity",
	criticality: "Asset criticality",
	tags: "Tags",
	epss_min: "EPSS at least",
	cve_id: "CVE",
	agent_name: "Agent",
	package_name: "Package"
}

export const SORT_OPTIONS: { label: string; value: VulnerabilitySort }[] = [
	{ label: "EPSS score", value: "epss" },
	{ label: "Asset criticality", value: "criticality" },
	{ label: "CVSS score", value: "cvss" },
	{ label: "Newest", value: "detected_at" }
]

export const EPSS_MIN_OPTIONS = [0.01, 0.1, 0.5, 0.9].map(value => ({ label: percent(value), value }))

function percent(value: number): string {
	return `${Number((value * 100).toFixed(3))}%`
}

/** The filters as the API takes them, without the empty ones. */
export function toQuery(filters: VulnerabilitiesListFilter[]): VulnerabilityFilters {
	const inUse = filters.filter(({ value }) => (Array.isArray(value) ? value.length : value))
	return Object.fromEntries(inUse.map(({ type, value }) => [type, value])) as VulnerabilityFilters
}

/**
 * An EPSS score or percentile (0 to 1, as the API's text) as a percentage: two decimals under 1%, one from
 * there. Rounded down, so the 99.97th percentile doesn't read 100%.
 */
export function epssPercent(value: string | null | undefined): string {
	const score = Number.parseFloat(value ?? "")
	if (Number.isNaN(score)) return NO_SCORE
	const thousandths = Math.round(score * 100_000) // of a percent, whole: FIRST gives five decimals
	if (thousandths > 0 && thousandths < 10) return "<0.01%"
	return thousandths < 1000
		? `${(Math.floor(thousandths / 10) / 100).toFixed(2)}%`
		: `${(Math.floor(thousandths / 100) / 10).toFixed(1)}%`
}

/** Why nothing has an EPSS score; null when CoPilot has the scores. */
export function epssProblem(answer: Pick<VulnerabilityCounts, "epss_enabled" | "epss_date">): string | null {
	if (answer.epss_date) return null
	const why = answer.epss_enabled
		? "CoPilot has no EPSS scores yet (it tries api.first.org every hour)."
		: "EPSS scores are switched off on this CoPilot (EPSS_ENABLED)."
	return `${why} Without them, the EPSS order goes by asset criticality, then CVSS.`
}

/** A CVE's agents at each level that has any, most critical first. Null is Not set. */
export function hostLevels(
	vulnerability: Pick<VulnerabilitySearchItem, "hosts_by_criticality">
): { criticality: AssetCriticality | null; hosts: number }[] {
	return CRITICALITY_OPTIONS.map(({ value }) => ({
		criticality: value,
		hosts: vulnerability.hosts_by_criticality?.[value ?? NOT_SET] ?? 0
	})).filter(level => level.hosts)
}

/** What a report was narrowed to, as its card shows it. */
export function reportFilters(applied: VulnerabilityReport["filters_applied"]): { label: string; value: string }[] {
	return Object.entries(FILTER_LABELS)
		.map(([name, label]) => ({ name, label, value: applied[name] }))
		.filter(({ value }) => (Array.isArray(value) ? value.length : value))
		.map(({ name, label, value }) => ({ label, value: filterText(name, value) }))
}

function filterText(name: string, value: unknown): string {
	if (name === "epss_min") return percent(Number(value))
	const texts = (Array.isArray(value) ? value : [value]).map(String)
	return texts.map(text => (name === "criticality" && text === NOT_SET ? NOT_SET_LABEL : text)).join(", ")
}

/** A card's outline in its severity's colour. */
export function severityRing(severity: string): string {
	const rings: Record<string, string> = {
		[VulnerabilitySeverity.Critical]: "ring-1 ring-error/50 hover:ring-error",
		[VulnerabilitySeverity.High]: "ring-1 ring-warning/50 hover:ring-warning",
		[VulnerabilitySeverity.Medium]: "ring-1 ring-white/50 hover:ring-white",
		[VulnerabilitySeverity.Low]: "ring-1 ring-success/50 hover:ring-success"
	}
	return rings[severity] || ""
}
