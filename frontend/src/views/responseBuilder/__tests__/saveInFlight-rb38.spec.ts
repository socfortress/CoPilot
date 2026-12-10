/**
 * RB-38: a Save is judged on what it sent, never on the canvas its answer finds. Edits made while the PUT or POST is in
 * flight (blocks, bindings, a rename) stay unsaved, and a rename typed meanwhile is kept; a server-normalized name is
 * adopted when it wasn't edited. A Clear, another playbook, template or run opened during the save keeps its own canvas
 * (the answer only says Saved), and a load that never replaced the canvas never drops the save. One save at a time:
 * Ctrl/Cmd+S, Save and Enter do nothing while one is in flight, and Ctrl/Cmd+S with Save as open submits it with the
 * typed name and the picked customer. Deleting the loaded playbook leaves its graph as an unsaved copy: Save opens Save
 * as, and leaving or replacing the canvas asks first.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookDetail, PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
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
const STARTER = "template:branch-and-rejoin"
const STARTER_NAME = "Branch & rejoin (Join)"

function saved(): PlaybookDetail {
	return {
		id: SAVED_ID,
		name: "Mine",
		description: "",
		tags: [],
		customer_code: "acme",
		enabled: true,
		is_template: false,
		node_count: 2,
		created_by: "ana",
		updated_at: null,
		graph: {
			nodes: [
				{ id: "case", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} },
				{ id: "cm", type: "alert_comment", position: { x: 640, y: 150 }, inputs: { body: "Hello" } }
			],
			edges: [{ source: "case", target: "cm" }]
		}
	}
}

function starter(): PlaybookDetail {
	return { ...saved(), id: STARTER, name: STARTER_NAME, is_template: true, customer_code: null }
}

function stamp(id: string, type: string): PlaybookNodeRun {
	return { node_id: id, node_type: type, status: "ok", summary: "" }
}

/** A finished run with no alert, its graph recorded. */
function runOf(id: string): PlaybookRunStatusResponse {
	return {
		success: true,
		run_id: id,
		status: "completed",
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: 2,
		ok_count: 2,
		nodes: [stamp("case", "case_from_alert"), stamp("cm", "alert_comment")],
		created_at: "2026-11-24T10:00:00Z",
		alert_id: null,
		customer_code: "acme",
		entities: {},
		graph: {
			nodes: [
				{ id: "case", type: "case_from_alert", inputs: {} },
				{ id: "cm", type: "alert_comment", inputs: { body: "Hello" } }
			],
			edges: [{ source: "case", target: "cm" }]
		}
	}
}

/** A library row as a save answers it (no graph). */
function answer(id = SAVED_ID, name = "Mine") {
	return { data: { success: true, message: "ok", playbook: { ...saved(), id, name, graph: { nodes: [], edges: [] } } } }
}

/** The next call of `fn` waits until `settle` is called with its answer. */
function deferNext(fn: ReturnType<typeof vi.fn>): { settle: (v: unknown) => void } {
	const out = { settle: (_v: unknown) => {} }
	fn.mockImplementationOnce(
		() =>
			new Promise(resolve => {
				out.settle = resolve
			})
	)
	return out
}

beforeEach(() => {
	localStorage.clear()
	hooks.leave = null
	auth.isAdmin = false
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	ui.message.warning.mockImplementation(() => ({ destroy: () => {} }))
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.libraryItem.mockImplementation(async (id: string) => ({ data: { success: true, playbook: id === STARTER ? starter() : saved() } }))
	api.validateGraph.mockResolvedValue({ data: { valid: true, message: "No issues", issues: [] } })
	api.updateLibrary.mockResolvedValue(answer())
	api.saveLibrary.mockResolvedValue(answer("31", "Copy"))
	api.deleteLibrary.mockResolvedValue({ data: { success: true, message: "ok" } })
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

async function loaded(id = SAVED_ID): Promise<Builder> {
	const b = await makeBuilder()
	await b.loadPlaybook(id)
	await flushPromises()
	await nextTick()
	return b
}

function block(b: Builder, id: string) {
	const n = b.nodes.value.find(x => x.id === id)
	if (!n) throw new Error(`no block ${id}`)
	return n
}

function successTexts(): string[] {
	return ui.message.success.mock.calls.map(c => String(c[0]))
}

function leaveAsks(): boolean {
	const before = ui.dialog.warning.mock.calls.length
	const next = vi.fn()
	hooks.leave?.({}, {}, next)
	return ui.dialog.warning.mock.calls.length === before + 1 && !next.mock.calls.length
}

describe("a save answering late (RB-38)", () => {
	it("keeps edits made while the PUT was in flight unsaved, and the rename typed meanwhile", async () => {
		const b = await loaded()
		expect(b.isDirty.value).toBe(false)
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		// edits while the PUT is in flight
		const cm = block(b, "cm")
		cm.data.bindings.body = "Changed"
		cm.position = { x: cm.position.x + 200, y: cm.position.y }
		b.pbName.value = "Renamed"
		put.settle(answer())
		await flushPromises()
		// what was sent is the canvas as it was, never the edits made after
		const [id, sent] = api.updateLibrary.mock.calls[0] as [string, { name: string; graph: { nodes: { id: string; inputs: Record<string, unknown> }[] } }]
		expect(id).toBe(SAVED_ID)
		expect(sent.name).toBe("Mine")
		expect(sent.graph.nodes.find(n => n.id === "cm")?.inputs.body).toBe("Hello")
		expect(b.isDirty.value).toBe(true)
		expect(b.pbName.value).toBe("Renamed")
		expect(b.loadedId.value).toBe(SAVED_ID)
		expect(b.loadedKind.value).toBe("saved")
		expect(successTexts()).toContain("Saved “Mine”")
		expect(leaveAsks()).toBe(true)
	})

	it("reads clean when nothing changed meanwhile, and again once the edits are undone", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		const cm = block(b, "cm")
		const at = { ...cm.position }
		cm.data.bindings.body = "Changed"
		cm.position = { x: at.x + 200, y: at.y }
		b.pbName.value = "Renamed"
		put.settle(answer())
		await flushPromises()
		expect(b.isDirty.value).toBe(true)
		cm.data.bindings.body = "Hello"
		cm.position = at
		b.pbName.value = "Mine"
		await nextTick()
		expect(b.isDirty.value).toBe(false)
	})

	it("a save with no edit meanwhile is clean", async () => {
		const b = await loaded()
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		expect(b.isDirty.value).toBe(false)
	})

	it("adopts a name the server stored differently when the name wasn't edited", async () => {
		const b = await loaded()
		api.updateLibrary.mockResolvedValue(answer(SAVED_ID, "Mine (stored)"))
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.pbName.value).toBe("Mine (stored)")
		expect(b.isDirty.value).toBe(false)
		expect(successTexts()).toContain("Saved “Mine (stored)”")
	})

	it("a Clear during the save keeps the empty canvas: no identity adopted, and the next Save is a Save as", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		b.clearAll()
		await flushPromises()
		put.settle(answer())
		await flushPromises()
		expect(b.loadedId.value).toBeNull()
		expect(b.loadedKind.value).toBe("new")
		expect(b.pbName.value).toBe("")
		expect(b.nodes.value).toEqual([])
		expect(b.isDirty.value).toBe(false)
		expect(successTexts()).toContain("Saved “Mine”")
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(true)
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
	})

	it("another playbook opened during the save stays: the save's answer never lands on it", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		await b.loadPlaybook(STARTER)
		await flushPromises()
		await nextTick()
		put.settle(answer())
		await flushPromises()
		expect(b.loadedKind.value).toBe("template")
		expect(b.loadedId.value).toBe(STARTER)
		expect(b.pbName.value).toBe(STARTER_NAME)
		expect(b.isDirty.value).toBe(false)
		expect(successTexts()).toContain("Saved “Mine”")
	})

	it("a Save as answering after a Clear never adopts the copy, and closes the modal", async () => {
		const b = await loaded(STARTER)
		b.saveOrSaveAs()
		expect(b.saveAsOpen.value).toBe(true)
		b.saveAsScope.value = "acme"
		const post = deferNext(api.saveLibrary)
		void b.saveAsCopy("Copy")
		await flushPromises()
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
		b.clearAll()
		await flushPromises()
		post.settle(answer("31", "Copy"))
		await flushPromises()
		expect(b.loadedId.value).toBeNull()
		expect(b.loadedKind.value).toBe("new")
		expect(b.saveAsOpen.value).toBe(false)
		expect(b.nodes.value).toEqual([])
		expect(b.isDirty.value).toBe(false)
	})

	it("a load that failed during the save never replaced the canvas, so the save still lands", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		api.libraryItem.mockRejectedValueOnce({ response: { data: { success: false, message: "gone" } } })
		await b.loadPlaybook(STARTER)
		await flushPromises()
		expect(ui.message.error).toHaveBeenCalled()
		put.settle(answer(SAVED_ID, "Mine (stored)"))
		await flushPromises()
		expect(b.loadedId.value).toBe(SAVED_ID)
		expect(b.pbName.value).toBe("Mine (stored)")
		expect(b.isDirty.value).toBe(false)
	})
})

describe("one save at a time (RB-38)", () => {
	it("ctrl/Cmd+S and Save while a PUT is in flight send nothing more", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		b.saveOrSaveAs()
		await b.saveInPlace()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		put.settle(answer())
		await flushPromises()
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(2)
	})

	it("ctrl/Cmd+S with Save as open submits it with the typed name and the picked customer", async () => {
		const b = await loaded(STARTER)
		b.openSaveAs()
		expect(b.saveName.value).toBe(`${STARTER_NAME} copy`)
		b.saveName.value = "Typed name"
		b.saveAsScope.value = "acme"
		const post = deferNext(api.saveLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
		const body = api.saveLibrary.mock.calls[0][0] as { name: string; customer_code: string | null }
		expect(body.name).toBe("Typed name")
		expect(body.customer_code).toBe("acme")
		// never reopened over what was typed
		expect(b.saveName.value).toBe("Typed name")
		expect(b.saveAsScope.value).toBe("acme")
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
		expect(api.updateLibrary).not.toHaveBeenCalled()
		post.settle(answer("31", "Typed name"))
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(false)
		expect(b.loadedId.value).toBe("31")
		expect(b.isDirty.value).toBe(false)
	})

	it("enter twice in the Save as name sends one copy", async () => {
		const b = await loaded(STARTER)
		b.openSaveAs()
		b.saveAsScope.value = "acme"
		const post = deferNext(api.saveLibrary)
		void b.saveAsCopy("Copy")
		void b.saveAsCopy("Copy")
		await flushPromises()
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
		post.settle(answer("31", "Copy"))
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(false)
		expect(b.loadedId.value).toBe("31")
		expect(b.loadedKind.value).toBe("saved")
		expect(b.pbName.value).toBe("Copy")
		expect(b.isDirty.value).toBe(false)
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
	})
})

describe("deleting the loaded playbook (RB-38)", () => {
	async function confirmDelete(b: Builder, id: string, name: string) {
		b.deletePlaybook({ id, name, used_by: 0 })
		const calls = ui.dialog.warning.mock.calls
		const opts = calls[calls.length - 1][0] as { onPositiveClick: () => Promise<void> }
		await opts.onPositiveClick()
		await flushPromises()
	}

	it("keeps the graph as an unsaved copy: Save opens Save as and leaving or replacing it asks", async () => {
		const b = await loaded()
		ui.message.success.mockReset()
		await confirmDelete(b, SAVED_ID, "Mine")
		expect(b.loadedId.value).toBeNull()
		expect(b.loadedKind.value).toBe("new")
		expect(b.nodes.value.map(n => n.id)).toEqual(["case", "cm"])
		expect(b.isDirty.value).toBe(true)
		const warned = ui.message.warning.mock.calls.map(c => String(c[0]))
		expect(warned.some(t => t.includes("Deleted “Mine”") && t.includes("no longer saved"))).toBe(true)
		expect(ui.message.success).not.toHaveBeenCalled()
		expect(leaveAsks()).toBe(true)
		// opening another playbook asks first
		const before = ui.dialog.warning.mock.calls.length
		await b.loadPlaybook(STARTER)
		expect(ui.dialog.warning.mock.calls.length).toBe(before + 1)
		expect(String((ui.dialog.warning.mock.calls[before][0] as { title: string }).title)).toMatch(/^Open /)
		expect(api.libraryItem).toHaveBeenCalledTimes(1)
		// Save opens Save as: nothing is PUT to the deleted row
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(true)
		expect(api.updateLibrary).not.toHaveBeenCalled()
		b.saveAsOpen.value = false
		// Clear asks before clearing
		const beforeClear = ui.dialog.warning.mock.calls.length
		b.clearAll()
		expect(ui.dialog.warning.mock.calls.length).toBe(beforeClear + 1)
		expect((ui.dialog.warning.mock.calls[beforeClear][0] as { title: string }).title).toBe("Clear the playbook?")
		expect(b.nodes.value.length).toBe(2)
	})

	it("deleting another playbook leaves the canvas clean and says Deleted", async () => {
		const b = await loaded()
		await confirmDelete(b, "99", "Other")
		expect(b.loadedId.value).toBe(SAVED_ID)
		expect(b.isDirty.value).toBe(false)
		expect(successTexts()).toContain("Deleted “Other”")
	})

	it("a PUT of the same playbook answering after its delete never re-adopts it", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		await confirmDelete(b, SAVED_ID, "Mine")
		put.settle(answer())
		await flushPromises()
		expect(b.loadedId.value).toBeNull()
		expect(b.loadedKind.value).toBe("new")
		expect(b.isDirty.value).toBe(true)
	})
})

describe("identity edited or stored differently during a save (RB-38)", () => {
	it("keeps a description, tags and customer edited while the PUT was in flight, and reads unsaved", async () => {
		const b = await loaded()
		auth.isAdmin = true
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		b.pbDescription.value = "Typed meanwhile"
		b.pbTags.value = ["edited"]
		b.pbScope.value = "beta"
		put.settle(answer())
		await flushPromises()
		const sent = api.updateLibrary.mock.calls[0][1] as { description?: string; tags: string[]; customer_code: string | null }
		expect(sent.description).toBeUndefined()
		expect(sent.tags).toEqual([])
		expect(sent.customer_code).toBe("acme")
		expect(b.pbDescription.value).toBe("Typed meanwhile")
		expect(b.pbTags.value).toEqual(["edited"])
		expect(b.pbScope.value).toBe("beta")
		expect(b.isDirty.value).toBe(true)
		// undoing them reads clean again: the baseline is what was stored
		b.pbDescription.value = ""
		b.pbTags.value = []
		b.pbScope.value = "acme"
		await nextTick()
		expect(b.isDirty.value).toBe(false)
	})

	it("adopts a description and tags the server stored differently when they weren't edited", async () => {
		const b = await loaded()
		const stored = answer()
		stored.data.playbook.description = "Stored description"
		stored.data.playbook.tags = ["normalized"]
		api.updateLibrary.mockResolvedValue(stored)
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.pbDescription.value).toBe("Stored description")
		expect(b.pbTags.value).toEqual(["normalized"])
		expect(b.isDirty.value).toBe(false)
	})
})

describe("another canvas during a save (RB-38)", () => {
	it("a run opened during the save stays: the answer never lands on it", async () => {
		const b = await loaded()
		api.runStatus.mockImplementation(async (rid: string) => ({ data: runOf(rid) }))
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		await b.openRun("r9")
		await flushPromises()
		await nextTick()
		expect(b.loadedKind.value).toBe("run")
		put.settle(answer(SAVED_ID, "Mine (stored)"))
		await flushPromises()
		expect(b.loadedKind.value).toBe("run")
		expect(b.loadedId.value).toBeNull()
		expect(b.pbName.value).not.toBe("Mine (stored)")
		expect(b.isDirty.value).toBe(false)
		expect(successTexts()).toContain("Saved “Mine (stored)”")
	})

	it("edit as new during the save stays a new, untitled playbook", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		b.editAsNewPlaybook()
		await flushPromises()
		await nextTick()
		put.settle(answer())
		await flushPromises()
		expect(b.loadedKind.value).toBe("new")
		expect(b.loadedId.value).toBeNull()
		expect(b.pbName.value).toBe("")
		expect(b.nodes.value.map(n => n.id)).toEqual(["case", "cm"])
		expect(b.isDirty.value).toBe(false)
		expect(successTexts()).toContain("Saved “Mine”")
		// a Save of it is a Save as, never a PUT over the playbook it came from
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(true)
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
	})
})

describe("after deleting the loaded playbook (RB-38)", () => {
	async function confirmDelete(b: Builder, id: string, name: string) {
		b.deletePlaybook({ id, name, used_by: 0 })
		const calls = ui.dialog.warning.mock.calls
		const opts = calls[calls.length - 1][0] as { onPositiveClick: () => Promise<void> }
		await opts.onPositiveClick()
		await flushPromises()
	}
	function unloadPrevented(): boolean {
		const e = new Event("beforeunload", { cancelable: true })
		window.dispatchEvent(e)
		return e.defaultPrevented
	}

	it("guards the page unload, forgets the deleted row's metadata, and Save as offers its own name; saving it clears it", async () => {
		const b = await loaded()
		expect(b.pbCreatedBy.value).toBe("ana")
		await confirmDelete(b, SAVED_ID, "Mine")
		expect(b.pbCreatedBy.value).toBeNull()
		expect(b.pbUpdatedAt.value).toBeNull()
		expect(unloadPrevented()).toBe(true)
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(true)
		expect(b.saveName.value).toBe("Mine")
		b.saveAsScope.value = "acme"
		await b.saveAsCopy(b.saveName.value)
		await flushPromises()
		expect(b.loadedId.value).toBe("31")
		expect(b.loadedKind.value).toBe("saved")
		expect(b.isDirty.value).toBe(false)
		expect(unloadPrevented()).toBe(false)
		// a later Save as of the saved playbook is a copy again
		b.openSaveAs()
		expect(b.saveName.value).toBe(`${b.pbName.value} copy`)
	})

	it("an emptied detached canvas has nothing to keep: it reads clean", async () => {
		const b = await loaded()
		await confirmDelete(b, SAVED_ID, "Mine")
		expect(b.isDirty.value).toBe(true)
		b.nodes.value = []
		b.edges.value = []
		await nextTick()
		expect(b.isDirty.value).toBe(false)
		expect(leaveAsks()).toBe(false)
		expect(unloadPrevented()).toBe(false)
	})

	it("deleting the loaded playbook from an empty canvas says Deleted and leaves a clean, unattached canvas", async () => {
		const b = await loaded()
		b.nodes.value = []
		b.edges.value = []
		await nextTick()
		expect(b.isDirty.value).toBe(true)
		ui.message.warning.mockClear()
		await confirmDelete(b, SAVED_ID, "Mine")
		expect(b.loadedId.value).toBeNull()
		expect(b.isDirty.value).toBe(false)
		expect(successTexts()).toContain("Deleted “Mine”")
		expect(ui.message.warning.mock.calls.some(c => String(c[0]).includes("no longer saved"))).toBe(false)
	})

	it("a PUT that reached the playbook before its delete says so, never a plain Saved", async () => {
		const b = await loaded()
		const put = deferNext(api.updateLibrary)
		b.saveOrSaveAs()
		await flushPromises()
		await confirmDelete(b, SAVED_ID, "Mine")
		ui.message.success.mockClear()
		put.settle(answer())
		await flushPromises()
		expect(successTexts()).not.toContain("Saved “Mine”")
		const warned = ui.message.warning.mock.calls.map(c => String(c[0]))
		expect(warned.some(t => t.includes("Saved “Mine” before it was deleted"))).toBe(true)
		expect(b.loadedId.value).toBeNull()
		expect(b.isDirty.value).toBe(true)
	})

	it("closes the left-out-blocks warning and says those blocks are gone with the deleted playbook", async () => {
		const destroy = vi.fn()
		ui.message.warning.mockImplementation(() => ({ destroy }))
		const pb = saved()
		pb.graph.nodes.push({ id: "gone", type: "gone_type", position: { x: 300, y: 300 }, inputs: {} })
		api.libraryItem.mockImplementation(async () => ({ data: { success: true, playbook: pb } }))
		const b = await loaded()
		expect(ui.message.warning.mock.calls.some(c => String(c[0]).includes("gone_type") || String(c[0]).toLowerCase().includes("left out"))).toBe(true)
		destroy.mockClear()
		await confirmDelete(b, SAVED_ID, "Mine")
		expect(destroy).toHaveBeenCalled()
		const warned = ui.message.warning.mock.calls.map(c => String(c[0]))
		expect(warned.some(t => t.includes("Deleted “Mine”") && t.includes("The block left out when it was opened is gone with it."))).toBe(true)
		// Save opens Save as, never the RB-15 "Save without them?" confirmation
		const before = ui.dialog.warning.mock.calls.length
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.saveAsOpen.value).toBe(true)
		expect(ui.dialog.warning.mock.calls.length).toBe(before)
	})
})
