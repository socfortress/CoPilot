/**
 * A request about one agent names it fully. An agent id is unique per Wazuh manager only (#1414) and two
 * customers can both have a DC01: the customer and host name go with the id, and the agent with the host name.
 */
import type { AgentRef } from "@/types/agents"
import { beforeEach, describe, expect, it, vi } from "vitest"

const get = vi.fn()
const post = vi.fn()
const put = vi.fn()

vi.mock("../http-client", () => ({
	HttpClient: {
		get: (...a: unknown[]) => get(...a),
		post: (...a: unknown[]) => post(...a),
		put: (...a: unknown[]) => put(...a)
	}
}))

const { default: agents } = await import("../endpoints/agents")
const { default: artifacts } = await import("../endpoints/artifacts")

const DC01: AgentRef = { agent_id: "001", customer_code: "ACME", hostname: "DC01" }

beforeEach(() => {
	get.mockReset().mockResolvedValue({ data: {} })
	post.mockReset().mockResolvedValue({ data: {} })
	put.mockReset().mockResolvedValue({ data: {} })
})

describe("by agent id: the customer and host name go along", () => {
	it("lists an agent's stored files", () => {
		agents.listAgentArtifacts({ agent: DC01, flowId: "F.1" })
		expect(get).toHaveBeenLastCalledWith("/agent_data_store/agent/001/artifacts", {
			params: { customer_code: "ACME", hostname: "DC01", flow_id: "F.1" }
		})
	})

	it("collects a file", () => {
		const file = { file: "Users\\x.txt", root_disk: "C:" }
		artifacts.collectFileFromAgent(DC01, file)
		expect(post).toHaveBeenLastCalledWith("/artifacts/collect/file/agent/001", file, {
			params: { customer_code: "ACME", hostname: "DC01" }
		})
	})
})

describe("an agent's Velociraptor ID: the customer and host name go along", () => {
	it("sets it", () => {
		agents.updateAgent(DC01, { velociraptor_id: "C.1234567890abcdef" })
		expect(put).toHaveBeenLastCalledWith(
			"/agents/001/update",
			{},
			{ params: { velociraptor_id: "C.1234567890abcdef", customer_code: "ACME", hostname: "DC01" } }
		)
	})

	it("unpins it", () => {
		agents.unpinAgentVelociraptorId(DC01)
		expect(put).toHaveBeenLastCalledWith(
			"/agents/001/velociraptor/unpin",
			{},
			{ params: { customer_code: "ACME", hostname: "DC01" } }
		)
	})
})

describe("by host name: the agent goes along when it is known", () => {
	const payload = { hostname: "DC01", artifact_name: "Windows.System.Pslist" }

	it("lists the host's artifacts", () => {
		artifacts.getAll({ hostname: "DC01", agent: DC01 })
		expect(get.mock.lastCall?.[0]).toBe("/artifacts/hostname/DC01")
		expect(get.mock.lastCall?.[1].params).toEqual({ agent_id: "001", customer_code: "ACME" })

		artifacts.getAll({ agent: DC01 })
		expect(get.mock.lastCall?.[0]).toBe("/artifacts")
		expect(get.mock.lastCall?.[1].params).toBeUndefined()
	})

	it("collects an artifact", () => {
		artifacts.collect(payload, DC01)
		expect(post).toHaveBeenLastCalledWith("/artifacts/collect", payload, {
			params: { agent_id: "001", customer_code: "ACME" }
		})

		artifacts.collect(payload)
		expect(post).toHaveBeenLastCalledWith("/artifacts/collect", payload, { params: undefined })
	})
})
