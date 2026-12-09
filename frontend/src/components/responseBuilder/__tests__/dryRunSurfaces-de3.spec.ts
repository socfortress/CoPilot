/**
 * DE-3, mounted: the surfaces that show a dry run's outcome or a block's own result read "Would run" / "Dry run
 * finished" in the info tone (warning when a block would be refused), never a green "OK" or "succeeded": the End card
 * (TerminalNode, fed by useBuilder's terminalViews) and the result viewer, a dry run's sub-playbook rollup included.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { runOutcomeText } from "../graphView"
import ResultViewer from "../ResultViewer.vue"
import { rollupResult } from "../subplaybookRuns"
import TerminalNode from "../TerminalNode.vue"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String }, setup: () => () => h("span", { class: "handle-stub" }) }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}

beforeAll(() => vi.stubGlobal("ResizeObserver", NoResize))
afterAll(() => vi.unstubAllGlobals())

type Status = PlaybookNodeRun["status"]
const row = (id: string, status: Status, data: unknown): PlaybookNodeRun => ({ node_id: id, node_type: "format", status, summary: "", data })

function endCard(status: string, dryRun: boolean, okCount: number, nodeCount: number, nodes: PlaybookNodeRun[]) {
	const outcome = runOutcomeText(status, dryRun, okCount, nodeCount, nodes)
	return mount(TerminalNode, { props: { id: "__end__", data: { kind: "end" }, view: { kind: "end", phase: "outcome", chips: [], progress: null, outcome } } })
}

describe("the End card after a dry run (DE-3)", () => {
	it("reads 'Dry run finished — N of M blocks would run' in the info tone, never 'succeeded' or green", () => {
		const w = endCard("completed", true, 2, 2, [row("a", "ok", { dry_run: true }), row("b", "ok", { dry_run: true })])
		const o = w.find(".tn-outcome")
		expect(o.text()).toBe("Dry run finished — 2 of 2 blocks would run")
		expect(o.classes()).toContain("tone-info")
		expect(o.find(".icon-stub").attributes("data-icon")).toBe("carbon:play-outline")
		expect(w.find(".tone-success").exists()).toBe(false)
		expect(w.text()).not.toContain("succeeded")
	})

	it("counts a refused block from the run's rows and says it in the warning tone, the whole sentence shown", () => {
		const nodes = [row("a", "ok", { dry_run: true }), row("b", "ok", { dry_run: true, would_refuse: "untrusted command input" }), row("c", "skipped", { dry_run: true, failure_path: true })]
		const w = endCard("completed", true, 2, 3, nodes)
		const o = w.find(".tn-outcome")
		expect(o.text()).toBe("Dry run finished — 1 of 3 blocks would run · 1 would be refused · 1 skipped (failure path)")
		expect(o.classes()).toContain("tone-warning")
	})

	it("a live run's End card is unchanged", () => {
		const w = endCard("completed", false, 2, 2, [row("a", "ok", null), row("b", "ok", null)])
		expect(w.find(".tn-outcome").text()).toBe("Run completed — 2 of 2 succeeded")
		expect(w.find(".tn-outcome").classes()).toContain("tone-success")
	})

	it("useBuilder hands the run's rows to the End card's outcome, so its refused and skipped counts are never dropped", () => {
		const src = readFileSync(resolve(__dirname, "../../../views/responseBuilder/useBuilder.ts"), "utf-8")
		expect(src).toContain("outcome: runOutcomeText(s.status, s.dry_run, s.ok_count, s.node_count, s.nodes)")
		// and a sub-playbook block's rollup is told the run is a dry run
		expect(src).toMatch(/rollupResult\(n\.id, entries, \{[^}]*dryRun: st\.dry_run === true[^}]*\}\)/)
	})
})

describe("the result viewer in a dry run (DE-3)", () => {
	async function render(result: Record<string, unknown>) {
		const w = mount(ResultViewer, { props: { result: result as never, nodeId: "n1", label: "block_1" }, attachTo: document.body })
		await flushPromises()
		return w
	}

	it("a dry run's executed block heads its result with 'Would run', info, never success", async () => {
		const w = await render({ status: "ok", summary: "Dry run — would execute", data: { dry_run: true } })
		expect(w.find(".rv").classes()).toContain("tone-info")
		expect(w.find(".rv").classes()).not.toContain("tone-success")
		expect(w.find(".rv-status").text()).toBe("Would run")
		expect(w.find(".rv-status").classes()).toContain("chip-info")
		w.unmount()
	})

	it("a dry run's sub-playbook rollup (no data of its own) reads 'Would run' too", async () => {
		const inner = [{ run: row("sp/a", "ok", { dry_run: true }), blockId: "sp", path: [], synthetic: false, deferred: false }]
		const w = await render({ ...rollupResult("sp", inner, { live: false, dryRun: true }) })
		expect(w.find(".rv-status").text()).toBe("Would run")
		expect(w.find(".rv").classes()).toContain("tone-info")
		w.unmount()
	})

	it("a live ok result still reads 'OK' in the success tone", async () => {
		const w = await render({ status: "ok", summary: "done", data: {} })
		expect(w.find(".rv-status").text()).toBe("OK")
		expect(w.find(".rv").classes()).toContain("tone-success")
		w.unmount()
	})
})
