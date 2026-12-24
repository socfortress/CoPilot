/**
 * D36, the builder's own wiring of R20's rules (createBuilder, not only the pure helpers): an analyst's Save of a new
 * playbook is scoped to the customer in context (never Shared); with no customer in context nothing is sent until one
 * is picked; a non-admin on a shared or another analyst's playbook gets Save as copy (no PUT); their own playbook is
 * updated in place (PUT, no new row); a delete refused with R20's 409 in_use shows its parents and changes nothing;
 * deleting a block clears the references to it; duplicating keeps the for-each; a binding picker never offers a
 * downstream block.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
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
const filter = vi.hoisted(() => ({ codes: [] as string[] }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({
		globalCustomerCodes: {
			get value() {
				return filter.codes
			}
		}
	})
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

const VT_DEF = { type: "virustotal_ioc", label: "VirusTotal", category: "enrich", risk: "read", inputs: [{ name: "ioc", label: "IOC", required: true }] }
const FMT_DEF = { type: "format", label: "Format", category: "transform", risk: "read", inputs: [{ name: "template", label: "Template", required: true }] }

function flowNode(id: string, def: Record<string, unknown>, bindings: Record<string, unknown>, foreach: unknown = null, x = 0): any {
	return { id, type: "playbook", position: { x, y: 40 }, data: { def, bindings, result: null, params: {}, foreach, name: `${id}_1`, nameCustom: false } }
}

function savedAnswer(id: string, name: string, customer: string | null, usedBy = 0) {
	return { data: { success: true, message: "ok", playbook: { id, name, description: "", tags: [], customer_code: customer, enabled: true, is_template: false, node_count: 1, created_by: "ana", updated_at: null, used_by: usedBy, graph: { nodes: [], edges: [] } } } }
}

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null

async function makeBuilder(): Promise<Builder> {
	let b: Builder | null = null
	const Host = defineComponent({
		setup() {
			b = createBuilder({ bodyRef: ref(null) })
			return () => h("div")
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	const builder = b as unknown as Builder
	builder.onPaneReady({ viewport: ref({ x: 0, y: 0, zoom: 1 }), setCenter: vi.fn(), nodes: ref([]), fitView: vi.fn(), updateNodeInternals: vi.fn(), getSelectedNodes: ref([]), removeSelectedNodes: vi.fn(), addSelectedNodes: vi.fn(), findNode: vi.fn() } as any)
	builder.nodes.value = [flowNode("vt", VT_DEF, { ioc: { entity: "ip" } })]
	return builder
}

/** Pretend a saved playbook is loaded (the identity refs adoptPlaybook sets). */
function loadedSaved(b: Builder, opts: { id: string; scope: string | null; createdBy: string }) {
	b.loadedId.value = opts.id
	b.loadedKind.value = "saved"
	b.pbName.value = "Loaded"
	b.pbScope.value = opts.scope
	b.pbStoredScope.value = opts.scope
	b.pbCreatedBy.value = opts.createdBy
}

beforeEach(() => {
	localStorage.clear()
	auth.isAdmin = false
	filter.codes = []
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe("an analyst's Save (D36)", () => {
	it("a new playbook defaults to the customer in context and POSTs it, never Shared", async () => {
		const b = await makeBuilder()
		b.customerCode.value = "acme"
		b.saveOrSaveAs()
		expect(b.saveAsOpen.value).toBe(true)
		expect(b.saveAsScope.value).toBe("acme")
		expect(b.scopeOptions.value.some(o => o.value === "")).toBe(false)
		api.saveLibrary.mockResolvedValue(savedAnswer("31", "Mine", "acme"))
		await b.saveAsCopy("Mine")
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
		expect(api.saveLibrary.mock.calls[0][0].customer_code).toBe("acme")
		expect(api.updateLibrary).not.toHaveBeenCalled()
		// the copy is now loaded and the analyst's own: the next Save is a PUT on it, no new row
		expect(b.loadedId.value).toBe("31")
		expect(b.canUpdateInPlace.value).toBe(true)
		api.updateLibrary.mockResolvedValue(savedAnswer("31", "Mine", "acme"))
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		expect(api.updateLibrary.mock.calls[0][0]).toBe("31")
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
	})

	it("without a customer in context the global filter's one customer is used", async () => {
		filter.codes = ["beta"]
		const b = await makeBuilder()
		b.openSaveAs()
		expect(b.saveAsScope.value).toBe("beta")
	})

	it("with no customer at all nothing is sent until one is picked", async () => {
		filter.codes = ["a", "b"]
		const b = await makeBuilder()
		b.openSaveAs()
		expect(b.saveAsScope.value).toBeNull()
		await b.saveAsCopy("Mine")
		expect(api.saveLibrary).not.toHaveBeenCalled()
		expect(ui.message.warning).toHaveBeenCalledWith("Pick a customer for this playbook")
	})

	it("on a shared playbook Save opens Save as copy (never a PUT R20 would refuse)", async () => {
		const b = await makeBuilder()
		loadedSaved(b, { id: "12", scope: null, createdBy: "ana" })
		b.customerCode.value = "acme"
		expect(b.canUpdateInPlace.value).toBe(false)
		b.saveOrSaveAs()
		await b.saveInPlace()
		expect(api.updateLibrary).not.toHaveBeenCalled()
		expect(b.saveAsOpen.value).toBe(true)
		expect(b.saveAsScope.value).toBe("acme")
	})

	it("on another analyst's playbook Save opens Save as copy", async () => {
		const b = await makeBuilder()
		loadedSaved(b, { id: "12", scope: "acme", createdBy: "bob" })
		b.saveOrSaveAs()
		expect(api.updateLibrary).not.toHaveBeenCalled()
		expect(b.saveAsOpen.value).toBe(true)
		// the copy keeps the playbook's customer
		expect(b.saveAsScope.value).toBe("acme")
	})

	it("on their own customer-scoped playbook Save is a PUT", async () => {
		const b = await makeBuilder()
		loadedSaved(b, { id: "12", scope: "acme", createdBy: "ana" })
		api.updateLibrary.mockResolvedValue(savedAnswer("12", "Loaded", "acme"))
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		expect(api.updateLibrary.mock.calls[0][1].customer_code).toBe("acme")
		expect(api.saveLibrary).not.toHaveBeenCalled()
	})

	it("a 403 is shown with the server's message verbatim", async () => {
		const b = await makeBuilder()
		b.customerCode.value = "acme"
		b.openSaveAs()
		const text = "Only an admin can share a playbook with every customer. Pick a customer for it."
		api.saveLibrary.mockRejectedValue(Object.assign(new Error("x"), { response: { status: 403, data: { success: false, message: text } } }))
		await b.saveAsCopy("Mine")
		expect(ui.message.error).toHaveBeenCalledWith(text)
	})
})

describe("an admin's Save (D36)", () => {
	it("is offered Shared, and an admin's copy of a shared playbook stays shared", async () => {
		auth.isAdmin = true
		const b = await makeBuilder()
		loadedSaved(b, { id: "12", scope: null, createdBy: "bob" })
		expect(b.canUpdateInPlace.value).toBe(true)
		expect(b.scopeOptions.value[0]).toEqual({ label: "Shared (all customers)", value: "" })
		b.openSaveAs()
		expect(b.saveAsScope.value).toBeNull()
		api.saveLibrary.mockResolvedValue(savedAnswer("40", "Copy", null))
		await b.saveAsCopy("Copy")
		expect(api.saveLibrary.mock.calls[0][0].customer_code).toBeNull()
	})
})

describe("deleting a playbook (D36)", () => {
	it("confirms with the name and used_by, and a 409 in_use shows its parents and deletes nothing", async () => {
		const b = await makeBuilder()
		b.deletePlaybook({ id: "12", name: "Triage", used_by: 2 })
		const opts = ui.dialog.warning.mock.calls[0][0]
		expect(opts.content).toContain("Delete “Triage”?")
		expect(opts.content).toContain("by 2 saved playbooks")
		const libraryCalls = api.library.mock.calls.length
		api.deleteLibrary.mockRejectedValue(
			Object.assign(new Error("x"), {
				response: {
					status: 409,
					data: { success: false, message: "in use", code: "in_use", parents: [{ id: "4", name: "Parent", created_by: "alice", can_edit: false }], hidden_parents: 1 }
				}
			})
		)
		await opts.onPositiveClick()
		expect(ui.dialog.error).toHaveBeenCalledTimes(1)
		expect(ui.dialog.error.mock.calls[0][0].title).toBe("Playbook in use: nothing was deleted")
		expect(ui.message.success).not.toHaveBeenCalled()
		expect(api.library.mock.calls.length).toBe(libraryCalls)
	})

	it("deleting the loaded playbook leaves nothing for Save to PUT to", async () => {
		const b = await makeBuilder()
		loadedSaved(b, { id: "12", scope: "acme", createdBy: "ana" })
		b.deletePlaybook({ id: "12", name: "Loaded", used_by: 0 })
		api.deleteLibrary.mockResolvedValue({ data: { success: true, message: "ok" } })
		await ui.dialog.warning.mock.calls[0][0].onPositiveClick()
		expect(b.loadedId.value).toBeNull()
		expect(b.loadedKind.value).toBe("new")
	})
})

describe("editing the graph (D36)", () => {
	it("deleting a block clears the references to it and says which inputs to bind again", async () => {
		const b = await makeBuilder()
		b.nodes.value = [
			flowNode("vt", VT_DEF, { ioc: { entity: "ip" } }),
			flowNode("fmt", FMT_DEF, { template: { node: "vt", path: "data" }, extra: { item: "x" } }, { node: "vt", path: "items" }, 400)
		]
		b.removeNode("vt")
		const fmt = b.nodes.value.find((n: any) => n.id === "fmt") as any
		expect(fmt.data.bindings.template).toBe("")
		expect(fmt.data.bindings.extra).toBe("")
		expect(fmt.data.foreach).toBeNull()
		expect(ui.message.info).toHaveBeenCalledTimes(1)
		expect(ui.message.info.mock.calls[0][0]).toContain("Bind again: fmt_1 · Template, fmt_1 · for each, fmt_1 · extra")
	})

	it("duplicating a block keeps its for-each and notes", async () => {
		const b = await makeBuilder()
		const loop = flowNode("fmt", FMT_DEF, { template: { item: "name" } }, { node: "vt", path: "items" }, 400)
		loop.data.notes = "loop notes"
		b.nodes.value = [flowNode("vt", VT_DEF, { ioc: { entity: "ip" } }), loop]
		b.duplicateNode("fmt")
		const copy = b.nodes.value[2] as any
		expect(copy.data.foreach).toEqual({ node: "vt", path: "items" })
		expect(copy.data.notes).toBe("loop notes")
		expect(copy.data.foreach).not.toBe(loop.data.foreach)
	})

	it("a binding picker never offers a downstream block (a cycle)", async () => {
		const b = await makeBuilder()
		b.nodes.value = [
			flowNode("vt", VT_DEF, { ioc: { entity: "ip" } }),
			flowNode("fmt", FMT_DEF, { template: { node: "vt", path: "data" } }, null, 400),
			flowNode("other", FMT_DEF, {}, null, 800)
		]
		const vt = b.nodes.value[0] as any
		const group = b.bindingOptions(vt).find((o: any) => o.key === "__nodes__") as any
		const offered = (group?.children ?? []).map((c: any) => c.value)
		expect(offered).toEqual(["__node__:other"])
		expect(b.foreachNodeOptions(vt).map(o => o.value)).toEqual(["other"])
	})

	it("lists the block an input is connected under first, then the blocks above it (#1473)", async () => {
		// The lab: a Filter added under a Netstat collection read the VirusTotal lookup, the first block ever added,
		// because "Block output" took the first block of the list.
		const b = await makeBuilder()
		b.nodes.value = [
			flowNode("vt", VT_DEF, { ioc: { entity: "hash" } }),
			flowNode("side", FMT_DEF, {}, null, 300),
			flowNode("netstat", FMT_DEF, {}, null, 600),
			flowNode("filter", FMT_DEF, {}, null, 900)
		]
		b.edges.value = [
			{ id: "e1", source: "vt", target: "netstat" },
			{ id: "e2", source: "netstat", target: "filter" }
		] as any
		const filter = b.nodes.value[3] as any
		const group = b.bindingOptions(filter).find((o: any) => o.key === "__nodes__") as any
		expect((group?.children ?? []).map((c: any) => c.value)).toEqual(["__node__:netstat", "__node__:vt", "__node__:side"])
	})
})

describe("a Save that would move a playbook its parents depend on (D36, R20's 409 in_use on a PUT)", () => {
	it("shows the parents, says nothing was saved, adopts nothing, and offers to restore the customer", async () => {
		const b = await makeBuilder()
		loadedSaved(b, { id: "12", scope: "acme", createdBy: "ana" })
		b.pbScope.value = "beta"
		api.updateLibrary.mockRejectedValue(
			Object.assign(new Error("x"), {
				response: {
					status: 409,
					data: { success: false, message: "in use", code: "in_use", parents: [{ id: "4", name: "Parent", created_by: "alice", can_edit: false }], hidden_parents: 2 }
				}
			})
		)
		b.saveOrSaveAs()
		await flushPromises()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		expect(api.updateLibrary.mock.calls[0][1].customer_code).toBe("beta")
		expect(api.saveLibrary).not.toHaveBeenCalled()
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(ui.message.success).not.toHaveBeenCalled()
		expect(ui.dialog.error).toHaveBeenCalledTimes(1)
		const opts = ui.dialog.error.mock.calls[0][0]
		expect(opts.title).toBe("Playbook in use: nothing was saved")
		expect(opts.negativeText).toBe("Restore customer")
		// the dialog's body is InUseNotice for a move, naming the customer the playbook keeps
		const vnode = opts.content()
		expect(vnode.props).toMatchObject({ message: "in use", hidden: 2, action: "move", storedScope: "acme" })
		expect(vnode.props.parents).toEqual([{ id: "4", name: "Parent", created_by: "alice", can_edit: false }])
		// nothing adopted: the stored identity is unchanged, the refused pick still in Settings
		expect(b.loadedId.value).toBe("12")
		expect(b.pbStoredScope.value).toBe("acme")
		expect(b.pbScope.value).toBe("beta")
		opts.onNegativeClick()
		expect(b.pbScope.value).toBe("acme")
	})
})

describe("used_by, delete rights, Settings' scope and loops (D36)", () => {
	it("keeps the server's used_by from a save answer", async () => {
		const b = await makeBuilder()
		loadedSaved(b, { id: "12", scope: "acme", createdBy: "ana" })
		api.updateLibrary.mockResolvedValue(savedAnswer("12", "Loaded", "acme", 3))
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.pbUsedBy.value).toBe(3)
	})

	it("only the creator or an admin may delete", async () => {
		const b = await makeBuilder()
		expect(b.canDeletePlaybook({ created_by: "ana" })).toBe(true)
		expect(b.canDeletePlaybook({ created_by: "bob" })).toBe(false)
		auth.isAdmin = true
		const admin = await makeBuilder()
		expect(admin.canDeletePlaybook({ created_by: "bob" })).toBe(true)
	})

	it("an unsaved canvas's default scope is the customer in context, what Save as opens on", async () => {
		const b = await makeBuilder()
		b.customerCode.value = "acme"
		expect(b.defaultSaveScope.value).toBe("acme")
		b.openSaveAs()
		expect(b.saveAsScope.value).toBe("acme")
	})

	it("an admin's explicit Shared pick (\"\") opens Save as on Shared, even with a customer in context", async () => {
		auth.isAdmin = true
		const b = await makeBuilder()
		b.customerCode.value = "acme"
		b.pbScope.value = ""
		expect(b.defaultSaveScope.value).toBeNull()
		b.openSaveAs()
		expect(b.saveAsScope.value).toBeNull()
		api.saveLibrary.mockResolvedValue(savedAnswer("50", "Shared one", null))
		await b.saveAsCopy("Shared one")
		expect(api.saveLibrary.mock.calls[0][0].customer_code).toBeNull()
	})

	it("a loop already set on a block now downstream stays listed, flagged and not pickable", async () => {
		const b = await makeBuilder()
		b.nodes.value = [
			flowNode("vt", VT_DEF, { ioc: { entity: "ip" } }, { node: "fmt", path: "items" }),
			flowNode("fmt", FMT_DEF, { template: { node: "vt", path: "data" } }, null, 400)
		]
		const opts = b.foreachNodeOptions(b.nodes.value[0] as any)
		expect(opts).toEqual([{ label: "Output of fmt_1 (creates a loop: pick another)", value: "fmt", disabled: true }])
	})
})
