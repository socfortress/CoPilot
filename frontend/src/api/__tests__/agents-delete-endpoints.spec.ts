/**
 * #1414: deleting an agent names one agent. An agent id is unique per Wazuh manager only, so the single
 * delete carries the agent's customer and host name with its id, and the bulk delete sends one entry
 * per agent, never bare ids.
 */
import { beforeEach, describe, expect, it, vi } from "vitest"

const del = vi.fn()
const post = vi.fn()

vi.mock("../http-client", () => ({
	HttpClient: { delete: (...a: unknown[]) => del(...a), post: (...a: unknown[]) => post(...a) }
}))

const { default: agents } = await import("../endpoints/agents")

describe("agent delete endpoints (#1414)", () => {
	beforeEach(() => {
		del.mockReset().mockResolvedValue({ data: {} })
		post.mockReset().mockResolvedValue({ data: {} })
	})

	it("one agent: its id in the path, its customer and host name in the query", () => {
		agents.deleteAgent({ agent_id: "001", customer_code: "GLOBEX", hostname: "db-01" })
		expect(del).toHaveBeenLastCalledWith("/agents/001/delete", {
			params: { customer_code: "GLOBEX", hostname: "db-01" }
		})
	})

	it("leaves out what it doesn't know", () => {
		agents.deleteAgent({ agent_id: "001", customer_code: null })
		expect(del).toHaveBeenLastCalledWith("/agents/001/delete", { params: {} })
	})

	it("bulk: one entry per agent, two customers' agents with one id included", () => {
		const list = [
			{ agent_id: "001", customer_code: "ACME", hostname: "web-01" },
			{ agent_id: "001", customer_code: "GLOBEX", hostname: "db-01" }
		]
		agents.bulkDeleteAgents(list)
		expect(post).toHaveBeenLastCalledWith("/agents/bulk/delete", { agents: list })
	})
})
