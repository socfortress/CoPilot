import { beforeEach, describe, expect, it, vi } from "vitest"
import exposure from "../exposure"

const get = vi.hoisted(() => vi.fn())
vi.mock("../../httpClient", () => ({ HttpClient: { get } }))

describe("exposure endpoints: order and criticality (#1424)", () => {
	beforeEach(() => {
		get.mockReset()
	})

	it("sends the order and the criticality, its values repeated, with no customer picked too", () => {
		exposure.getVulnerabilities({
			search: " curl ",
			criticality: ["not_set", "High"],
			sort: "epss",
			page: 2,
			pageSize: 25
		})
		const [url, config] = get.mock.calls[0]!
		expect(url).toBe("/customer_portal/exposure/vulnerabilities")
		expect(config.params).toEqual({
			search: "curl",
			criticality: ["not_set", "High"],
			sort_by: "epss",
			page: 2,
			page_size: 25
		})
		expect(config.paramsSerializer).toEqual({ indexes: null })
	})

	it("narrows a CVE's agents and the CSV the same way", () => {
		exposure.getCve("CVE-2026-1", ["Critical"], ["A", "B"])
		exposure.exportVulnerabilities({ severity: "High", criticality: ["Critical"] })
		const [[url, cve], [, exported]] = get.mock.calls
		expect(url).toBe("/customer_portal/exposure/vulnerabilities/cve/CVE-2026-1")
		expect(cve.params).toEqual({ criticality: ["Critical"], customer_codes: ["A", "B"] })
		expect(exported.params).toEqual({ severity: "High", criticality: ["Critical"] })
		expect([cve.paramsSerializer, exported.paramsSerializer]).toEqual([{ indexes: null }, { indexes: null }])
	})

	it("leaves the criticality out when none is picked", () => {
		exposure.getVulnerabilities({ criticality: [] })
		exposure.getCve("CVE-2026-1")
		for (const [, config] of get.mock.calls) expect(config.params).toEqual({})
	})
})
