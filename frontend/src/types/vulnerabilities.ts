import type { AssetCriticality } from "./agents"

/** One finding: a CVE in a package on an agent. With `group_by: "cve"`, one CVE: its finding on the most critical host. */
export interface VulnerabilitySearchItem {
	cve_id: string
	severity: VulnerabilitySeverity
	title: string
	agent_id?: string | null
	agent_name: string
	customer_code?: string | null
	/** The agent's criticality; null when nobody has set it. */
	criticality?: AssetCriticality | null
	/** Only on a CVE's row: how many hosts it affects, and how many at each level. */
	hosts?: number | null
	hosts_by_criticality?: Partial<Record<AssetCriticality | "not_set", number>> | null
	references?: string | null
	detected_at: string
	published_at?: string | null
	base_score?: number | null
	package_name?: string | null
	package_version?: string | null
	package_architecture?: string | null
	epss_score?: string | null
	epss_percentile?: string | null
}

/** What a search and its summary both answer: findings, or CVEs with `group_by: "cve"`. */
export interface VulnerabilityCounts {
	total_count: number
	critical_count: number
	high_count: number
	medium_count: number
	low_count: number
	epss_enabled: boolean
	/** The day of the EPSS scores used (YYYY-MM-DD); null while CoPilot has none. */
	epss_date: string | null
	/** Agents the criticality filter left out because nobody has set theirs. */
	agents_without_criticality: number
}

export interface VulnerabilitySearchResponse extends VulnerabilityCounts {
	vulnerabilities: VulnerabilitySearchItem[]
	page: number
	page_size: number
	total_pages: number
	has_next: boolean
	has_previous: boolean
	filters_applied: Record<string, string | number | boolean | string[]>
}

/** A package by the highest EPSS score among its CVEs. */
export interface VulnerabilityTopPackage {
	package_name: string
	epss_score: string
	base_score: number | null
	findings: number
	agents: number
	critical_count: number
	high_count: number
}

/** The numbers over everything the filters match. */
export interface VulnerabilitySummaryResponse extends VulnerabilityCounts {
	cves: number
	agents: number
	packages: number
	customers: number
	top_packages: VulnerabilityTopPackage[]
}

export enum VulnerabilitySeverity {
	Critical = "Critical",
	High = "High",
	Medium = "Medium",
	Low = "Low"
}

/** Highest or newest first. Ties go by the ones in brackets. */
export type VulnerabilitySort =
	| "epss" // (criticality, CVSS)
	| "criticality" // (EPSS, CVSS)
	| "cvss" // (EPSS, criticality)
	| "detected_at"

/** The filters a search and its summary share. */
export interface VulnerabilityFilters {
	customer_codes?: string[]
	agent_name?: string
	severity?: VulnerabilitySeverity
	cve_id?: string
	package_name?: string
	/** Levels, and `not_set` for agents without one. */
	criticality?: string[]
	/** Agents with every one of these tags, added by a person or automatic: `key` or `key=value` (#1434). */
	tags?: string[]
	/** 0 to 1. */
	epss_min?: number
}

export interface VulnerabilitySearchQuery extends VulnerabilityFilters {
	sort_by?: VulnerabilitySort
	/** One row per CVE instead of one per finding. */
	group_by?: "cve"
	page?: number
	page_size?: number
	include_epss?: boolean
}

export interface VulnerabilityReport {
	id: number
	report_name: string
	customer_code: string
	file_name: string
	file_size: number
	generated_at: string
	generated_by: number
	total_vulnerabilities: number
	critical_count: number
	high_count: number
	medium_count: number
	low_count: number
	filters_applied: Record<string, string | number | boolean | string[] | null>
	status: "processing" | "completed" | "failed"
	error_message?: string | null
	download_url: string
}

export interface VulnerabilityReportGenerateRequest {
	customer_code?: string | null
	report_name?: string
	agent_name?: string | null
	severity?: VulnerabilitySeverity
	cve_id?: string | null
	package_name?: string | null
	criticality?: string[]
	tags?: string[]
	epss_min?: number | null
	sort_by?: VulnerabilitySort
	include_epss?: boolean
	/** A Tags column, last. The API leaves it out unless asked: tags are the SOC's. */
	include_tags?: boolean
}

export interface VulnerabilityReportGenerateResponse {
	report?: VulnerabilityReport
	error?: string
}

export interface VulnerabilityReportGenerateBackgroundResponse {
	report_id: number
	report_name: string
	customer_code: string
	status: VulnerabilityReport["status"]
	check_status_url: string
	download_url: string
}

export interface VulnerabilityReportListResponse {
	reports: VulnerabilityReport[]
	total_count: number
}

export interface VulnerabilityReportDeleteResponse {
	report_id: number
	report_name: string
	customer_code: string
}
