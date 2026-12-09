/**
 * DataPanel (D07, acceptance 5): Block results shows an empty state until a block is selected, then that
 * block's ResultViewer; Maximize asks the workspace to overlay the pane on the canvas.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../ResultViewer.vue", () => ({
	default: defineComponent({ name: "ResultViewer", props: { result: Object, nodeId: String, label: String }, setup: () => () => h("div", { class: "rv-stub" }, "result") })
}))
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

function stub() {
	const toggleMaximize = vi.fn()
	const selectedId = ref<string | null>(null)
	const dataTab = ref<"results" | "logs" | "debugger">("results")
	const dataPinnedId = ref<string | null>(null)
	return {
		ctx: {
			nodes: ref([okNode()]),
			selectedId,
			runOrderIds: ref(["a"]),
			nodeLabels: ref({}),
			ws: { toggleMaximize, canMaximize: ref(true), maximized: ref(false) },
			dataTab,
			dataPinnedId
		},
		selectedId,
		dataTab,
		dataPinnedId,
		toggleMaximize
	}
}

function render(ctx: Record<string, unknown>) {
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } } })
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

	it("mounts DebuggerPanel variant='logs' on the Logs tab and the Debugger on the Debugger tab", async () => {
		const { ctx, dataTab } = stub()
		dataTab.value = "logs"
		const w = render(ctx)
		const logs = w.find(".dbg-stub")
		expect(logs.exists()).toBe(true)
		expect(logs.attributes("data-variant")).toBe("logs")
		dataTab.value = "debugger"
		await flushPromises()
		const dbg = w.find(".dbg-stub")
		expect(dbg.exists()).toBe(true)
		expect(dbg.attributes("data-variant")).toBe("debugger")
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
