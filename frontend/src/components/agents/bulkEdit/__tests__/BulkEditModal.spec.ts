/**
 * The dialog that edits many agents at once (#1430): nothing is written before the review, what is written
 * is what the review on screen answered, and a 409 brings a new review.
 */
import type { Agent, BulkEditReview } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { NAutoComplete, NSelect, NSwitch } from "naive-ui"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import SelectedAgents from "../../SelectedAgents.vue"
import BulkEditModal from "../BulkEditModal.vue"

const api = vi.hoisted(() => ({
	previewBulkEdit: vi.fn(),
	bulkEdit: vi.fn(),
	getAssetContextOptions: vi.fn(),
	getAssetContextSummaries: vi.fn()
}))
const message = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock("@/api", () => ({ default: { agents: api } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

const ModalStub = { template: '<div><slot name="header" /><slot /><slot name="footer" /></div>' }
// A virtual list draws nothing in jsdom: no heights.
const ListStub = { props: ["items"], template: '<div><slot v-for="item in items" :item="item" /></div>' }

function agent(agentId: string, customerCode: string, hostname: string) {
	return { agent_id: agentId, customer_code: customerCode, hostname, os: "Windows 11", criticality: null } as Agent
}

const DC01 = agent("001", "acme", "dc01")
const WS02 = agent("002", "acme", "ws02")
const OTHER = agent("001", "globex", "db01")
const ref = ({ agent_id, customer_code, hostname }: Agent) => ({ agent_id, customer_code, hostname })

function review(changes: Partial<BulkEditReview> = {}) {
	return {
		data: {
			success: true,
			message: "",
			review: {
				agents: 2,
				changing: 2,
				customers: [{ customer_code: "acme", agents: 2 }],
				fields: [],
				items: [],
				lowered: [],
				lowered_total: 0,
				rules: [],
				left_out: [],
				review: "token-1",
				...changes
			}
		}
	}
}

async function open(agents: Agent[] = [DC01, WS02]) {
	const w = mount(BulkEditModal, {
		props: { agents, show: false },
		global: { stubs: { NModal: ModalStub, Modal: ModalStub, NVirtualList: ListStub, VirtualList: ListStub } }
	})
	await w.setProps({ show: true })
	await flushPromises()
	return w
}

type Wrapper = Awaited<ReturnType<typeof open>>

const byId = (w: Wrapper, id: string) => w.find(`[data-testid="bulk-edit-${id}"]`)

async function choose(w: Wrapper, id: string, value: unknown) {
	const field = [...w.findAllComponents(NSelect), ...w.findAllComponents(NAutoComplete)].find(
		component => component.attributes("data-testid") === `bulk-edit-${id}`
	)
	field?.vm.$emit("update:value", value)
	await flushPromises()
}

async function click(w: Wrapper, id: string) {
	await byId(w, id).trigger("click")
	await flushPromises()
}

const FIELD = {
	field: "criticality" as const,
	value: "Low",
	filled: 1,
	replaced: 0,
	unchanged: 1,
	kept: 0,
	by_rule: 0,
	replaced_values: []
}

beforeEach(() => {
	for (const fn of [...Object.values(api), ...Object.values(message)]) fn.mockReset()
	api.getAssetContextOptions.mockResolvedValue({
		data: { roles: [], services: ["DNS"], owners: [], business_units: [], tags: [] }
	})
	api.getAssetContextSummaries.mockResolvedValue({
		data: {
			summaries: [
				{ ...ref(WS02), role: null, services: ["Print Spooler"], tags: [{ key: "env", value: "test" }] }
			]
		}
	})
	api.previewBulkEdit.mockResolvedValue(review({ fields: [FIELD] }))
	api.bulkEdit.mockResolvedValue({ data: { success: true, message: "", updated: 2, left_out: [], edit_id: "e1" } })
})

describe("bulkEditModal (#1430)", () => {
	it("writes what the review answered, and nothing before it", async () => {
		const w = await open()
		expect(w.text()).toContain("Edit 2 agents")
		expect(w.text()).toContain("dc01 (001)")
		expect(byId(w, "next").attributes("disabled")).toBeDefined()

		await choose(w, "criticality", "Low")
		await choose(w, "role", "Workstation")
		await choose(w, "addTags", ["site=denver"])
		await click(w, "next")

		const request = {
			agents: [ref(DC01), ref(WS02)],
			changes: {
				criticality: "Low",
				role: "Workstation",
				tags: { add: [{ key: "site", value: "denver" }], remove: [] }
			},
			only_missing: false
		}
		expect(api.previewBulkEdit).toHaveBeenCalledExactlyOnceWith(request, expect.any(AbortSignal))
		expect(api.bulkEdit).not.toHaveBeenCalled()
		expect(byId(w, "changing").text()).toBe("2 of 2 agents will change.")
		expect(byId(w, "row").text()).toContain("Set on 1")

		await click(w, "apply")
		expect(api.bulkEdit).toHaveBeenCalledExactlyOnceWith({ ...request, review: "token-1" })
		expect(message.success).toHaveBeenCalledWith("2 agents updated")
		expect(w.emitted("updated")).toHaveLength(1)
		expect(w.emitted("update:show")).toEqual([[false]])
	})

	it("clears a text only when that is ticked", async () => {
		const w = await open()
		await choose(w, "owner", "Finance IT")
		await click(w, "owner-clear")
		await click(w, "next")
		expect(api.previewBulkEdit.mock.calls[0]?.[0].changes).toEqual({ owner: null })
	})

	it("offers only criticality and tags for several customers' agents", async () => {
		const w = await open([DC01, OTHER])
		expect(byId(w, "customers").exists()).toBe(true)
		for (const id of ["role", "owner", "business_unit", "addServices", "removeServices"]) {
			expect(byId(w, id).exists(), id).toBe(false)
		}
		expect(byId(w, "addTags").exists()).toBe(true)

		// Back to one customer's agents: everything can be edited.
		await w.setProps({ agents: [DC01] })
		expect(byId(w, "customers").exists()).toBe(false)
		expect(byId(w, "role").exists()).toBe(true)
	})

	it("offers to remove what the agents hold", async () => {
		const w = await open()
		const optionsOf = (id: string) =>
			w
				.findAllComponents(NSelect)
				.find(select => select.attributes("data-testid") === `bulk-edit-${id}`)
				?.props("options")
		expect(optionsOf("removeServices")).toEqual([{ label: "Print Spooler (1)", value: "Print Spooler" }])
		expect(optionsOf("removeTags")).toEqual([{ label: "env=test (1)", value: "env=test" }])
	})

	it("reviews again for only what's missing, and writes that", async () => {
		const w = await open()
		await choose(w, "criticality", "Low")
		await click(w, "next")
		api.previewBulkEdit.mockResolvedValue(review({ fields: [FIELD], changing: 1, review: "token-2" }))
		w.findComponent(NSwitch).vm.$emit("update:value", true)
		await flushPromises()

		expect(api.previewBulkEdit.mock.calls.map(([request]) => request.only_missing)).toEqual([false, true])
		expect(byId(w, "apply").text()).toBe("Update 1 agent")
		await click(w, "apply")
		expect(api.bulkEdit.mock.calls[0]?.[0]).toMatchObject({ only_missing: true, review: "token-2" })
	})

	it("says why a 409 wrote nothing, and shows a new review", async () => {
		const w = await open()
		await choose(w, "criticality", "Low")
		await click(w, "next")
		api.bulkEdit.mockRejectedValueOnce({
			response: { status: 409, data: { message: "One of these agents changed" } }
		})
		api.previewBulkEdit.mockResolvedValue(review({ fields: [FIELD], review: "token-2" }))
		await click(w, "apply")

		expect(message.error).toHaveBeenCalledWith("One of these agents changed.", expect.anything())
		expect(w.emitted("updated")).toBeUndefined()
		expect(api.previewBulkEdit).toHaveBeenCalledTimes(2)
		await click(w, "apply")
		expect(api.bulkEdit.mock.calls.map(([request]) => request.review)).toEqual(["token-1", "token-2"])
		expect(w.emitted("updated")).toHaveLength(1)
	})

	it("names who drops from Critical or High, and who is left out", async () => {
		const left_out = [{ ...ref(WS02), reason: "no_customer" as const, message: "It has no customer" }]
		const lowered = [{ ...ref(DC01), criticality: "Critical" as const }]
		api.previewBulkEdit.mockResolvedValue(review({ fields: [FIELD], lowered, lowered_total: 1, left_out }))
		const w = await open()
		await choose(w, "criticality", "Low")
		await click(w, "next")
		expect(byId(w, "lowered").text()).toContain("dc01 (Critical)")
		expect(byId(w, "left-out").text()).toContain("ws02")
		expect(byId(w, "left-out").text()).toContain("It has no customer")
	})

	it("has nothing to update when nothing would change", async () => {
		api.previewBulkEdit.mockResolvedValue(review({ changing: 0 }))
		const w = await open()
		await choose(w, "addTags", ["PCI"])
		await click(w, "next")
		expect(byId(w, "changing").text()).toBe("Nothing would change.")
		expect(byId(w, "apply").attributes("disabled")).toBeDefined()
		// No field is set, so there is nothing "only what's missing" could keep.
		expect(byId(w, "only-missing").exists()).toBe(false)
	})

	it("keeps the choices when a review fails, and on Back", async () => {
		const w = await open()
		await choose(w, "criticality", "High")
		api.previewBulkEdit.mockRejectedValueOnce({ response: { status: 400, data: { message: "No" } } })
		await click(w, "next")
		expect(message.error).toHaveBeenCalledWith("No.", expect.anything())
		expect(byId(w, "changes").exists()).toBe(true)

		await click(w, "next")
		await click(w, "back")
		await click(w, "next")
		expect(api.previewBulkEdit.mock.calls.map(([request]) => request.changes)).toEqual(
			Array.from({ length: 3 }, () => ({ criticality: "High" }))
		)
	})

	it("takes an agent out of the selection, and closes after the last", async () => {
		const w = await open()
		w.findComponent(SelectedAgents).vm.$emit("remove", WS02)
		expect(w.emitted("remove")).toEqual([[WS02]])
		await w.setProps({ agents: [DC01] })
		expect(w.emitted("update:show")).toBeUndefined()
		await w.setProps({ agents: [] })
		expect(w.emitted("update:show")).toEqual([[false]])
	})

	it("starts over each time it opens", async () => {
		const w = await open()
		await choose(w, "criticality", "High")
		await click(w, "next")
		await w.setProps({ show: false })
		await w.setProps({ show: true })
		expect(byId(w, "changes").exists()).toBe(true)
		expect(byId(w, "next").attributes("disabled")).toBeDefined()
	})
})
