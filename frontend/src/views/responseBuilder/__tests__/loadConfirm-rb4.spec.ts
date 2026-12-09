/**
 * RB-4: opening a library playbook, a starter template, an "Open starter" link (all through loadPlaybook) or a Shuffle
 * use-case template (loadUsecaseTemplate) on a canvas with unsaved changes asks first, with the same dialog as Clear:
 * the playbook being opened named, and that the changes will be discarded. Cancelling (or closing the dialog) leaves
 * everything as it was: no request, the same blocks, still unsaved, the undo history intact. A clean canvas loads
 * straight away. Reopening a past run (openRun: Recent runs, the approvals queue) replaces the canvas too and asks the
 * same way.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookDetail, ShuffleUsecaseTemplate } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { createBuilder } from "../useBuilder"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	libraryItem: vi.fn(),
	validateGraph: vi.fn(),
	run: vi.fn(),
	runStatus: vi.fn(),
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	deleteLibrary: vi.fn(),
	alertContext: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] } })
}))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({
		options: { value: [{ label: "Acme (acme)", value: "acme" }] },
		loading: { value: false },
		load: () => Promise.resolve(),
		reload: () => Promise.resolve()
	})
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => ui.message,
	useDialog: () => ui.dialog
}))
vi.mock("vue-router", async () => {
	const { reactive: r } = await import("vue")
	const route = r({ query: {} as Record<string, unknown>, params: {}, path: "/response-builder", name: "ResponseBuilder", hash: "" })
	return {
		useRoute: () => route,
		useRouter: () => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}) }),
		onBeforeRouteLeave: () => {}
	}
})

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null

async function makeBuilder(): Promise<Builder> {
	const holder: { b?: Builder } = {}
	const Host = defineComponent({
		setup() {
			holder.b = createBuilder({ bodyRef: ref(null) })
			return () => h("div")
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("the builder did not mount")
	return holder.b
}

// The listed starters (catalogSources.json): the dialog names them from the listing, before anything is fetched.
const FIRST = "template:branch-and-rejoin"
const SECOND = "template:c2-beacon-triage"
const SECOND_NAME = "C2 / outbound beacon triage"

function playbook(id: string, name: string, commentBody: string): PlaybookDetail {
	return {
		id,
		name,
		description: "",
		tags: [],
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 2,
		graph: {
			nodes: [
				{ id: "case", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} },
				{ id: "cm", type: "alert_comment", position: { x: 360, y: 150 }, inputs: { body: commentBody } }
			],
			edges: [{ source: "case", target: "cm" }]
		}
	}
}

function usecase(): ShuffleUsecaseTemplate {
	return {
		...playbook("shuffle-usecase:case", "Open a case from the alert", "From the use-case."),
		requires_shuffle_apps: [],
		requires_shuffle_categories: [],
		source: "shuffle_usecase",
		based_on: null,
		usecases: []
	}
}

const CLEAN = { data: { valid: true, message: "No issues", issues: [] } }

beforeEach(() => {
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.libraryItem.mockImplementation(async (id: string) => ({
		data: { success: true, playbook: playbook(id, id === SECOND ? SECOND_NAME : "Branch & rejoin (Join)", `body of ${id}`) }
	}))
	api.validateGraph.mockResolvedValue(CLEAN)
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

function commentBody(b: Builder): unknown {
	return b.nodes.value.find(n => n.id === "cm")?.data.bindings.body
}

/** A builder with FIRST on the canvas and an unsaved change (its name edited). */
async function dirtyBuilder(): Promise<Builder> {
	const b = await makeBuilder()
	await b.loadPlaybook(FIRST)
	await flushPromises()
	await nextTick()
	expect(b.isDirty.value).toBe(false)
	b.pbName.value = "changed"
	await nextTick()
	expect(b.isDirty.value).toBe(true)
	api.libraryItem.mockClear()
	return b
}

function lastDialog() {
	const calls = ui.dialog.warning.mock.calls
	return calls[calls.length - 1][0] as {
		title: string
		content: string
		positiveText: string
		negativeText: string
		onPositiveClick: () => void
		onNegativeClick?: () => void
	}
}

describe("loadPlaybook asks before discarding unsaved changes (RB-4)", () => {
	it("on a clean canvas it loads straight away, with no dialog", async () => {
		const b = await makeBuilder()
		await b.loadPlaybook(FIRST)
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.libraryItem).toHaveBeenCalledTimes(1)
		expect(api.libraryItem).toHaveBeenCalledWith(FIRST)
		expect(b.nodes.value).toHaveLength(2)
		expect(commentBody(b)).toBe(`body of ${FIRST}`)
		// just loaded: still clean, so the next one loads straight away too
		await nextTick()
		await b.loadPlaybook(SECOND)
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(commentBody(b)).toBe(`body of ${SECOND}`)
	})

	it("on a dirty canvas it asks first, naming the playbook; nothing is fetched or replaced until Open", async () => {
		const b = await dirtyBuilder()
		const before = { nodes: b.nodes.value, edges: b.edges.value }
		await b.loadPlaybook(SECOND)
		await flushPromises()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		const d = lastDialog()
		expect(d.title).toBe(`Open “${SECOND_NAME}”?`)
		expect(d.content).toContain("unsaved changes")
		expect(d.content).toContain(SECOND_NAME)
		expect(d.content).toContain("discards them")
		expect(d.positiveText).toBe("Open")
		expect(d.negativeText).toBe("Cancel")
		// not confirmed: everything as it was
		expect(api.libraryItem).not.toHaveBeenCalled()
		expect(b.nodes.value).toBe(before.nodes)
		expect(b.edges.value).toBe(before.edges)
		expect(b.pbName.value).toBe("changed")
		expect(b.isDirty.value).toBe(true)
		expect(commentBody(b)).toBe(`body of ${FIRST}`)
		// Cancel closes the dialog and changes nothing
		d.onNegativeClick?.()
		await flushPromises()
		expect(api.libraryItem).not.toHaveBeenCalled()
		expect(b.isDirty.value).toBe(true)
		expect(b.pbName.value).toBe("changed")
		// Open: fetched and put on the canvas
		d.onPositiveClick()
		await flushPromises()
		expect(api.libraryItem).toHaveBeenCalledTimes(1)
		expect(api.libraryItem).toHaveBeenCalledWith(SECOND)
		expect(commentBody(b)).toBe(`body of ${SECOND}`)
		expect(b.pbName.value).toBe(SECOND_NAME)
		await nextTick()
		expect(b.isDirty.value).toBe(false)
	})

	it("a row whose id isn't in the listing reads 'this playbook', unquoted", async () => {
		const b = await dirtyBuilder()
		await b.loadPlaybook("999")
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		expect(lastDialog().title).toBe("Open this playbook?")
		expect(lastDialog().content).toBe("You have unsaved changes. Opening this playbook replaces the canvas and discards them.")
		expect(lastDialog().content).not.toContain("“")
		expect(api.libraryItem).not.toHaveBeenCalled()
	})

	it("a failed load after Open shows the server's message first", async () => {
		const b = await dirtyBuilder()
		api.libraryItem.mockRejectedValueOnce({ response: { data: { success: false, message: "Playbook 999 not found", detail: "other" } } })
		await b.loadPlaybook("999")
		lastDialog().onPositiveClick()
		await flushPromises()
		expect(ui.message.error).toHaveBeenCalledWith("Playbook 999 not found")
		expect(commentBody(b)).toBe(`body of ${FIRST}`)
	})
})

describe("loadUsecaseTemplate asks before discarding unsaved changes (RB-4)", () => {
	it("dirty: Cancel leaves the canvas untouched and validates nothing; Open applies and validates once", async () => {
		const b = await dirtyBuilder()
		api.validateGraph.mockClear()
		const t = usecase()
		await b.loadUsecaseTemplate(t, "acme")
		await flushPromises()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		const d = lastDialog()
		expect(d.title).toBe(`Open “${t.name}”?`)
		expect(d.content).toContain("discards them")
		expect(d.positiveText).toBe("Open")
		expect(commentBody(b)).toBe(`body of ${FIRST}`)
		expect(b.isDirty.value).toBe(true)
		expect(api.validateGraph).not.toHaveBeenCalled()
		d.onNegativeClick?.()
		await flushPromises()
		expect(api.validateGraph).not.toHaveBeenCalled()
		expect(commentBody(b)).toBe(`body of ${FIRST}`)
		d.onPositiveClick()
		await flushPromises()
		expect(commentBody(b)).toBe("From the use-case.")
		expect(b.pbName.value).toBe(t.name)
		expect(api.validateGraph).toHaveBeenCalledTimes(1)
		expect(api.validateGraph.mock.calls[0][1]).toMatchObject({ customer_code: "acme" })
		expect(api.libraryItem).not.toHaveBeenCalled()
	})

	it("clean: no dialog, applied and validated at once (SB-27D unchanged)", async () => {
		const b = await makeBuilder()
		await b.loadUsecaseTemplate(usecase(), "acme")
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(commentBody(b)).toBe("From the use-case.")
		expect(api.validateGraph).toHaveBeenCalledTimes(1)
	})
})

describe("clearAll keeps its confirmation (RB-4 regression)", () => {
	it("dirty: asks with its own wording, clears only on Clear", async () => {
		const b = await dirtyBuilder()
		b.clearAll()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		const d = lastDialog()
		expect(d.title).toBe("Clear the playbook?")
		expect(d.content).toBe("You have unsaved changes. Clear the canvas and discard them?")
		expect(d.positiveText).toBe("Clear")
		expect(d.negativeText).toBe("Cancel")
		expect(b.nodes.value).toHaveLength(2)
		d.onPositiveClick()
		expect(b.nodes.value).toHaveLength(0)
	})

	it("clean: clears straight away", async () => {
		const b = await makeBuilder()
		await b.loadPlaybook(FIRST)
		await flushPromises()
		await nextTick()
		b.clearAll()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(b.nodes.value).toHaveLength(0)
	})
})

function key(k: string, shift = false) {
	window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey: true, shiftKey: shift, bubbles: true }))
}
async function settle() {
	await flushPromises()
	await nextTick()
	await flushPromises()
}

describe("cancel keeps the undo history (RB-4)", () => {
	it("an edit made before a cancelled open is still there, and Ctrl+Z still undoes it", async () => {
		const b = await makeBuilder()
		await b.loadPlaybook(FIRST)
		await settle()
		const cm = b.nodes.value.find(n => n.id === "cm")
		if (!cm) throw new Error("no comment block")
		cm.data.bindings.body = "edited"
		await settle()
		expect(b.isDirty.value).toBe(true)
		await b.loadPlaybook(SECOND)
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		lastDialog().onNegativeClick?.()
		await settle()
		expect(api.libraryItem).toHaveBeenCalledTimes(1)
		expect(commentBody(b)).toBe("edited")
		key("z")
		await settle()
		expect(commentBody(b)).toBe(`body of ${FIRST}`)
		key("z", true)
		await settle()
		expect(commentBody(b)).toBe("edited")
	})
})

describe("openRun asks before discarding unsaved changes (RB-4)", () => {
	it("dirty: asks, reads nothing until Open; Cancel changes nothing", async () => {
		const b = await dirtyBuilder()
		await b.openRun("run_abc")
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		const d = lastDialog()
		expect(d.title).toBe("Open this run?")
		expect(d.content).toBe("You have unsaved changes. Opening the run replaces the canvas and discards them.")
		expect(d.positiveText).toBe("Open")
		expect(d.negativeText).toBe("Cancel")
		expect(api.runStatus).not.toHaveBeenCalled()
		d.onNegativeClick?.()
		await flushPromises()
		expect(api.runStatus).not.toHaveBeenCalled()
		expect(b.isDirty.value).toBe(true)
		expect(b.pbName.value).toBe("changed")
		expect(commentBody(b)).toBe(`body of ${FIRST}`)
		d.onPositiveClick()
		await flushPromises()
		expect(api.runStatus).toHaveBeenCalledWith("run_abc")
	})

	it("clean: reads the run straight away, with no dialog", async () => {
		const b = await makeBuilder()
		void b.openRun("run_abc")
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.runStatus).toHaveBeenCalledWith("run_abc")
	})
})
