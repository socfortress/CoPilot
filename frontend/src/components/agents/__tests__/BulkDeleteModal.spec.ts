/**
 * #1414: the bulk delete sends each selected agent by its id, customer and host name, so two
 * customers' agents with one Wazuh id are two agents, and the results say which agent each line is.
 *
 * #1430: "Select all" makes a mass deletion easy, so a selection is deleted only once its count is
 * typed, and in small parts that can be stopped.
 */
import type { Agent, AgentRef } from "@/types/agents"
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
// A virtual list draws nothing in jsdom: no heights.
const ListStub = { props: ["items"], template: '<div><slot v-for="item in items" :item="item" /></div>' }

function agent(agentId: string, customerCode: string, hostname: string) {
	return { agent_id: agentId, customer_code: customerCode, hostname } as Agent
}

const SELECTED = [agent("001", "ACME", "web-01"), agent("001", "GLOBEX", "db-01")]

function render(selectedAgents: Agent[] = SELECTED) {
	return mount(BulkDeleteModal, {
		props: { show: true, selectedAgents, customers: ["ACME", "GLOBEX"] },
		global: { stubs: { NModal: ModalStub, Modal: ModalStub, NVirtualList: ListStub, VirtualList: ListStub } }
	})
}

const button = (w: ReturnType<typeof render>, text: string) => w.findAll("button").find(b => b.text() === text)

/** Opens the confirmation, types `count` and confirms. */
async function confirm(w: ReturnType<typeof render>, count: string) {
	await button(w, "Delete Agents")?.trigger("click")
	await w.find("#bulk-delete-typed").setValue(count)
	await button(w, "Confirm Delete")?.trigger("click")
	await flushPromises()
}

/** What CoPilot answers when it deletes every agent it is sent. */
function allDeleted(agents: AgentRef[]) {
	return {
		data: {
			success: true,
			message: "",
			results: agents.map(sent => ({ ...sent, success: true, message: "Deleted" }))
		}
	}
}

const many = (count: number) => Array.from({ length: count }, (_, i) => agent(String(i), "ACME", `ws-${i}`))
const sentCounts = () => bulkDeleteAgents.mock.calls.map(([agents]) => agents.length)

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
				message: "",
				results: [
					{
						agent_id: "001",
						customer_code: "ACME",
						hostname: "web-01",
						success: true,
						message: "Agent deleted successfully"
					},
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
		await confirm(w, "2")

		expect(bulkDeleteAgents).toHaveBeenCalledWith([
			{ agent_id: "001", customer_code: "ACME", hostname: "web-01" },
			{ agent_id: "001", customer_code: "GLOBEX", hostname: "db-01" }
		])
		expect(message.warning).toHaveBeenCalledWith("1 of 2 agents deleted")
		expect(w.emitted("deleted")).toHaveLength(1)
		const results = w.text().slice(w.text().indexOf("Deletion Details"))
		expect(results).toContain("web-01")
		expect(results).toContain("ACME")
		expect(results).toContain("db-01")
		expect(results).toContain("GLOBEX")
		expect(results).toContain("Could not delete the agent from CoPilot")
	})
})

describe("deleting a selection (#1430)", () => {
	it("waits for the number of agents to be typed", async () => {
		const w = render()
		await confirm(w, "")
		await confirm(w, "3")
		await w.find("#bulk-delete-typed").trigger("keyup.enter")
		expect(button(w, "Confirm Delete")?.attributes("disabled")).toBeDefined()
		expect(bulkDeleteAgents).not.toHaveBeenCalled()
	})

	it("deletes by filter without one", async () => {
		bulkDeleteAgentsByFilter.mockResolvedValue({
			data: {
				success: true,
				message: "Done",
				total_requested: 0,
				successful_deletions: 0,
				failed_deletions: 0,
				results: []
			}
		})
		const w = render([])
		expect(w.find("#bulk-delete-typed").exists()).toBe(false)
		await button(w, "Confirm Delete")?.trigger("click")
		await flushPromises()
		expect(bulkDeleteAgentsByFilter).toHaveBeenCalledOnce()
		expect(message.success).toHaveBeenCalledWith("Done")
	})

	it("sends small parts, one after the other", async () => {
		bulkDeleteAgents.mockImplementation(async agents => allDeleted(agents))
		const w = render(many(25))
		await confirm(w, "25")
		expect(sentCounts()).toEqual([10, 10, 5])
		expect(message.success).toHaveBeenCalledWith("25 of 25 agents deleted")
		expect(w.emitted("deleted")).toHaveLength(1)
	})

	it("stops before the next part when asked to", async () => {
		const answers: (() => void)[] = []
		bulkDeleteAgents.mockImplementation(
			agents => new Promise(resolve => answers.push(() => resolve(allDeleted(agents))))
		)
		const w = render(many(25))
		await confirm(w, "25")
		answers[0]?.()
		await flushPromises()
		expect(w.find("[data-testid='bulk-delete-progress']").text()).toBe("10 of 25 agents done")
		await w.find("[data-testid='bulk-delete-stop']").trigger("click")
		answers[1]?.()
		await flushPromises()
		expect(sentCounts()).toEqual([10, 10])
		expect(message.warning).toHaveBeenCalledWith("20 of 25 agents deleted")
	})

	it("ends at a part that fails, and says what was deleted before it", async () => {
		bulkDeleteAgents
			.mockImplementationOnce(async agents => allDeleted(agents))
			.mockRejectedValueOnce({ message: "Request failed with status code 504" })
		const w = render(many(25))
		await confirm(w, "25")
		expect(sentCounts()).toEqual([10, 10])
		expect(message.warning).toHaveBeenCalledWith(
			"10 of 25 agents deleted, then a request failed: Request failed with status code 504."
		)
		expect(w.emitted("deleted")).toHaveLength(1)
	})
})
