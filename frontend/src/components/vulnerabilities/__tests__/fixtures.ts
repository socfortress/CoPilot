import type { VulnerabilitySearchItem, VulnerabilitySearchResponse } from "@/types/vulnerabilities"

/** A finding on ACME's DC01. */
export const FINDING = {
	cve_id: "CVE-2026-1",
	severity: "High",
	title: "curl",
	agent_id: "001",
	agent_name: "DC01",
	customer_code: "ACME",
	criticality: "Critical",
	references: "https://nvd.nist.gov/vuln/detail/CVE-2026-1",
	detected_at: "2026-12-01T08:00:00Z",
	published_at: "2026-11-01T08:00:00Z",
	base_score: 7.5,
	package_name: "curl",
	package_version: "8.0",
	package_architecture: "x86_64",
	epss_score: "0.944750000",
	epss_percentile: "0.998000000"
} as VulnerabilitySearchItem

/** The same CVE's row in the list by CVE: three agents, two of them not assessed. */
export const CVE: VulnerabilitySearchItem = {
	...FINDING,
	hosts: 3,
	hosts_by_criticality: { Critical: 1, High: 0, Medium: 0, Low: 0, not_set: 2 }
}

export function answer(vulnerabilities: VulnerabilitySearchItem[], more: Partial<VulnerabilitySearchResponse> = {}) {
	return {
		data: {
			success: true,
			message: "",
			vulnerabilities,
			total_count: 60,
			epss_enabled: true,
			epss_date: "2026-12-06",
			agents_without_criticality: 0,
			...more
		}
	}
}
