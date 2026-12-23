/**
 * SBD-11: a dry run's Shuffle block whose name or category reference couldn't be resolved (`data.shuffle_unchecked`)
 * reads "Would run (not checked against Shuffle)" with a muted hint on the card, the timeline and the result view,
 * never the plain "Would run"; a block the real run would refuse still reads "Would be refused". A dry run's
 * sub-playbook rollup with such an inner block reads the same word, its hint naming the inside.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { DRY_RUN_UNCHECKED_HINT, DRY_RUN_UNCHECKED_ROLLUP_HINT, isShuffleUnchecked, resultStatusView, statusView } from "../blockView"
import PlaybookNode from "../PlaybookNode.vue"
import ResultViewer from "../ResultViewer.vue"
import RunTimeline from "../RunTimeline.vue"
import { rollupResult } from "../subplaybookRuns"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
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

const WORD = "Would run (not checked against Shuffle)"
const UNCHECKED = { dry_run: true, shuffle_unchecked: true }

const DEF: PlaybookNodeType = {
	type: "shuffle_action_read",
	label: "Shuffle action (read)",
	category: "enrichment",
	description: "Runs a Shuffle action",
	icon: "carbon:flow-connection",
	inputs: [],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}

function run(data: unknown, id = "s1"): PlaybookNodeRun {
	return { node_id: id, node_type: "shuffle_action_read", status: "ok", summary: "", data, started_at: "2026-12-01T10:00:00Z", finished_at: "2026-12-01T10:00:01Z" }
}

describe("the model (SBD-11)", () => {
	it("an unchecked dry-run block reads its own word, in the info tone, with the hint", () => {
		const v = statusView("ok", UNCHECKED)
		expect(v.word).toBe(WORD)
		expect(v.tone).toBe("info")
		expect(v.hint).toBe(DRY_RUN_UNCHECKED_HINT)
		expect(resultStatusView(run(UNCHECKED))).toEqual(v)
	})

	it("a block the real run would refuse still reads Would be refused", () => {
		const data = { ...UNCHECKED, would_refuse: "untrusted command input" }
		expect(statusView("ok", data).word).toBe("Would be refused")
		expect(statusView("ok", data).hint).toBeUndefined()
		expect(resultStatusView(run(data)).word).toBe("Would be refused")
	})

	it("only a real, own true counts; outside a dry run the flag changes nothing", () => {
		expect(statusView("ok", { dry_run: true, shuffle_unchecked: "true" }).word).toBe("Would run")
		expect(statusView("ok", Object.create({ dry_run: true, shuffle_unchecked: true }) as object).word).toBe("OK")
		const inherited = Object.assign(Object.create({ shuffle_unchecked: true }) as object, { dry_run: true })
		expect(isShuffleUnchecked(inherited)).toBe(false)
		expect(statusView("ok", inherited).word).toBe("Would run")
		expect(statusView("ok", { shuffle_unchecked: true }).word).toBe("OK")
		expect(statusView("ok", { dry_run: true }).hint).toBeUndefined()
	})
})

describe("a dry run's sub-playbook rollup (SBD-11)", () => {
	const inner = (id: string, data: unknown) => ({ run: run(data, `sp/${id}`), blockId: "sp", path: [], synthetic: false, deferred: false })

	it("an inner Shuffle block not checked makes the rollup read the word, never the plain Would run", () => {
		const r = rollupResult("sp", [inner("a", { dry_run: true }), inner("b", UNCHECKED)], { live: false, dryRun: true })
		expect(r.dry_run_rollup).toEqual({ refused: 0, unchecked: 1 })
		const v = resultStatusView(r)
		expect(v.word).toBe(WORD)
		expect(v.tone).toBe("info")
		expect(v.hint).toBe(DRY_RUN_UNCHECKED_ROLLUP_HINT)
	})

	it("an inner block the real run would refuse still wins, and a rollup of checked blocks reads Would run", () => {
		const refused = rollupResult("sp", [inner("a", UNCHECKED), inner("b", { dry_run: true, would_refuse: "untrusted" })], { live: false, dryRun: true })
		expect(resultStatusView(refused).word).toBe("Would be refused")
		const plain = rollupResult("sp", [inner("a", { dry_run: true })], { live: false, dryRun: true })
		expect(resultStatusView(plain).word).toBe("Would run")
		expect(resultStatusView(plain).hint).toBeUndefined()
	})

	it("a deferred inner row counts for nothing", () => {
		const deferred = { ...inner("b", UNCHECKED), deferred: true }
		const r = rollupResult("sp", [inner("a", { dry_run: true }), deferred], { live: false, dryRun: true })
		expect(r.dry_run_rollup?.unchecked).toBe(0)
	})
})

function card(result: PlaybookNodeRun, zoom = 1) {
	return mount(PlaybookNode, { props: { id: "s1", data: { def: DEF, bindings: {}, result }, nodeLabels: {}, entities: {}, zoom } })
}

describe("the surfaces (SBD-11)", () => {
	it("the card's chip reads the word, and the hint sits under it (not in the overview)", () => {
		const w = card(run(UNCHECKED))
		expect(w.find(".pb-status").text()).toBe(WORD)
		// the glyph's tooltip: the word, then the hint
		expect(w.find(".pb-status").attributes("title")).toBe(`${WORD}\n${DRY_RUN_UNCHECKED_HINT}`)
		expect(w.find("[data-test=pb-status-hint]").text()).toBe(DRY_RUN_UNCHECKED_HINT)
		expect(card(run(UNCHECKED), 0.3).find("[data-test=pb-status-hint]").exists()).toBe(false)
	})

	it("the timeline's note reads the word, with the hint", () => {
		const w = mount(RunTimeline, { props: { nodes: [run(UNCHECKED)], labels: { s1: "s1" } } })
		expect(w.find(".rb-tl-note").text()).toContain(WORD)
		expect(w.find("[data-test=timeline-status-hint]").text()).toBe(DRY_RUN_UNCHECKED_HINT)
	})

	it("the result view's chip reads the word, with the hint", async () => {
		const w = mount(ResultViewer, { props: { result: run(UNCHECKED), nodeId: "s1", label: "shuffle_1" }, attachTo: document.body })
		await flushPromises()
		expect(w.find(".rv-status").text()).toBe(WORD)
		expect(w.find("[data-test=rv-status-hint]").text()).toBe(DRY_RUN_UNCHECKED_HINT)
		w.unmount()
	})

	it("the full view (Open full view) shows the word and the hint too", async () => {
		const w = mount(ResultViewer, { props: { result: run(UNCHECKED), nodeId: "s1", label: "shuffle_1", full: true, nodeType: "shuffle_action_read" }, attachTo: document.body })
		await flushPromises()
		expect(w.find(".rv-status").text()).toBe(WORD)
		expect(w.find("[data-test=rv-status-hint]").text()).toBe(DRY_RUN_UNCHECKED_HINT)
		w.unmount()
	})

	it("a plain dry-run block shows no hint anywhere", async () => {
		const plain = run({ dry_run: true })
		const c = card(plain)
		expect(c.find(".pb-status").text()).toBe("Would run")
		expect(c.find("[data-test=pb-status-hint]").exists()).toBe(false)
		expect(c.find(".pb-status").attributes("title")).toBe("Would run")
		const t = mount(RunTimeline, { props: { nodes: [plain], labels: { s1: "s1" } } })
		expect(t.find("[data-test=timeline-status-hint]").exists()).toBe(false)
		const r = mount(ResultViewer, { props: { result: plain, nodeId: "s1", label: "shuffle_1" }, attachTo: document.body })
		await flushPromises()
		expect(r.find("[data-test=rv-status-hint]").exists()).toBe(false)
		r.unmount()
	})
})
