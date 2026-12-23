/**
 * DataPanel, the editor's right pane. In Run (D07, acceptance 5): the Block tab shows an empty state until a block
 * is selected, then that block's header (tile, name, "App · action", status tag) over its ResultViewer, whose row of
 * views ends with the block's own Log; a block with no result yet shows what it will receive (BlockPreRun); the Run log
 * tab is the whole run's log; the pane's tab row ends with the block's ◀ ▶ and pin, Maximize and the fold control.
 * In Build it is the inspector: the selected block's settings (BlockConfig) on the Block tab, the playbook's own
 * (PlaybookTab) on the Playbook tab.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
// The viewer's stand-in: its row of views (its own Summary, then the host's extra tabs), the view on screen as the host
// keeps it (v-model:tab), and the host's slot for the extra view.
vi.mock("../ResultViewer.vue", () => ({
	default: defineComponent({
		name: "ResultViewer",
		props: {
			result: Object,
			nodeId: String,
			label: String,
			tab: String,
			extraTabs: { type: Array, default: () => [] },
			pane: Boolean,
			ranAs: String,
			untrusted: Boolean
		},
		emits: ["update:tab"],
		setup: (props, { slots, emit }) => () => {
			const keys = ["summary", ...(props.extraTabs as { key: string }[]).map(t => t.key)]
			return h("div", { class: "rv-stub", "data-tab": props.tab, "data-pane": String(props.pane), "data-ran-as": props.ranAs, "data-untrusted": String(props.untrusted) }, [
				...keys.map(k =>
					h("button", { "data-testid": `data-block-tab-${k}`, "aria-selected": String(props.tab === k), onClick: () => emit("update:tab", k) }, k)
				),
				props.tab === "log" ? slots.log?.() : "result"
			])
		}
	})
}))
vi.mock("../BlockConfig.vue", () => ({ default: defineComponent({ name: "BlockConfig", setup: () => () => h("div", { class: "cfg-stub" }, "block settings") }) }))
vi.mock("../PlaybookTab.vue", () => ({ default: defineComponent({ name: "PlaybookTab", setup: () => () => h("div", { class: "pbtab-stub" }, "playbook settings") }) }))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({
		name: "DebuggerPanel",
		props: { variant: { type: String, default: "debugger" } },
		setup: props => () => h("div", { class: "dbg-stub", "data-variant": props.variant }, "debugger")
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
afterAll(() => vi.unstubAllGlobals())

function okNode() {
	return { id: "a", data: { def: { label: "VirusTotal lookup" }, result: { status: "ok", summary: "", data: {} } } }
}

function stub(startIn: "build" | "run" = "run") {
	const toggleMaximize = vi.fn()
	const nodes = ref([okNode()])
	const selectedId = ref<string | null>(null)
	const dataTab = ref<"results" | "logs" | "debugger">("results")
	const dataPinnedId = ref<string | null>(null)
	const mode = ref<"build" | "run">(startIn)
	const inspectorTab = ref<"block" | "playbook">("block")
	const setMode = vi.fn((m: "build" | "run") => {
		mode.value = m
	})
	return {
		ctx: {
			nodes,
			selectedId,
			// a real block only, as the builder's selectedNode: never the Start or End anchor
			selectedNode: computed(() => nodes.value.find(n => n.id === selectedId.value) ?? null),
			runOrderIds: ref(["a"]),
			nodeLabels: ref({}),
			ws: { toggleMaximize, canMaximize: ref(true), maximized: ref(false) },
			dataTab,
			dataPinnedId,
			mode,
			setMode,
			inspectorTab
		},
		selectedId,
		dataTab,
		dataPinnedId,
		mode,
		setMode,
		inspectorTab,
		toggleMaximize
	}
}

function render(ctx: Record<string, unknown>) {
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } } })
}

/** Whether a tab's pane is the one shown (the panes are kept mounted, the other hidden). */
function paneShown(w: ReturnType<typeof render>, label: string) {
	return (w.get(`[role=tabpanel][aria-label="${label}"]`).element as HTMLElement).style.display !== "none"
}

describe("dataPanel", () => {
	it("shows an empty state until a block is selected, then its ResultViewer", async () => {
		const { ctx, selectedId } = stub()
		const w = render(ctx)
		expect(w.text()).toContain("Select a block to see its results")
		expect(w.find(".rv-stub").exists()).toBe(false)
		selectedId.value = "a"
		await flushPromises()
		expect(w.find(".rv-stub").exists()).toBe(true)
		expect(w.text()).toContain("VirusTotal lookup")
		w.unmount()
	})

	it("mounts DebuggerPanel variant='logs' as the block's Log and variant='runlog' on the Run log tab", async () => {
		const { ctx, dataTab, selectedId } = stub()
		dataTab.value = "logs"
		selectedId.value = "a"
		const w = render(ctx)
		// the block's own log sits in the Block tab, as the last of the block's views (the viewer's `log` slot)
		const block = w.get("[role=tabpanel][aria-label=\"Block\"]")
		expect(paneShown(w, "Block")).toBe(true)
		expect(paneShown(w, "Run log")).toBe(false)
		const logs = block.findAll(".dbg-stub")
		expect(logs).toHaveLength(1)
		expect(logs[0].attributes("data-variant")).toBe("logs")
		expect(w.get("[data-test=data-tab-results]").attributes("aria-selected")).toBe("true")
		dataTab.value = "debugger"
		await flushPromises()
		expect(paneShown(w, "Block")).toBe(false)
		expect(paneShown(w, "Run log")).toBe(true)
		const runlog = w.get("[role=tabpanel][aria-label=\"Run log\"]").findAll(".dbg-stub")
		expect(runlog).toHaveLength(1)
		expect(runlog[0].attributes("data-variant")).toBe("runlog")
		expect(w.get("[data-test=data-tab-debugger]").attributes("aria-selected")).toBe("true")
		// the old all-in-one Debugger is never mounted here
		expect(w.findAll(".dbg-stub").some(d => d.attributes("data-variant") === "debugger")).toBe(false)
		w.unmount()
	})

	it("the tabs are Block | Run log, and a click opens that tab (dataTab)", async () => {
		const { ctx, dataTab } = stub()
		const w = render(ctx)
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["Block", "Run log"])
		await w.get("[data-test=data-tab-debugger]").trigger("click")
		expect(dataTab.value).toBe("debugger")
		expect(paneShown(w, "Run log")).toBe(true)
		await w.get("[data-test=data-tab-results]").trigger("click")
		expect(dataTab.value).toBe("results")
		expect(paneShown(w, "Block")).toBe(true)
		w.unmount()
	})

	it("the block's row of views ends with Log: it moves between the block's result and its own log (dataTab)", async () => {
		const { ctx, dataTab, selectedId } = stub()
		selectedId.value = "a"
		const w = render(ctx)
		// the viewer fills the pane (no card, no header of its own) and is handed the Log as an extra view
		expect(w.get(".rv-stub").attributes("data-pane")).toBe("true")
		expect(w.get("[data-testid=data-block-tab-summary]").attributes("aria-selected")).toBe("true")
		const blockLog = () => w.find("[role=tabpanel][aria-label=\"Block\"] .dbg-stub")
		expect(blockLog().exists()).toBe(false)
		await w.get("[data-testid=data-block-tab-log]").trigger("click")
		expect(dataTab.value).toBe("logs")
		expect(w.get(".rv-stub").attributes("data-tab")).toBe("log")
		expect(w.get("[role=tabpanel][aria-label=\"Block\"] .dbg-stub").attributes("data-variant")).toBe("logs")
		await w.get("[data-testid=data-block-tab-summary]").trigger("click")
		expect(dataTab.value).toBe("results")
		expect(w.get(".rv-stub").attributes("data-tab")).toBe("summary")
		expect(blockLog().exists()).toBe(false)
		// "View logs" from anywhere (dataTab) opens the block's Log; "View results" leaves it
		dataTab.value = "logs"
		await flushPromises()
		expect(w.get(".rv-stub").attributes("data-tab")).toBe("log")
		dataTab.value = "results"
		await flushPromises()
		expect(w.get(".rv-stub").attributes("data-tab")).toBe("summary")
		w.unmount()
	})

	it("the block's view starts over on Summary for another block", async () => {
		const { ctx, selectedId } = stub()
		ctx.nodes.value = [okNode(), { ...okNode(), id: "b" }]
		selectedId.value = "a"
		const w = render(ctx)
		w.findComponent({ name: "ResultViewer" }).vm.$emit("update:tab", "json")
		await flushPromises()
		expect(w.get(".rv-stub").attributes("data-tab")).toBe("json")
		selectedId.value = "b"
		await flushPromises()
		expect(w.get(".rv-stub").attributes("data-tab")).toBe("summary")
		w.unmount()
	})

	it("asks the workspace to maximize when Maximize is clicked", async () => {
		const { ctx, toggleMaximize } = stub()
		const w = render(ctx)
		const max = w.find("button[title=\"Maximize over the canvas\"]")
		expect(max.exists()).toBe(true)
		await max.trigger("click")
		expect(toggleMaximize).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	// Folding the Data pane to its rail unmounts it; its tab and pin live in the builder context, so a
	// re-mount (unfold) must keep them (the active tab and the pinned block are not reset).
	it("keeps the active tab and pinned block across an unmount/remount (rail fold)", async () => {
		const { ctx, dataTab, dataPinnedId, selectedId } = stub()
		const first = render(ctx)
		selectedId.value = "a"
		await flushPromises()
		await first.find("button[title=\"Pin this block\"]").trigger("click")
		expect(dataPinnedId.value).toBe("a")
		dataTab.value = "logs"
		first.unmount() // the pane folds to its rail
		// remount with the SAME context, as unfolding does
		const second = render(ctx)
		expect(dataTab.value).toBe("logs")
		expect(dataPinnedId.value).toBe("a")
		// the pin control reads as pinned on the fresh mount
		expect(second.find("button[title=\"Unpin this block\"]").exists()).toBe(true)
		second.unmount()
	})
})

// DE-3: the Data pane header of a dry run's executed block reads "Would run" in the info tone, never a green "OK".
describe("dataPanel header: a dry run (DE-3)", () => {
	function withResult(result: Record<string, unknown>) {
		const { ctx, selectedId } = stub()
		ctx.nodes.value = [{ id: "a", data: { def: { label: "VirusTotal lookup" }, result: result as never } }]
		selectedId.value = "a"
		return ctx
	}

	it("a dry-run ok block reads 'Would run' with the info tone", async () => {
		const w = render(withResult({ status: "ok", summary: "Dry run — would execute", data: { dry_run: true } }))
		await flushPromises()
		const s = w.find(".rb-data-status")
		expect(s.text()).toBe("Would run")
		expect(s.classes()).toContain("tone-info")
		expect(s.classes()).not.toContain("st-ok")
		w.unmount()
	})

	it("a would-be-refused block reads 'Would be refused' (warning); a live ok block still reads 'OK'", async () => {
		const refused = render(withResult({ status: "ok", summary: "", data: { dry_run: true, would_refuse: "x" } }))
		await flushPromises()
		expect(refused.find(".rb-data-status").text()).toBe("Would be refused")
		expect(refused.find(".rb-data-status").classes()).toContain("tone-warning")
		refused.unmount()
		const live = render(withResult({ status: "ok", summary: "", data: {} }))
		await flushPromises()
		expect(live.find(".rb-data-status").text()).toBe("OK")
		expect(live.find(".rb-data-status").classes()).toContain("tone-success")
		live.unmount()
	})
})

// DE-3 review: a dry run's sub-playbook rollup carries no data, yet its Data pane header reads "Would run" too.
describe("dataPanel header: a dry run's sub-playbook block (DE-3)", () => {
	it("a dry-run rollup reads 'Would run' in the info tone; a live rollup still reads 'OK'", async () => {
		const { ctx, selectedId } = stub()
		const rollup = { node_id: "a", node_type: "subplaybook", status: "ok", summary: "2/2 inner", data: null, inner_rollup: { settled: 2, total: 2 } }
		ctx.nodes.value = [{ id: "a", data: { def: { label: "Sub-playbook" }, result: { ...rollup, dry_run_rollup: { refused: 0 } } as never } }]
		selectedId.value = "a"
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-data-status").text()).toBe("Would run")
		expect(w.find(".rb-data-status").classes()).toContain("tone-info")
		expect(w.find(".rb-data-status").classes()).not.toContain("st-ok")
		w.unmount()
		const live = stub()
		live.ctx.nodes.value = [{ id: "a", data: { def: { label: "Sub-playbook" }, result: rollup as never } }]
		live.selectedId.value = "a"
		const l = render(live.ctx)
		await flushPromises()
		expect(l.find(".rb-data-status").text()).toBe("OK")
		l.unmount()
	})
})

// DE-P1: a selected block that has no result yet says so, instead of asking to select a block
describe("dataPanel empty state of a selected block (DE-P1)", () => {
	it("reads 'No results yet' for a selected block without a result", async () => {
		const { ctx, selectedId } = stub()
		const w = render({ ...ctx, nodes: ref([{ id: "a", data: { def: { label: "VirusTotal lookup" } } }]) })
		selectedId.value = "a"
		await flushPromises()
		expect(w.find(".rv-stub").exists()).toBe(false)
		expect(w.text()).toContain(
			"No results yet. Run the playbook to see what this block returns; a dry run shows only whether each block would run, as it runs nothing."
		)
		expect(w.text()).not.toContain("dry-run the playbook to see what this block returns")
		expect(w.text()).not.toContain("Select a block to see its results")
		w.unmount()
	})
})

// Board A4 / A5: the block's own header in Run (tile, name over "App · what it runs", the status as a tag), the
// "Not run yet" state with what the block will receive, and the tools at the end of the pane's tab row.
describe("dataPanel in Run: the block's header and its two states", () => {
	const collect = (result?: Record<string, unknown>) => ({
		id: "a",
		data: {
			def: { type: "velociraptor_collect", label: "Collect artifact", category: "investigate", icon: "carbon:data-collection", inputs: [] },
			bindings: { artifact_name: "Windows.System.Pslist" },
			...(result ? { result } : {})
		}
	})

	it("heads a block that ran with its category tile, its name, 'App · action' and its status", async () => {
		const { ctx, selectedId } = stub()
		ctx.nodes.value = [collect({ status: "ok", summary: "3 rows", data: {} }) as never]
		ctx.nodeLabels.value = { a: "Collect process list" } as never
		selectedId.value = "a"
		const w = render(ctx)
		await flushPromises()
		const head = w.get(".rb-data-head")
		expect(head.classes()).toContain("rbc-ph")
		expect(head.get(".rbc-tile").classes()).toEqual(expect.arrayContaining(["rbc-tile--lg", "rbc-cat-investigate"]))
		expect(head.get(".rbc-tile .icon-stub").attributes("data-icon")).toBe("carbon:data-collection")
		expect(head.get(".rb-data-name").text()).toBe("Collect process list")
		expect(head.get("[data-test=data-sub]").text()).toBe("Velociraptor · Windows.System.Pslist")
		expect(head.get("[data-testid=rb-data-status]").text()).toBe("OK")
		expect(head.find("[data-test=data-not-run]").exists()).toBe(false)
		// a fetching block's output is untrusted: the viewer is told, and says so under the data
		expect(w.get(".rv-stub").attributes("data-untrusted")).toBe("true")
		w.unmount()
	})

	it("a block with no result reads 'Not run yet' and shows what it will receive, never the result viewer", async () => {
		const { ctx, selectedId } = stub()
		ctx.nodes.value = [collect() as never]
		selectedId.value = "a"
		const w = render(ctx)
		await flushPromises()
		expect(w.get("[data-test=data-not-run]").text()).toBe("Not run yet")
		expect(w.find("[data-testid=rb-data-status]").exists()).toBe(false)
		expect(w.find(".rv-stub").exists()).toBe(false)
		expect(w.get("[data-test=pre-lead]").text()).toContain("What this block will receive")
		// its row of views: Inputs, a Result that has nothing to show yet, and no Log while no run is open
		expect(w.get("[data-testid=data-block-tab-inputs]").attributes("aria-selected")).toBe("true")
		expect(w.get("[data-testid=data-block-tab-result]").attributes("disabled")).toBeDefined()
		expect(w.find("[data-testid=data-block-tab-log]").exists()).toBe(false)
		w.unmount()
	})

	it("once a run is open, a block that has not run yet offers its Log beside its inputs", async () => {
		const { ctx, selectedId, dataTab } = stub()
		ctx.nodes.value = [collect() as never]
		selectedId.value = "a"
		const w = render({ ...ctx, runId: ref("r1") })
		await flushPromises()
		await w.get("[data-testid=data-block-tab-log]").trigger("click")
		expect(dataTab.value).toBe("logs")
		expect(w.get("[role=tabpanel][aria-label=\"Block\"] .dbg-stub").attributes("data-variant")).toBe("logs")
		await w.get("[data-testid=data-block-tab-inputs]").trigger("click")
		expect(dataTab.value).toBe("results")
		expect(w.find("[role=tabpanel][aria-label=\"Block\"] .dbg-stub").exists()).toBe(false)
		w.unmount()
	})

	it("says who the block ran as: the run's launcher, or the approver of a change", async () => {
		const { ctx, selectedId } = stub()
		selectedId.value = "a"
		const w = render({ ...ctx, runStatus: ref({ created_by: "ana" }) })
		await flushPromises()
		expect(w.get(".rv-stub").attributes("data-ran-as")).toBe("ana")
		w.unmount()
		const change = stub()
		change.ctx.nodes.value = [
			{ id: "a", data: { def: { type: "velociraptor_quarantine", label: "Quarantine", risk: "change" }, result: { status: "ok", summary: "", data: {}, decided_by: "bob" } } } as never
		]
		change.selectedId.value = "a"
		const c = render({ ...change.ctx, runStatus: ref({ created_by: "ana" }) })
		await flushPromises()
		expect(c.get(".rv-stub").attributes("data-ran-as")).toBe("bob")
		c.unmount()
	})

	it("the block's header carries ◀ ▶ and pin; the pane's tab row keeps Maximize, on the Run log tab too", async () => {
		const { ctx, selectedId, dataTab } = stub()
		selectedId.value = "a"
		const w = render(ctx)
		const labels = (at: string) => w.get(at).findAll(".rb-data-btn").map(b => b.attributes("aria-label"))
		expect(labels(".rb-data-head")).toEqual(["Previous block (run order)", "Next block (run order)", "Pin this block"])
		expect(labels(".rb-data-modehead")).toEqual(["Maximize over the canvas"])
		dataTab.value = "debugger"
		await flushPromises()
		expect(labels(".rb-data-modehead")).toEqual(["Maximize over the canvas"])
		w.unmount()
	})

	it("with no block selected the header stays, for ◀ ▶ to start from; there is nothing to pin, and no status", () => {
		const { ctx } = stub()
		const w = render(ctx)
		const head = w.get(".rb-data-head")
		expect(head.get("[data-test=data-none]").text()).toBe("No block selected")
		expect(head.findAll(".rb-data-btn").map(b => b.attributes("aria-label"))).toEqual(["Previous block (run order)", "Next block (run order)", "Pin this block"])
		expect(head.get("button[aria-label='Pin this block']").attributes("disabled")).toBeDefined()
		expect(head.find("[data-testid=rb-data-status], [data-test=data-not-run], .rbc-tile").exists()).toBe(false)
		w.unmount()
	})

	it("close sits in the block's header only while the pane floats over the canvas (overlay or sheet)", async () => {
		const docked = stub()
		docked.selectedId.value = "a"
		const d = render(docked.ctx)
		expect(d.find("[data-test=data-close]").exists()).toBe(false)
		d.unmount()
		for (const state of ["overlay", "sheet"]) {
			const { ctx, selectedId } = stub()
			const collapse = vi.fn()
			selectedId.value = "a"
			const w = render({ ...ctx, ws: { ...ctx.ws, rightState: ref(state), collapse } })
			const close = w.get(".rb-data-head [data-test=data-close]")
			expect(close.attributes("aria-label")).toBe("Close the result")
			await close.trigger("click")
			expect(collapse).toHaveBeenCalledWith("right")
			w.unmount()
		}
	})

	it("with no block header to carry it (no block selected, the Run log, Build), the floating pane's Close ends the tab row", async () => {
		const collapse = vi.fn()
		const floatWs = (ctx: ReturnType<typeof stub>["ctx"]) => ({ ...ctx, ws: { ...ctx.ws, rightState: ref("overlay"), collapse } })
		// Run, no block selected
		const none = stub()
		const n = render(floatWs(none.ctx))
		const row = n.get(".rb-data-modehead")
		expect(row.element.lastElementChild?.getAttribute("data-test")).toBe("data-row-close")
		expect(n.get("[data-test=data-row-close]").attributes("aria-label")).toBe("Close Data")
		// the class ResizablePane gives focus to as the pane opens over the canvas
		expect(n.get("[data-test=data-row-close]").classes()).toContain("rb-float-close")
		await n.get("[data-test=data-row-close]").trigger("click")
		expect(collapse).toHaveBeenCalledWith("right")
		n.unmount()
		// Run, a block selected: the header's Close is the one; on the Run log tab it moves to the tab row
		const sel = stub()
		sel.selectedId.value = "a"
		const s2 = render(floatWs(sel.ctx))
		expect(s2.find("[data-test=data-row-close]").exists()).toBe(false)
		expect(s2.findAll(".rb-float-close")).toHaveLength(1)
		sel.dataTab.value = "debugger"
		await flushPromises()
		expect(s2.find("[data-test=data-close]").exists()).toBe(false)
		expect(s2.find("[data-test=data-row-close]").exists()).toBe(true)
		s2.unmount()
		// Build
		const build = stub("build")
		const b = render(floatWs(build.ctx))
		expect(b.get("[data-test=data-row-close]").attributes("aria-label")).toBe("Close Settings")
		b.unmount()
		// docked: none
		const docked = render(stub().ctx)
		expect(docked.find(".rb-float-close").exists()).toBe(false)
		docked.unmount()
	})
})

// DE-9: the Data pane's header is the shared status chip: an icon and a word in the status's tone.
describe("dataPanel header: the shared status vocabulary (DE-9)", () => {
	function withResult(result: Record<string, unknown>) {
		const { ctx, selectedId } = stub()
		ctx.nodes.value = [{ id: "a", data: { def: { label: "VirusTotal lookup" }, result: result as never } }]
		selectedId.value = "a"
		return ctx
	}

	it("an awaiting-approval block reads 'Awaiting approval' in the warning tone with the lock icon", async () => {
		const w = render(withResult({ status: "awaiting_approval", summary: "", data: {} }))
		await flushPromises()
		const s = w.get("[data-testid=rb-data-status]")
		expect(s.text()).toBe("Awaiting approval")
		expect(s.classes()).toContain("tone-warning")
		expect(s.find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
		w.unmount()
	})

	it("a live OK block reads 'OK' in the success tone with an icon", async () => {
		const w = render(withResult({ status: "ok", summary: "", data: {} }))
		await flushPromises()
		const s = w.get("[data-testid=rb-data-status]")
		expect(s.text()).toBe("OK")
		expect(s.classes()).toContain("tone-success")
		expect(s.find(".icon-stub").exists()).toBe(true)
		w.unmount()
	})
})

// Build: the right pane is the inspector. The selected block's settings on the Block tab, the playbook's own on the
// Playbook tab; with nothing selected there is no block to configure, so the Playbook tab shows.
describe("dataPanel in Build: the inspector", () => {
	it("the tabs are Block | Playbook; the run's tabs, results and logs are not rendered", () => {
		const { ctx } = stub("build")
		const w = render(ctx)
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["Block", "Playbook"])
		expect(w.find("[data-test=data-tab-results]").exists()).toBe(false)
		expect(w.find("[data-test=data-tab-debugger]").exists()).toBe(false)
		expect(w.find(".dbg-stub").exists()).toBe(false)
		expect(w.find(".rv-stub").exists()).toBe(false)
		w.unmount()
	})

	it("with nothing selected the Playbook tab shows, and says no block is selected", () => {
		const { ctx } = stub("build")
		const w = render(ctx)
		expect(paneShown(w, "Playbook")).toBe(true)
		expect(paneShown(w, "Block")).toBe(false)
		expect(w.get("[data-test=inspector-tab-playbook]").attributes("aria-selected")).toBe("true")
		expect(w.get("[role=tabpanel][aria-label=\"Playbook\"]").find(".pbtab-stub").exists()).toBe(true)
		expect(w.find(".cfg-stub").exists()).toBe(false)
		expect(w.get(".rb-data-modenote").text()).toBe("no block selected")
		// the Block tab reads dimmed while there is no block to configure
		expect(w.get("[data-test=inspector-tab-block]").classes()).toContain("rb-data-modetab--off")
		expect(w.get("[data-test=inspector-tab-playbook]").classes()).not.toContain("rb-data-modetab--off")
		expect(w.get("[role=tabpanel][aria-label=\"Block\"]").text()).toContain("Select a block to configure it.")
		w.unmount()
	})

	it("selecting a block brings its settings forward: BlockConfig inside .rb-build-config", async () => {
		const { ctx, selectedId, inspectorTab } = stub("build")
		inspectorTab.value = "playbook"
		const w = render(ctx)
		selectedId.value = "a"
		await flushPromises()
		expect(inspectorTab.value).toBe("block")
		expect(paneShown(w, "Block")).toBe(true)
		expect(paneShown(w, "Playbook")).toBe(false)
		expect(w.get("[data-test=inspector-tab-block]").attributes("aria-selected")).toBe("true")
		expect(w.find(".rb-build-config .cfg-stub").exists()).toBe(true)
		expect(w.get(".rb-data-modenote").text()).toBe("")
		expect(w.get("[data-test=inspector-tab-block]").classes()).not.toContain("rb-data-modetab--off")
		expect(w.text()).not.toContain("Select a block to configure it.")
		w.unmount()
	})

	it("a click on a tab opens it (inspectorTab), the block staying selected", async () => {
		const { ctx, selectedId, inspectorTab } = stub("build")
		selectedId.value = "a"
		const w = render(ctx)
		expect(paneShown(w, "Block")).toBe(true)
		await w.get("[data-test=inspector-tab-playbook]").trigger("click")
		expect(inspectorTab.value).toBe("playbook")
		expect(paneShown(w, "Playbook")).toBe(true)
		expect(selectedId.value).toBe("a")
		await w.get("[data-test=inspector-tab-block]").trigger("click")
		expect(inspectorTab.value).toBe("block")
		expect(paneShown(w, "Block")).toBe(true)
		w.unmount()
	})

	for (const [id, hint] of [
		["__start__", "Start has no settings: the alert and the run inputs are set in Run."],
		["__end__", "End has no settings: a run's outcome is shown in Run."]
	] as const) {
		it(`${id} holds no settings: the Block tab says where they are, and 'Open Run' switches to Run`, async () => {
			const { ctx, selectedId, setMode, mode } = stub("build")
			selectedId.value = id
			const w = render(ctx)
			const note = w.get("[data-test=inspector-terminal]")
			expect(note.text()).toContain(hint)
			expect(w.find(".cfg-stub").exists()).toBe(false)
			const open = note.findAll("button").find(b => b.text().includes("Open Run"))
			if (!open) throw new Error("Open Run button not found")
			await open.trigger("click")
			expect(setMode).toHaveBeenCalledWith("run")
			expect(mode.value).toBe("run")
			w.unmount()
		})
	}

	it("switching to Run shows the block's result in place of its settings", async () => {
		const { ctx, selectedId, mode } = stub("build")
		selectedId.value = "a"
		const w = render(ctx)
		expect(w.find(".cfg-stub").exists()).toBe(true)
		mode.value = "run"
		await flushPromises()
		expect(w.find(".cfg-stub").exists()).toBe(false)
		expect(w.find(".pbtab-stub").exists()).toBe(false)
		expect(w.find(".rv-stub").exists()).toBe(true)
		w.unmount()
	})
})
