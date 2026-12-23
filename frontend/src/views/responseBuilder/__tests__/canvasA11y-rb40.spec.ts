/**
 * RB-40 through the builder itself: every canvas connection carries an accessible name from its blocks' visible names
 * (Start/End for the terminals, never an id) and, when it can be focused, the builder's own key description in place of
 * Vue Flow's; every block carries its name and the builder's block keys. Writing the canvas back never sends the new
 * fields, and an unchanged read hands Vue Flow the same objects.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { FlowNode } from "../useBuilder"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { VueFlow } from "@vue-flow/core"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { CANVAS_BLOCK_KEYS, CANVAS_BLOCK_KEYS_ID, CANVAS_EDGE_KEYS, CANVAS_EDGE_KEYS_ID, CANVAS_TERMINAL_KEYS, CANVAS_TERMINAL_KEYS_ID, SHORTCUTS } from "@/components/responseBuilder/shortcuts"
import { resetCatalog } from "@/components/responseBuilder/useCatalog"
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
	alertContext: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] as string[] } })
}))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({
		options: { value: [] },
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
		useRouter: () => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}), back: vi.fn() }),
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
	// a laptop: below the 1280px dock width, so both panes are rails that open over the canvas
	vi.stubGlobal("innerWidth", 1167)
})
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null

async function makeBuilder(): Promise<Builder> {
	const holder: { b: Builder | null } = { b: null }
	const Host = defineComponent({
		setup() {
			holder.b = createBuilder({ bodyRef: ref(null) })
			return () => h("div", { class: "rb-body" })
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("no builder")
	return holder.b
}

function block(id: string, x: number, y = 40): FlowNode {
	const def = nodeTypesD13().node_types.find(t => t.type === "virustotal_ioc")
	if (!def) throw new Error("no virustotal_ioc type in the fixture")
	return {
		id,
		type: "playbook",
		position: { x, y },
		data: { def, bindings: { ioc: { entity: "ip" } }, result: { node_id: id, node_type: def.type, status: "ok", summary: "Looked up" }, params: {}, foreach: null, name: `${id}_1`, nameCustom: false }
	}
}

beforeEach(() => {
	resetCatalog()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	resetCatalog()
})

function chain(b: Builder) {
	b.nodes.value = [block("a", 0, 40), block("b", 0, 300), block("c", 400, 40)]
	b.nodes.value[0].data.name = "Isolate host"
	b.nodes.value[1].data.name = "Notify SOC"
	b.edges.value = [
		{ id: "e-ab", source: "a", target: "b" },
		{ id: "e-ac", source: "a", target: "c", branch: "true" }
	]
}

describe("canvas connections and blocks are named for a screen reader (RB-40)", () => {
	it("real edges are named from the block names and described by the builder's edge keys", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		const ab = b.flowEdges.value.find(e => e.id === "e-ab")
		const ac = b.flowEdges.value.find(e => e.id === "e-ac")
		expect(ab?.ariaLabel).toBe("Connection from Isolate host to Notify SOC")
		expect(ab?.domAttributes?.["aria-describedby"]).toBe(CANVAS_EDGE_KEYS_ID)
		expect(ac?.ariaLabel).toBe("Connection from Isolate host to c_1, True branch")
		for (const e of b.flowEdges.value) expect(e.ariaLabel).not.toMatch(/\bEdge from\b/)
	})

	it("the spine is named from Start / to End and carries no key description", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		const spine = b.flowEdges.value.filter(e => e.id.startsWith("spine:"))
		expect(spine.length).toBeGreaterThan(0)
		expect(spine.find(e => e.source === b.START_ID)?.ariaLabel).toBe("Connection from Start to Isolate host")
		expect(spine.find(e => e.source === "b")?.ariaLabel).toBe("Connection from Notify SOC to End")
		for (const e of spine) expect(e.domAttributes?.["aria-describedby"]).toBeUndefined()
	})

	it("renaming a block renames its connections", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.nodes.value = b.nodes.value.map(n => (n.id === "b" ? { ...n, data: { ...n.data, name: "Page on-call" } } : n))
		await flushPromises()
		expect(b.flowEdges.value.find(e => e.id === "e-ab")?.ariaLabel).toBe("Connection from Isolate host to Page on-call")
	})

	it("blocks carry their name and the builder's block keys; the terminals read Start and End", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		const byId = new Map(b.flowNodes.value.map(n => [n.id, n]))
		expect(byId.get("a")?.ariaLabel).toBe("Isolate host")
		expect(byId.get("a")?.domAttributes?.["aria-describedby"]).toBe(CANVAS_BLOCK_KEYS_ID)
		expect(byId.get(b.START_ID)?.ariaLabel).toBe("Start")
		expect(byId.get(b.END_ID)?.ariaLabel).toBe("End")
		// Start and End can be neither configured nor removed: their own description names only the arrow keys
		expect(byId.get(b.START_ID)?.domAttributes?.["aria-describedby"]).toBe(CANVAS_TERMINAL_KEYS_ID)
		expect(byId.get(b.END_ID)?.domAttributes?.["aria-describedby"]).toBe(CANVAS_TERMINAL_KEYS_ID)
	})

	it("an unchanged read hands back the same objects once Vue Flow wrote them back", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.flowEdges.value = [...b.flowEdges.value]
		b.flowNodes.value = [...b.flowNodes.value]
		await flushPromises()
		const first = b.flowEdges.value.find(e => e.id === "e-ab")
		const firstNode = b.flowNodes.value.find(n => n.id === "a")
		expect(b.flowEdges.value.find(e => e.id === "e-ab")).toBe(first)
		expect(b.flowNodes.value.find(n => n.id === "a")).toBe(firstNode)
		// written back into the model, the fields are already there, so withA11y copies nothing
		expect(b.edges.value.find(e => e.id === "e-ab")).toBe(first)
	})

	it("writing the canvas back never sends the new fields to validate or a launch", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.flowEdges.value = [...b.flowEdges.value]
		b.flowNodes.value = [...b.flowNodes.value]
		await b.validateNow()
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(true)
		const sent = [api.validateGraph.mock.calls.at(-1)?.[0], ...api.run.mock.calls.map(c => c[0].graph)]
		expect(api.run).toHaveBeenCalledTimes(1)
		for (const g of sent) {
			const text = JSON.stringify(g)
			expect(text).not.toContain("ariaLabel")
			expect(text).not.toContain("domAttributes")
			expect(text).not.toContain(CANVAS_EDGE_KEYS_ID)
			expect(g.edges).toEqual([
				{ source: "a", target: "b", branch: null },
				{ source: "a", target: "c", branch: "true" }
			])
		}
	})
})

describe("the builder's own key descriptions on the canvas (RB-40)", () => {
	const vue = readFileSync(join(__dirname, "../ResponseBuilder.vue"), "utf-8").replace(/\r\n/g, "\n")

	it("renders both hidden descriptions under their ids, and keeps Vue Flow's keyboard handling on", () => {
		expect(vue).toContain(`<div :id="CANVAS_BLOCK_KEYS_ID" hidden data-testid="rb-canvas-block-keys">{{ CANVAS_BLOCK_KEYS }}</div>`)
		expect(vue).toContain(`<div :id="CANVAS_EDGE_KEYS_ID" hidden data-testid="rb-canvas-edge-keys">{{ CANVAS_EDGE_KEYS }}</div>`)
		expect(vue).toContain(`<div :id="CANVAS_TERMINAL_KEYS_ID" hidden data-testid="rb-canvas-terminal-keys">{{ CANVAS_TERMINAL_KEYS }}</div>`)
		expect(vue).not.toContain("disable-keyboard-a11y")
		expect(vue.match(/rb-canvas--empty/g)).toHaveLength(3)
	})

	it("describes the keys the builder really takes", () => {
		const nav = SHORTCUTS.find(s => s.id === "nav")
		const enter = SHORTCUTS.find(s => s.id === "enter-config")
		expect(nav?.label).toMatch(/run order/)
		expect(enter?.keys).toEqual(["Enter"])
		expect(CANVAS_BLOCK_KEYS).toMatch(/Arrow keys/)
		expect(CANVAS_BLOCK_KEYS).toMatch(/run order/)
		expect(CANVAS_BLOCK_KEYS).toMatch(/Enter configures/)
		expect(CANVAS_EDGE_KEYS).toMatch(/Backspace then removes it/)
		expect(CANVAS_EDGE_KEYS).not.toMatch(/Delete (or|removes)/)
		expect(CANVAS_TERMINAL_KEYS).toMatch(/Arrow keys/)
		expect(CANVAS_TERMINAL_KEYS).not.toMatch(/Enter|Delete|Backspace/)
	})
})

describe("the rendered canvas says the builder's names and keys, not Vue Flow's (RB-40)", () => {
	it("a rendered edge and node carry the builder's aria-label and aria-describedby", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		// the builder's own node and edge components aren't registered here: the default ones carry the same attributes
		const nodes = b.flowNodes.value.map(n => ({ ...n, type: "default" }))
		const edges = b.flowEdges.value.map(e => ({ ...e, type: "default" }))
		const Canvas = defineComponent({
			setup: () => () => h("div", { style: "width: 800px; height: 600px" }, [h(VueFlow as unknown as string, { nodes, edges })])
		})
		const canvas = mount(Canvas, { attachTo: document.body })
		try {
			await flushPromises()
			const edge = canvas.find(".vue-flow__edge[data-id=e-ac]")
			expect(edge.exists()).toBe(true)
			expect(edge.attributes("aria-label")).toBe("Connection from Isolate host to c_1, True branch")
			expect(edge.attributes("aria-describedby")).toBe(CANVAS_EDGE_KEYS_ID)
			const node = canvas.find(".vue-flow__node[data-id=a]")
			expect(node.attributes("aria-label")).toBe("Isolate host")
			expect(node.attributes("aria-describedby")).toBe(CANVAS_BLOCK_KEYS_ID)
			const start = canvas.find(`.vue-flow__node[data-id="${b.START_ID}"]`)
			expect(start.attributes("aria-label")).toBe("Start")
			expect(start.attributes("aria-describedby")).toBe(CANVAS_TERMINAL_KEYS_ID)
			for (const el of canvas.findAll(".vue-flow__node, .vue-flow__edge")) {
				expect(el.attributes("aria-describedby") ?? "").not.toMatch(/vue-flow__(node|edge)-desc/)
			}
		} finally {
			canvas.unmount()
		}
	})
})

describe("enter on Start or End configures nothing (RB-40)", () => {
	it("never opens the configuration of a block selected earlier", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.selectedId.value = "b"
		const reveal = vi.spyOn(b.ws, "reveal")
		const anchor = document.createElement("div")
		anchor.className = "vue-flow__node"
		anchor.setAttribute("data-id", b.START_ID)
		anchor.tabIndex = 0
		document.body.appendChild(anchor)
		try {
			anchor.focus()
			anchor.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }))
			await flushPromises()
			expect(reveal).not.toHaveBeenCalled()
			expect(b.selectedId.value).toBe("b")
			// the control: Enter on a block's own element configures it (Build: the right pane's Block tab)
			b.inspectorTab.value = "playbook"
			anchor.setAttribute("data-id", "a")
			anchor.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }))
			await flushPromises()
			expect(reveal).toHaveBeenCalledTimes(1)
			expect(reveal).toHaveBeenCalledWith("right")
			expect(b.selectedId.value).toBe("a")
			expect(b.mode.value).toBe("build")
			expect(b.inspectorTab.value).toBe("block")
		} finally {
			anchor.remove()
			reveal.mockRestore()
		}
	})

	it("in Run, Enter on Start or End opens nothing either; on a block it opens that block's results, never its settings", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.setMode("run")
		b.selectedId.value = "b"
		b.dataTab.value = "logs"
		b.inspectorTab.value = "playbook"
		const configured = b.configureRequest.value
		const reveal = vi.spyOn(b.ws, "reveal")
		const anchor = document.createElement("div")
		anchor.className = "vue-flow__node"
		anchor.setAttribute("data-id", b.END_ID)
		anchor.tabIndex = 0
		document.body.appendChild(anchor)
		try {
			anchor.focus()
			anchor.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }))
			await flushPromises()
			expect(reveal).not.toHaveBeenCalled()
			expect(b.selectedId.value).toBe("b")
			expect(b.dataTab.value).toBe("logs")
			anchor.setAttribute("data-id", "a")
			anchor.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }))
			await flushPromises()
			expect(reveal).toHaveBeenCalledTimes(1)
			expect(reveal).toHaveBeenCalledWith("right")
			expect(b.selectedId.value).toBe("a")
			expect(b.mode.value).toBe("run")
			expect(b.dataTab.value).toBe("results")
			expect(b.inspectorTab.value).toBe("playbook")
			expect(b.configureRequest.value).toBe(configured)
		} finally {
			anchor.remove()
			reveal.mockRestore()
		}
	})
})

describe("the critical-asset confirmation through the builder (RB-40)", () => {
	it("a host recorded with whitespace is confirmed by its bare name, sent stripped the server's way", async () => {
		const b = await makeBuilder()
		const resend = vi.fn()
		b.criticalConfirm.value = { attempt: { runId: "r1", nodeId: "q1", selfApprove: false }, host: "DC01 \n", resend }
		b.criticalTyped.value = "dc0"
		expect(b.criticalMatches.value).toBe(false)
		b.criticalTyped.value = " dc01"
		expect(b.criticalMatches.value).toBe(true)
		b.confirmCritical()
		expect(resend).toHaveBeenCalledWith("dc01")
		expect(b.criticalConfirm.value).toBeNull()
	})

	it("a host ending in a BOM needs the BOM typed, and keeps it", async () => {
		const b = await makeBuilder()
		const resend = vi.fn()
		b.criticalConfirm.value = { attempt: { runId: "r1", nodeId: "q1", selfApprove: false }, host: "dc01\uFEFF", resend }
		b.criticalTyped.value = "dc01"
		expect(b.criticalMatches.value).toBe(false)
		b.criticalTyped.value = "dc01\uFEFF "
		expect(b.criticalMatches.value).toBe(true)
		b.confirmCritical()
		expect(resend).toHaveBeenCalledWith("dc01\uFEFF")
	})
})
