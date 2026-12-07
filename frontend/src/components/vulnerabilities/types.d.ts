import type { VulnerabilityFilters } from "@/types/vulnerabilities"

export type VulnerabilitiesFilterTypes = keyof VulnerabilityFilters

export interface VulnerabilitiesListFilter {
	type: VulnerabilitiesFilterTypes
	/** ``customer_codes`` and ``criticality`` hold a list, ``epss_min`` a number; the others are text. */
	value: string | number | string[] | null
}
