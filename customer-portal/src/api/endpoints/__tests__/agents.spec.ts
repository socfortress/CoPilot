import { beforeEach, describe, expect, it, vi } from "vitest"
import agents from "../agents"

const get = vi.hoisted(() => vi.fn())
const put = vi.hoisted(() => vi.fn())
vi.mock("../../httpClient", () => ({ HttpClient: { get, put } }))

describe("agents endpoints (server-side list, #1185)", () => {
	beforeEach(() => {
		get.mockReset()
	})

	it("sends page, size and only the filters that are set", () => {
		agents.getAgentsPage({ page: 2, pageSize: 50, search: "web", status: null, os: "", critical: false })
		const [url, config] = get.mock.calls[0]!
		expect(url).toBe("/customer_portal/agents")
		expect(config.params).toEqual({
			page: 2,
			page_size: 50,
			search: "web",
			status: undefined,
			os: undefined,
			critical: undefined
		})
	})

	it("scopes to the selected customers with repeated query params", () => {
		agents.getAgentsPage({ page: 1, pageSize: 25, critical: true, customerCodes: ["A", "B"] })
		const [, config] = get.mock.calls[0]!
		expect(config.params).toMatchObject({ critical: true, customer_codes: ["A", "B"] })
		expect(config.paramsSerializer).toEqual({ indexes: null })
	})

	it("exports the same filters as a blob, without paging", () => {
		agents.exportAgents({ search: "web", status: "active" })
		const [url, config] = get.mock.calls[0]!
		expect(url).toBe("/customer_portal/agents/export")
		expect(config.responseType).toBe("blob")
		expect(config.params).toMatchObject({ search: "web", status: "active", page: undefined, page_size: undefined })
	})

	it("filters by criticality with repeated params, Not set as not_set, on the page and the export (#1410)", () => {
		agents.getAgentsPage({ page: 1, pageSize: 25, criticality: ["not_set", "High"] })
		agents.exportAgents({ criticality: ["Critical"] })
		const [[, page], [, exported]] = get.mock.calls
		expect(page.params.criticality).toEqual(["not_set", "High"])
		expect(page.paramsSerializer).toEqual({ indexes: null })
		expect(exported.params.criticality).toEqual(["Critical"])
		expect(exported.paramsSerializer).toEqual({ indexes: null })
	})

	it("leaves the criticality out when none is picked", () => {
		agents.getAgentsPage({ page: 1, pageSize: 25, criticality: [] })
		expect(get.mock.calls[0]![1].params.criticality).toBeUndefined()
	})
})

/** An agent's asset context (#1410): its criticality is set with one PUT, the rest is read-only here. */
describe("agents endpoints: asset context", () => {
	beforeEach(() => {
		get.mockReset()
		put.mockReset()
	})

	it("sets a level, or null for Not set, with the key always in the body and the agent's customer named", () => {
		agents.setAgentCriticality("001", "High", "ACME")
		agents.setAgentCriticality("a/b", null)
		expect(put.mock.calls).toEqual([
			["/agents/001/criticality", { criticality: "High" }, { params: { customer_code: "ACME" } }],
			["/agents/a%2Fb/criticality", { criticality: null }, undefined]
		])
	})

	it("reads the context from the portal's own route, cancellable", () => {
		const signal = new AbortController().signal
		agents.getAssetContext("web 01/x", signal)
		expect(get.mock.calls[0]).toEqual(["/customer_portal/agents/web%2001%2Fx/asset-context", { signal }])
	})
})

/** An agent's tabs (#1256): ids and host names travel encoded; exports are blobs kept across navigation. */
describe("agents endpoints: an agent's findings", () => {
	beforeEach(() => {
		get.mockReset()
	})

	it("asks for every severity at once: the page filters", () => {
		const signal = new AbortController().signal
		agents.getVulnerabilities("001", signal)
		expect(get.mock.calls[0]).toEqual(["/agents/001/vulnerabilities/All", { signal }])
	})

	it("encodes the agent id, the policy id and the host name", () => {
		agents.getScaChecks("a/b", "cis ubuntu")
		agents.getCases("web 01/x")
		expect(get.mock.calls[0]![0]).toBe("/agents/a%2Fb/sca/cis%20ubuntu")
		expect(get.mock.calls[1]![0]).toBe("/agents/web%2001%2Fx/cases")
	})

	it("downloads both exports as blobs that outlive a navigation", () => {
		agents.exportVulnerabilities("001", "Critical")
		agents.exportScaChecks("001", "cis_ubuntu22-04")
		expect(get.mock.calls.map(([url, config]) => [url, config.responseType, config.keepOnNavigation])).toEqual([
			["/agents/001/csv/vulnerabilities/Critical", "blob", true],
			["/agents/001/csv/sca/cis_ubuntu22-04", "blob", true]
		])
	})
})
