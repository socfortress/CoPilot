/**
 * RB-15 in the builder: a saved playbook holding a block whose type this CoPilot no longer offers loads without it,
 * and without every edge that touched it (none left dangling); the load warns, naming the dropped block and its type,
 * instead of saying "Loaded" (the warning stays until closed or the list clears); a kept block reading the dropped one
 * loses those inputs, so the confirmed Save is never refused for them. The dropped blocks are not unsaved changes (the
 * leave and replace guards stay quiet: the stored playbook still has them), but Save over the stored playbook asks first,
 * listing them, with Save as copy beside it and one confirmation at a time. Confirming sends a graph without them;
 * afterwards the next Save goes straight through. A clean load is unchanged, and opening another playbook clears the list.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { VNode, VNodeArrayChildren } from "vue"
import type { PlaybookDetail } from "@/types/playbooks.d"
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
type LeaveGuard = (to: unknown, from: unknown, next: (v?: boolean) => void) => void
const hooks = vi.hoisted(() => ({ leave: null as LeaveGuard | null }))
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
		onBeforeRouteLeave: (fn: LeaveGuard) => {
			hooks.leave = fn
		}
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

const SAVED_ID = "12"
const SAVED_NAME = "Mine"
const STARTER = "template:branch-and-rejoin"

/**
 * A saved playbook ana may update in place; `gone` (when asked) is a block of a type this CoPilot no longer offers;
 * `bound` makes `cm` read it (an input bound to its output, and its for-each list over it).
 */
function saved(withGone: boolean, bound = false): PlaybookDetail {
	const nodes: PlaybookDetail["graph"]["nodes"] = [
		{ id: "case", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} },
		{ id: "cm", type: "alert_comment", position: { x: 640, y: 150 }, inputs: { body: "Hello" } }
	]
	const edges: PlaybookDetail["graph"]["edges"] = [{ source: "case", target: "cm" }]
	if (withGone) {
		nodes.splice(1, 0, { id: "gone", type: "gone_type", name: "old‮block", position: { x: 360, y: 150 }, inputs: {} })
		edges.push({ source: "case", target: "gone" }, { source: "gone", target: "cm" }, { source: "cm", target: "ghost" })
		if (bound) {
			const cm = nodes.find(n => n.id === "cm")
			if (cm) {
				cm.inputs = { body: { node: "gone", path: "text" }, note: { item: "value" }, keep: "Hello" }
				cm.foreach = { node: "gone", path: "rows" }
			}
		}
	}
	return {
		id: SAVED_ID,
		name: SAVED_NAME,
		description: "",
		tags: [],
		customer_code: "acme",
		enabled: true,
		is_template: false,
		node_count: nodes.length,
		created_by: "ana",
		updated_at: null,
		graph: { nodes, edges }
	}
}

function starter(gone = false): PlaybookDetail {
	return { ...saved(gone), id: STARTER, name: "Branch & rejoin (Join)", is_template: true, customer_code: null }
}

function savedAnswer() {
	const pb = saved(false)
	return { data: { success: true, message: "ok", playbook: { ...pb, graph: { nodes: [], edges: [] } } } }
}

let withGone = true
let boundToGone = false
let starterGone = false
const toastDestroy = vi.fn()

beforeEach(() => {
	localStorage.clear()
	withGone = true
	boundToGone = false
	starterGone = false
	hooks.leave = null
	toastDestroy.mockReset()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	ui.message.warning.mockImplementation(() => ({ destroy: toastDestroy }))
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.libraryItem.mockImplementation(async (id: string) => ({
		data: { success: true, playbook: id === STARTER ? starter(starterGone) : saved(withGone, boundToGone) }
	}))
	api.validateGraph.mockResolvedValue({ data: { valid: true, message: "No issues", issues: [] } })
	api.updateLibrary.mockResolvedValue(savedAnswer())
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

async function loaded(gone: boolean): Promise<Builder> {
	withGone = gone
	const b = await makeBuilder()
	await b.loadPlaybook(SAVED_ID)
	await flushPromises()
	await nextTick()
	return b
}

interface DropDialog {
	title: string
	content: string | (() => VNode)
	action?: () => VNode
	onPositiveClick?: () => void
	onClose?: () => void
}

function lastDialog(): DropDialog {
	const calls = ui.dialog.warning.mock.calls
	return calls[calls.length - 1][0] as DropDialog
}

function dialogText(d: DropDialog): string {
	if (typeof d.content === "string") return d.content
	const v = d.content()
	return typeof v.children === "string" ? v.children : ""
}

/** The confirmation's own buttons (its `action` row): their labels and click handlers, by data-test. */
function actionButtons(d: DropDialog): Record<string, { label: string; click: () => void }> {
	const row = d.action?.()
	const out: Record<string, { label: string; click: () => void }> = {}
	for (const child of (row?.children as VNodeArrayChildren | undefined) || []) {
		const v = child as VNode
		const props = (v.props || {}) as { "data-test"?: string; onClick?: () => void }
		const slot = (v.children as { default?: () => string } | null)?.default
		if (props["data-test"]) out[props["data-test"]] = { label: slot ? slot() : "", click: () => props.onClick?.() }
	}
	return out
}

describe("applyPlaybook leaves out blocks it can't rebuild (RB-15)", () => {
	it("puts the known blocks on the canvas with only the edges between them", async () => {
		const b = await loaded(true)
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["case", "cm"])
		const ids = new Set(b.nodes.value.map(n => n.id))
		expect(b.edges.value.every(e => ids.has(e.source) && ids.has(e.target))).toBe(true)
		expect(b.edges.value.map(e => `${e.source}>${e.target}`)).toEqual(["case>cm"])
	})

	it("warns, naming the dropped block and its type as text, until closed, instead of saying Loaded", async () => {
		await loaded(true)
		expect(ui.message.success).not.toHaveBeenCalled()
		expect(ui.message.warning).toHaveBeenCalledTimes(1)
		const [text, opts] = ui.message.warning.mock.calls[0] as [string, { duration: number; closable: boolean }]
		expect(text).toContain("without 1 block")
		expect(text).toContain("old⟨U+202E⟩block (gone_type)")
		expect(text).not.toContain("‮")
		expect(text).toContain("Saving it would remove it from the stored playbook")
		expect(opts.closable).toBe(true)
		expect(opts.duration).toBe(0)
		expect(toastDestroy).not.toHaveBeenCalled()
	})

	it("is not unsaved changes: the leave guard and opening another playbook don't ask", async () => {
		const b = await loaded(true)
		expect(b.isDirty.value).toBe(false)
		const next = vi.fn()
		hooks.leave?.({}, {}, next)
		expect(next).toHaveBeenCalledWith()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
	})

	it("clears a kept block's inputs and for-each list that read the dropped block, and says so", async () => {
		boundToGone = true
		const b = await loaded(true)
		const cm = b.nodes.value.find(n => n.id === "cm")
		expect(cm?.data.bindings).toEqual({ keep: "Hello" })
		expect(cm?.data.foreach).toBeNull()
		const [text] = ui.message.warning.mock.calls[0] as [string]
		expect(text).toContain("What read it was cleared:")
		expect(text).toContain("body, note, its for-each list")
	})

	it("a starter template's warning never says Save would remove them (its Save opens Save as)", async () => {
		starterGone = true
		const b = await makeBuilder()
		await b.loadPlaybook(STARTER)
		await flushPromises()
		const [text] = ui.message.warning.mock.calls[0] as [string]
		expect(text).toContain("without 1 block")
		expect(text).not.toContain("Saving it would remove")
	})
})

describe("save over the stored playbook asks first (RB-15)", () => {
	it("save opens 'Save without 1 block?' listing it, with Cancel, Save as copy and Save without them, and sends nothing", async () => {
		const b = await loaded(true)
		ui.dialog.warning.mockClear()
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.updateLibrary).not.toHaveBeenCalled()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		const d = lastDialog()
		expect(d.title).toBe("Save without 1 block?")
		expect(dialogText(d)).toContain("old⟨U+202E⟩block (gone_type)")
		const btns = actionButtons(d)
		expect(btns["dropsave-cancel"].label).toBe("Cancel")
		expect(btns["dropsave-copy"].label).toBe("Save as copy")
		expect(btns["dropsave-confirm"].label).toBe("Save without them")
	})

	it("a second Save (or Ctrl+S) while the confirmation is open stacks nothing; after Cancel it asks again", async () => {
		const b = await loaded(true)
		ui.dialog.warning.mockClear()
		b.saveOrSaveAs()
		b.saveOrSaveAs()
		await b.saveInPlace()
		await flushPromises()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		actionButtons(lastDialog())["dropsave-cancel"].click()
		expect(api.updateLibrary).not.toHaveBeenCalled()
		b.saveOrSaveAs()
		await flushPromises()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(2)
		// closing it any other way (its close button) answers it too
		lastDialog().onClose?.()
		b.saveOrSaveAs()
		await flushPromises()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(3)
	})

	it("save as copy opens Save as and leaves the stored playbook untouched", async () => {
		const b = await loaded(true)
		ui.dialog.warning.mockClear()
		b.saveOrSaveAs()
		await flushPromises()
		actionButtons(lastDialog())["dropsave-copy"].click()
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(true)
		expect(api.updateLibrary).not.toHaveBeenCalled()
	})

	it("confirming PUTs a graph without the dropped block or a dangling edge; then the next Save goes straight through", async () => {
		const b = await loaded(true)
		ui.dialog.warning.mockClear()
		b.saveOrSaveAs()
		await flushPromises()
		actionButtons(lastDialog())["dropsave-confirm"].click()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		const [id, body] = api.updateLibrary.mock.calls[0] as [string, { graph: { nodes: { id: string }[]; edges: { source: string; target: string }[] } }]
		expect(id).toBe(SAVED_ID)
		const sent = new Set(body.graph.nodes.map(n => n.id))
		expect(sent.has("gone")).toBe(false)
		expect(sent.has("case") && sent.has("cm")).toBe(true)
		expect(body.graph.edges.every(e => sent.has(e.source) && sent.has(e.target))).toBe(true)
		await nextTick()
		expect(b.isDirty.value).toBe(false)
		// the load's warning goes with the list
		expect(toastDestroy).toHaveBeenCalled()
		ui.dialog.warning.mockClear()
		b.saveOrSaveAs()
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.updateLibrary).toHaveBeenCalledTimes(2)
	})

	it("the confirmed Save never binds to the dropped block (no input or for-each list names it)", async () => {
		boundToGone = true
		const b = await loaded(true)
		ui.dialog.warning.mockClear()
		b.saveOrSaveAs()
		await flushPromises()
		expect(dialogText(lastDialog())).toContain("The inputs that read it were cleared:")
		actionButtons(lastDialog())["dropsave-confirm"].click()
		await flushPromises()
		const [, body] = api.updateLibrary.mock.calls[0] as [string, { graph: { nodes: { id: string; inputs?: unknown; foreach?: unknown }[] } }]
		expect(JSON.stringify(body.graph.nodes)).not.toContain("gone")
		const cm = body.graph.nodes.find(n => n.id === "cm")
		expect(cm?.foreach ?? null).toBeNull()
	})
})

describe("a clean load is unchanged (RB-15)", () => {
	it("says Loaded, is not dirty, and Save PUTs straight away", async () => {
		const b = await loaded(false)
		expect(ui.message.success).toHaveBeenCalledWith(`Loaded “${SAVED_NAME}”`)
		expect(ui.message.warning).not.toHaveBeenCalled()
		expect(b.isDirty.value).toBe(false)
		b.saveOrSaveAs()
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
	})

	it("opening another playbook goes straight ahead (nothing unsaved) and clears the dropped list and its warning", async () => {
		const b = await loaded(true)
		ui.dialog.warning.mockClear()
		await b.loadPlaybook(STARTER)
		await flushPromises()
		await nextTick()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(toastDestroy).toHaveBeenCalled()
		expect(b.isDirty.value).toBe(false)
	})
})
