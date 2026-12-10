/**
 * RB-11 in the block panel (BlockConfig.loadPickers): the pick lists a picker block reads come from GET /pickers for the
 * run's customer, with the lists the server cut or couldn't read handed to its fields; a whole request that fails says
 * why (the API's message before its detail) and offers Retry only where asking again could help; the Retry asks again
 * for the current customer; and an answer for a customer the panel has left never lands after the reset.
 */
import type { Pickers } from "../pickerNotes"
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { categorySources } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({ pickers: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({ name: "AppsBrowser", props: { catalog: { type: Object, default: null } }, setup: () => () => h("div") })
}))
vi.mock("../BindingField.vue", () => ({
	default: defineComponent({
		name: "BindingField",
		props: { input: { type: Object, required: true }, node: Object, pickers: Object },
		setup: props => () => h("div", { class: "bf-stub", "data-input": (props.input as { name: string }).name })
	})
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
beforeEach(() => {
	api.pickers.mockReset()
})
afterAll(() => vi.unstubAllGlobals())

const ASSIGN: PlaybookNodeType = {
	type: "assign_alert",
	label: "Assign alert",
	category: "response",
	description: "Assign the alert",
	inputs: [{ name: "assigned_to", label: "Assign to", kind: "literal", required: true, picker: "assignee" }],
	required_scopes: [],
	output_kind: "result",
	risk: "change",
	can_fail: true
}

function stub(customer: string) {
	const sources = categorySources()
	const customerCode = ref(customer)
	const selected = ref({ id: "a1", data: { def: ASSIGN, bindings: {}, params: {}, result: null, name: "assign_1", foreach: null } })
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId: ref<string | null>("a1"),
		duplicateNode: vi.fn(),
		removeNode: vi.fn(),
		untrustedInputs: () => [],
		promptQuestion: () => "",
		promptOptions: () => [],
		blockNameError: () => "",
		setBlockName: vi.fn(),
		useAutoName: vi.fn(),
		setBlockNotes: vi.fn(),
		BLOCK_NOTES_MAX: 500,
		nodes: computed(() => [selected.value]),
		edges: ref([]),
		customerCode,
		runStatus: ref(null),
		cat: { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(null), load: vi.fn() },
		blockRef: (id: string) => id,
		currentArtifact: () => "",
		currentAction: () => "",
		selectedActionDesc: () => "",
		selectedActionParams: () => [],
		selectedArtifactParams: () => [],
		onSelectArtifact: vi.fn(),
		onSelectAction: vi.fn(),
		paramValue: () => "",
		setParam: vi.fn(),
		setActionParam: vi.fn(),
		setLiteral: vi.fn(),
		actionsUnavailableText: ref(""),
		actionCatalog: ref([]),
		actionCatalogLoading: ref(false),
		isSubplaybookInput: () => false,
		playbookOptionsLoading: ref(false),
		currentSubplaybook: () => "",
		subplaybookOptions: ref([]),
		onSelectSubplaybook: vi.fn(),
		subplaybookLabel: () => "",
		setForeachNode: vi.fn(),
		foreachText: () => "",
		outgoingEdges: () => [],
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [],
		removeEdgeById: vi.fn()
	}
	return { ctx, customerCode }
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

function pickersOf(w: ReturnType<typeof render>): Pickers {
	const field = w.findAllComponents({ name: "BindingField" }).find(c => (c.props("input") as { name: string }).name === "assigned_to")
	expect(field).toBeTruthy()
	return field?.props("pickers") as Pickers
}

function failure(status: number | null, data: Record<string, unknown> | null) {
	return Object.assign(new Error("failed"), status === null ? {} : { response: { status, data } })
}

const ONE_ANALYST = { event_sources: [], assignees: [{ username: "jane", role: "analyst" }], tags: [], truncated: [], unavailable: [] }

describe("blockConfig pickers (RB-11)", () => {
	it("hands the server's truncated and unavailable lists to the picker", async () => {
		api.pickers.mockResolvedValue({
			data: { success: true, message: "", event_sources: [], assignees: [{ username: "jane", role: "analyst" }], tags: ["a"], truncated: ["assignees"], unavailable: ["event_sources"] }
		})
		const { ctx } = stub("ACME")
		const w = render(ctx)
		await flushPromises()
		expect(api.pickers).toHaveBeenCalledWith("ACME")
		const p = pickersOf(w)
		expect(p.customerCode).toBe("ACME")
		expect(p.assignees).toEqual([{ username: "jane", role: "analyst" }])
		expect(p.truncated).toEqual(["assignees"])
		expect(p.unavailable).toEqual(["event_sources"])
		expect(p.loading).toBe(false)
		w.unmount()
	})

	it("an answer for a customer left before it arrives never lands after the reset to none", async () => {
		let resolve: (v: unknown) => void = () => {}
		api.pickers.mockImplementation(() => new Promise(r => (resolve = r)))
		const { ctx, customerCode } = stub("ACME")
		const w = render(ctx)
		await flushPromises()
		expect(pickersOf(w).loading).toBe(true)
		customerCode.value = ""
		await nextTick()
		resolve({ data: { ...ONE_ANALYST, assignees: [{ username: "late", role: "analyst" }] } })
		await flushPromises()
		const p = pickersOf(w)
		expect(p.customerCode).toBe("")
		expect(p.assignees).toEqual([])
		expect(p.loading).toBe(false)
		w.unmount()
	})

	it("a failed request reads the message before the detail, every list unavailable, and a 5xx may be retried", async () => {
		api.pickers.mockRejectedValue(failure(503, { success: false, message: "Indexer down", detail: "ignored" }))
		const { ctx } = stub("ACME")
		const w = render(ctx)
		await flushPromises()
		const p = pickersOf(w)
		expect(p.error).toBe("Indexer down")
		expect(p.unavailable).toEqual(["event_sources", "assignees", "tags"])
		expect(p.retryable).toBe(true)
		w.unmount()
	})

	it("a fixed refusal (403) is said without a Retry; no answer says so in its own words", async () => {
		api.pickers.mockRejectedValueOnce(failure(403, { success: false, message: "You do not have access to this customer" }))
		const { ctx, customerCode } = stub("ACME")
		const w = render(ctx)
		await flushPromises()
		expect(pickersOf(w).error).toBe("You do not have access to this customer")
		expect(pickersOf(w).retryable).toBe(false)
		api.pickers.mockRejectedValueOnce(failure(null, null))
		customerCode.value = "BETA"
		await flushPromises()
		expect(pickersOf(w).customerCode).toBe("BETA")
		expect(pickersOf(w).error).toBe("no answer from CoPilot")
		expect(pickersOf(w).retryable).toBe(true)
		w.unmount()
	})

	it("the picker's reload asks /pickers again for the current customer", async () => {
		api.pickers.mockRejectedValueOnce(failure(500, null))
		api.pickers.mockResolvedValueOnce({ data: ONE_ANALYST })
		const { ctx } = stub("ACME")
		const w = render(ctx)
		await flushPromises()
		expect(pickersOf(w).error).toBe("CoPilot answered 500")
		const reload = pickersOf(w).reload
		expect(typeof reload).toBe("function")
		reload?.()
		await flushPromises()
		expect(api.pickers).toHaveBeenCalledTimes(2)
		expect(api.pickers).toHaveBeenLastCalledWith("ACME")
		expect(pickersOf(w).unavailable).toEqual([])
		expect(pickersOf(w).assignees).toEqual([{ username: "jane", role: "analyst" }])
		w.unmount()
	})
})
