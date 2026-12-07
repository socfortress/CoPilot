/** How the Vulnerabilities page and the CSV reports show EPSS scores and asset criticality (#1424). */
import { describe, expect, it } from "vitest"
import {
	EPSS_MIN_OPTIONS,
	epssPercent,
	epssProblem,
	hostLevels,
	NO_SCORE,
	reportFilters,
	SORT_OPTIONS,
	toQuery
} from "../findings"

describe("epssPercent", () => {
	it.each([
		["1.000000000", "100.0%"],
		["0.999990000", "99.9%"], // rounded down: not the top
		["0.944750000", "94.4%"],
		["0.010000000", "1.0%"],
		["0.009990000", "0.99%"],
		["0.000430000", "0.04%"],
		["0.000010000", "<0.01%"],
		["0.000000000", "0.00%"]
	])("%s reads %s", (score, text) => {
		expect(epssPercent(score)).toBe(text)
	})

	it("no score isn't 0", () => {
		for (const none of [null, undefined, ""]) expect(epssPercent(none)).toBe(NO_SCORE)
	})
})

describe("epssProblem", () => {
	it("tells scores switched off from scores not downloaded yet, and is silent with scores", () => {
		expect(epssProblem({ epss_enabled: false, epss_date: null })).toContain("switched off")
		expect(epssProblem({ epss_enabled: true, epss_date: null })).toContain("no EPSS scores yet")
		expect(epssProblem({ epss_enabled: true, epss_date: "2026-12-06" })).toBeNull()
	})
})

describe("hostLevels", () => {
	it("lists the levels a CVE's agents have, most critical first and Not set last", () => {
		const levels = { not_set: 5, Low: 2, Critical: 1, High: 0, Medium: 0 }
		expect(hostLevels({ hosts_by_criticality: levels })).toEqual([
			{ criticality: "Critical", hosts: 1 },
			{ criticality: "Low", hosts: 2 },
			{ criticality: null, hosts: 5 }
		])
		expect(hostLevels({ hosts_by_criticality: null })).toEqual([])
	})
})

describe("the filters and orders", () => {
	it("sends only the filters in use", () => {
		expect(
			toQuery([
				{ type: "criticality", value: ["High", "not_set"] },
				{ type: "customer_codes", value: [] },
				{ type: "severity", value: null },
				{ type: "epss_min", value: 0.1 }
			])
		).toEqual({ criticality: ["High", "not_set"], epss_min: 0.1 })
	})

	it("offers the EPSS order first, and score thresholds as percentages", () => {
		expect(SORT_OPTIONS.map(option => option.value)).toEqual(["epss", "criticality", "cvss", "detected_at"])
		expect(EPSS_MIN_OPTIONS.map(option => option.label)).toEqual(["1%", "10%", "50%", "90%"])
	})

	it("names what a report was narrowed to, and nothing for one that wasn't", () => {
		expect(
			reportFilters({
				severity: "High",
				criticality: ["Critical", "not_set"],
				epss_min: 0.1,
				package_name: null,
				sort_by: "epss",
				include_epss: true
			})
		).toEqual([
			{ label: "Severity", value: "High" },
			{ label: "Asset criticality", value: "Critical, Not set" },
			{ label: "EPSS at least", value: "10%" }
		])
		// A report from before #1424.
		expect(reportFilters({ severity: null, cve_id: null, include_epss: false })).toEqual([])
	})
})
