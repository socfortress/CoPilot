/**
 * #1414: the bulk delete sends each selected agent by its id, customer and host name, so two
 * customers' agents with one Wazuh id are two agents, and the results say which agent each line is.
 */
import type { Agent } from "@/types/agents"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import BulkDeleteModal from "../BulkDeleteModal.vue"

const bulkDeleteAgents = vi.hoisted(() => vi.fn())
const bulkDeleteAgentsByFilter = vi.hoisted(() => vi.fn())
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }))

vi.mock("@/api", () => ({ default: { agents: { bulkDeleteAgents, bulkDeleteAgentsByFilter } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

// The three modals render in place, whatever `show` says: the test drives the confirm button directly.
const ModalStub = { template: '<div><slot /><slot name="footer" /><slot name="action" /></div>' }

function agent(agentId: string, customerCode: string, hostname: string) {
	return { agent_id: agentId, customer_code: customerCode, hostname } as Agent
}

const SELECTED = [agent("001", "ACME", "web-01"), agent("001", "GLOBEX", "db-01")]

function render(selectedAgents: Agent[] = SELECTED) {
	return mount(BulkDeleteModal, {
		props: { show: true, selectedAgents, customers: ["ACME", "GLOBEX"] },
		global: { stubs: { NModal: ModalStub, Modal: ModalStub } }
	})
}

const button = (w: ReturnType<typeof render>, text: string) => w.findAll("button").find(b => b.text() === text)

let warn: ReturnType<typeof vi.spyOn>

beforeEach(() => {
	bulkDeleteAgents.mockReset()
	bulkDeleteAgentsByFilter.mockReset()
	for (const fn of Object.values(message)) fn.mockReset()
	warn = vi.spyOn(console, "warn").mockImplementation(() => {})
})

afterEach(() => warn.mockRestore())

describe("bulkDeleteModal (#1414)", () => {
	it("keys two customers' agents with one id apart", async () => {
		const laptop = agent("002", "ACME", "laptop-7")
		const w = render([laptop, ...SELECTED])
		// Vue compares keys when it reorders a list it already rendered.
		await w.setProps({ selectedAgents: [...SELECTED, laptop] })
		expect(w.text()).toContain("web-01 (001)")
		expect(w.text()).toContain("db-01 (001)")
		expect(warn.mock.calls.flat().join(" ")).not.toContain("Duplicate keys")
	})

	it("sends each agent by its id, customer and host name, and says which agent each result is", async () => {
		bulkDeleteAgents.mockResolvedValue({
			data: {
				success: false,
				message: "Deleted 1 of 2 agents",
				total_requested: 2,
				successful_deletions: 1,
				failed_deletions: 1,
				results: [
					{ agent_id: "001", customer_code: "ACME", hostname: "web-01", success: true, message: "Agent deleted successfully" },
					{
						agent_id: "001",
						customer_code: "GLOBEX",
						hostname: "db-01",
						success: false,
						message: "Failed to delete agent: Could not delete the agent from CoPilot"
					}
				]
			}
		})
		const w = render()
		await button(w, "Confirm Delete")?.trigger("click")
		await flushPromises()

		expect(bulkDeleteAgents).toHaveBeenCalledWith([
			{ agent_id: "001", customer_code: "ACME", hostname: "web-01" },
			{ agent_id: "001", customer_code: "GLOBEX", hostname: "db-01" }
		])
		expect(message.warning).toHaveBeenCalledWith("Deleted 1 of 2 agents")
		const results = w.text().slice(w.text().indexOf("Deletion Details"))
		expect(results).toContain("web-01")
		expect(results).toContain("ACME")
		expect(results).toContain("db-01")
		expect(results).toContain("GLOBEX")
		expect(results).toContain("Could not delete the agent from CoPilot")
	})
})
