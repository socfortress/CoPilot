/**
 * Vulnerabilities and compliance across a customer's agents (#1289): `/customer_portal/exposure/*`.
 *
 * Read live from Wazuh for the agents of the caller's customers whose page is on. A source
 * Wazuh could not answer for is an `error` on the response; times are ISO 8601 UTC.
 */

import type { AgentCriticality, AgentCriticalityFilter } from "./agents"

export type ExposureSeverity = "Critical" | "High" | "Medium" | "Low"

/** The order of the CVEs: the highest CVSS, the highest EPSS score or the most agents first (#1424). */
export type CveSort = "cvss" | "epss" | "hosts"

export interface ExposureAvailability {
	customer_code: string | null
	enabled: boolean
}

export interface SeverityCount {
	severity: ExposureSeverity
	cves: number
	hosts: number
	findings: number
}

export interface ExposureTotals {
	cves: number
	hosts: number
	findings: number
}

export interface CveRow {
	cve_id: string
	severity: string | null
	cvss: number | null
	epss: string | null
	hosts: number
	packages: string[]
	first_detected: string | null
	published: string | null
}

export interface ExposureVulnerabilities {
	enabled: boolean
	customer_codes: string[]
	agents_in_scope: number
	/** Agents the criticality filter left out because nobody has set theirs. */
	agents_without_criticality: number
	severities: SeverityCount[]
	totals: ExposureTotals
	cves: CveRow[]
	/** The order asked for, or `cvss` when that was EPSS and CoPilot has no scores. */
	sorted_by: CveSort
	total_cves: number
	page: number
	page_size: number
	truncated: boolean
	error: string | null
}

export interface CveAgent {
	agent_id: string
	hostname: string
	customer_code: string
	/** `null`: not set. */
	criticality: AgentCriticality | null
	package: string | null
	version: string | null
	detected: string | null
}

export interface CveDetail {
	cve_id: string
	severity: string | null
	cvss: number | null
	epss: string | null
	description: string | null
	references: string[]
	published: string | null
	agents: CveAgent[]
	truncated: boolean
	error: string | null
}

export interface PolicyRow {
	policy_id: string
	name: string | null
	description: string | null
	agents: number
	average_score: number
	min_score: number
	passed: number
	failed: number
	invalid: number
	agents_below: number
}

export interface ExposureCompliance {
	enabled: boolean
	customer_codes: string[]
	agents_in_scope: number
	agents_assessed: number
	unavailable_agents: number
	average_score: number | null
	passed: number
	failed: number
	weak_score: number
	policies: PolicyRow[]
	read_at: string | null
	error: string | null
}

export interface PolicyAgent {
	agent_id: string
	hostname: string
	customer_code: string
	score: number
	passed: number
	failed: number
	invalid: number
	end_scan: string | null
}

export interface PolicyAgents {
	policy_id: string
	name: string | null
	agents: PolicyAgent[]
	error: string | null
}

export interface VulnerabilityQuery {
	severity?: ExposureSeverity | null
	search?: string | null
	/** Only on agents of these criticalities; empty for every agent. */
	criticality?: AgentCriticalityFilter[]
	sort?: CveSort
	page?: number
	pageSize?: number
}
