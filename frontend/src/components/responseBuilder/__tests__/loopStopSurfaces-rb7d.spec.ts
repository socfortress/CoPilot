/**
 * RB-7D, mounted: a non-Shuffle loop that stopped early (`data.stopped`) shows "Stopped" (warning, icon and word) with
 * the server's reason and the items left, on the block card, in the result viewer and on the run timeline, never on a
 * Shuffle or datastore loop; a dry run's indicator lookup carries the "one of the run's N indicator lookups" badge
 * beside its egress chip, and its suffixed summary still reads "Would run", whole, on every surface; a for-each's
 * results table says its last row is the run's lookup cap, not a failed item.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { NDataTable } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { lookupCapText } from "../loopStop"
import PlaybookNode from "../PlaybookNode.vue"
import { listFields } from "../resultShape"
import ResultTable from "../ResultTable.vue"
import ResultViewer from "../ResultViewer.vue"
import { diffRun } from "../runLog"
import RunTimeline from "../RunTimeline.vue"
import { visibleText } from "../untrustedText"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span", { class: "handle-stub" }) }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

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

const RATE = "VirusTotal is limiting CoPilot's requests; try again later"
const STOP_SUMMARY = `Ran 2 time(s) over 2 of 5 items — 1 ok, 1 failed; stopped: ${RATE}, 3 item(s) not sent`
const STOPPED = { kind: "rate_limited", reason: RATE, items_left: 3 }
const DRY_INLINE = "Dry run — would execute; one of the run's 50 indicator lookups"
const DRY_FOREACH = "Dry run — would execute; would run once per item, at most 200; each item is one of the run's 50 indicator lookups"

const VT: PlaybookNodeType = {
	type: "virustotal_ioc",
	label: "VirusTotal",
	category: "enrichment",
	description: "Look an indicator up",
	icon: "carbon:security",
	inputs: [{ name: "ioc", label: "Indicator", kind: "entity", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "read",
	egress: "indicator",
	egress_to: ["VirusTotal"]
}
const SHUFFLE_READ: PlaybookNodeType = { ...VT, type: "shuffle_action_read", label: "Shuffle action", egress: null, egress_to: [] }

function loopData(extra: Record<string, unknown> = {}) {
	return {
		count: 2,
		ok: 1,
		failed: 1,
		items: [{}, {}],
		results: [
			{ status: "ok", summary: "VirusTotal: 0/90", error: null },
			{ status: "error", summary: "", error: RATE }
		],
		stopped: STOPPED,
		...extra
	}
}

const run = (over: Partial<PlaybookNodeRun>): PlaybookNodeRun => ({ node_id: "vt", node_type: "virustotal_ioc", status: "ok", summary: "", data: null, ...over })

function card(def: PlaybookNodeType, result: PlaybookNodeRun | null, opts: { zoom?: number; foreach?: boolean } = {}) {
	return mount(PlaybookNode, {
		props: {
			id: "vt",
			data: { def, bindings: {}, result, foreach: opts.foreach ? { node: "es", path: "events" } : null },
			nodeLabels: { es: "event_search_1", vt: "virustotal_1" },
			zoom: opts.zoom ?? 1
		}
	})
}

describe("rB-7D the block card", () => {
	const stoppedRun = run({ status: "error", summary: STOP_SUMMARY, error: RATE, data: loopData() })

	it("shows a warning Stopped chip with the server's reason and the items left", () => {
		const w = card(VT, stoppedRun, { foreach: true })
		const stop = w.find("[data-test=pb-loop-stop]")
		expect(stop.exists()).toBe(true)
		expect(stop.find(".rb-status-chip").text()).toBe("Stopped")
		expect(stop.find(".rb-status-chip").classes()).toContain("tone-warning")
		expect(stop.find(".rb-status-chip .icon-stub").attributes("data-icon")).toBe("carbon:warning-alt")
		expect(stop.find(".pb-loop-stop-t").text()).toBe(`${RATE}, 3 not sent`)
	})

	it("hides it in the overview", () => {
		expect(card(VT, stoppedRun, { zoom: 0.5, foreach: true }).find("[data-test=pb-loop-stop]").exists()).toBe(false)
	})

	it("never shows it on a Shuffle loop given the same data", () => {
		expect(card(SHUFFLE_READ, { ...stoppedRun, node_type: "shuffle_action_read" }, { foreach: true }).find("[data-test=pb-loop-stop]").exists()).toBe(false)
	})

	it("a dry-run lookup reads 'Would run', its summary whole, and the lookup badge right after the egress badge", () => {
		const w = card(VT, run({ summary: DRY_INLINE, data: { dry_run: true, resolved_inputs: {}, indicator_lookup_limit: 50 } }))
		expect(w.find(".pb-status").text()).toBe("Would run")
		expect(w.find(".pb-result").text()).toContain(DRY_INLINE)
		const keys = w.findAll(".pb-badge").map(b => b.attributes("data-test"))
		const at = keys.indexOf("pb-badge-egress")
		expect(at).toBeGreaterThanOrEqual(0)
		expect(keys[at + 1]).toBe("pb-badge-indicator-lookups")
		const badge = w.find("[data-test=pb-badge-indicator-lookups]")
		expect(badge.text()).toBe("One of the run's 50 indicator lookups")
		expect(badge.classes()).toContain("tone-info")
		expect(badge.find(".icon-stub").attributes("data-icon")).toBe("carbon:meter")
	})

	it("a looping dry-run lookup says each item is one of the run's lookups", () => {
		const w = card(VT, run({ summary: DRY_FOREACH, data: { dry_run: true, indicator_lookup_limit: 50 } }), { foreach: true })
		expect(w.find("[data-test=pb-badge-indicator-lookups]").text()).toBe("Each item is one of the run's 50 indicator lookups")
		expect(w.find(".pb-status").text()).toBe("Would run")
	})

	it("a live lookup carries no lookup badge", () => {
		const w = card(VT, run({ summary: "VirusTotal: 0/90", data: { indicator_lookup_limit: 50 } }))
		expect(w.find("[data-test=pb-badge-indicator-lookups]").exists()).toBe(false)
		expect(w.find("[data-test=pb-badge-egress]").exists()).toBe(true)
	})
})

describe("rB-7D the result viewer", () => {
	async function render(result: Record<string, unknown>, nodeType: string) {
		const w = mount(ResultViewer, { props: { result: result as never, nodeId: "vt", label: "virustotal_1", nodeType }, attachTo: document.body })
		await flushPromises()
		return w
	}

	it("shows the Stopped chip for a VirusTotal loop", async () => {
		const w = await render({ status: "error", summary: STOP_SUMMARY, error: RATE, data: loopData() }, "virustotal_ioc")
		const stop = w.find("[data-test=rv-loop-stop]")
		expect(stop.exists()).toBe(true)
		expect(stop.find(".rb-status-chip").text()).toBe("Stopped")
		expect(stop.text()).toContain(`${RATE}, 3 not sent`)
		w.unmount()
	})

	it("never for a Shuffle or datastore loop", async () => {
		for (const t of ["shuffle_action_read", "shuffle_datastore_read"]) {
			const w = await render({ status: "error", summary: STOP_SUMMARY, error: RATE, data: loopData() }, t)
			expect(w.find("[data-test=rv-loop-stop]").exists(), t).toBe(false)
			w.unmount()
		}
	})
})

describe("rB-7D the run timeline and the run log", () => {
	it("shows the Stopped chip under the row; the note still carries the server's text", () => {
		const nodes = [run({ status: "ok", summary: STOP_SUMMARY, data: loopData({ failed: 0, ok: 2 }), finished_at: "2026-11-30T10:00:00Z" })]
		const w = mount(RunTimeline, { props: { nodes, labels: { vt: "virustotal_1" } } })
		const stop = w.find("[data-test=timeline-loop-stop]")
		expect(stop.exists()).toBe(true)
		expect(stop.find(".rb-status-chip").text()).toBe("Stopped")
		expect(stop.find(".rb-tl-stop-t").text()).toBe(`${RATE}, 3 not sent`)
		expect(w.find(".rb-tl-note").text()).toBe(`OK · ${STOP_SUMMARY}`)
	})

	it("a dry intel row with the lookup suffix still reads 'Would run · <whole summary>'", () => {
		const nodes = [run({ summary: DRY_INLINE, data: { dry_run: true, indicator_lookup_limit: 50 }, finished_at: "2026-11-30T10:00:00Z" })]
		const w = mount(RunTimeline, { props: { nodes } })
		expect(w.find(".rb-tl-note").text()).toBe(`Would run · ${DRY_INLINE}`)
		expect(w.find("[data-test=timeline-loop-stop]").exists()).toBe(false)
	})

	it("the run log's 'would run' entry carries the whole suffixed summary", () => {
		const n = run({ summary: DRY_FOREACH, data: { dry_run: true, indicator_lookup_limit: 50 }, finished_at: "2026-11-30T10:00:00Z" })
		const entries = diffRun(
			null,
			{ run_id: "r1", status: "completed", dry_run: true, created_at: "2026-11-30T09:59:59Z", completed_at: null, node_count: 1, ok_count: 1, nodes: [n], entities: {}, pollTime: 0 },
			{ pollTime: 0 }
		)
		const e = entries.find(x => x.nodeId === "vt" && x.event === "would run")
		expect(e).toBeTruthy()
		expect(e?.text).toBe(DRY_FOREACH)
	})
})

describe("rB-7D the results table", () => {
	const capRow = { status: "error", summary: "", error: `${lookupCapText(50)} — 3 item(s) not sent` }
	const okRow = { status: "ok", summary: "VirusTotal: 0/90", error: null }

	async function table(data: Record<string, unknown>, list: string) {
		const fields = listFields(data)
		const field = fields.find(f => f.parts.length === 1 && f.parts[0] === list)
		if (!field) throw new Error(`no ${list} list`)
		const w = mount(ResultTable, { props: { data, fields, label: "virustotal_1", nodeId: "vt", frameHeight: "60vh", field: field.key }, attachTo: document.body })
		await flushPromises()
		return w
	}

	it("says the last results row is the run's lookup cap, not a failed item", async () => {
		const w = await table({ count: 2, ok: 2, failed: 0, items: [{ a: 1 }, { a: 2 }], results: [okRow, okRow, capRow] }, "results")
		const note = w.find("[data-test=rt-cap-note]")
		expect(note.exists()).toBe(true)
		expect(note.text()).toContain(capRow.error)
		expect(note.text()).toContain("not counted as a failed item")
		expect(note.text()).toContain("The row with index 2 is the run's per-run limit")
		expect(note.text()).not.toContain("The search hides that row")
		w.unmount()
	})

	it("says nothing for items, or a results list whose last row is an item", async () => {
		const a = await table({ count: 2, ok: 2, failed: 0, items: [{ a: 1 }, { a: 2 }], results: [okRow, okRow, capRow] }, "items")
		expect(a.find("[data-test=rt-cap-note]").exists()).toBe(false)
		a.unmount()
		const b = await table({ count: 2, ok: 1, failed: 1, items: [{ a: 1 }, { a: 2 }], results: [okRow, { status: "error", summary: "", error: RATE }] }, "results")
		expect(b.find("[data-test=rt-cap-note]").exists()).toBe(false)
		b.unmount()
	})
})

// Review fixes: the badge follows the dry run's own summary, the reason is marked as untrusted text on every surface,
// no timeline row of a Shuffle or datastore loop shows a stop, "not run" reads the same on the viewer and the timeline,
// and the table's cap note names its row by index whatever the sort or search.
describe("rB-7D the lookup badge follows the dry run's summary, not the canvas's current for-each", () => {
	it("a block whose for-each was removed after a looping dry run still says each item", () => {
		const w = card(VT, run({ summary: DRY_FOREACH, data: { dry_run: true, indicator_lookup_limit: 50 } }), { foreach: false })
		expect(w.find("[data-test=pb-badge-indicator-lookups]").text()).toBe("Each item is one of the run's 50 indicator lookups")
	})

	it("a block given a for-each after an inline dry run still says one of", () => {
		const w = card(VT, run({ summary: DRY_INLINE, data: { dry_run: true, indicator_lookup_limit: 50 } }), { foreach: true })
		expect(w.find("[data-test=pb-badge-indicator-lookups]").text()).toBe("One of the run's 50 indicator lookups")
	})
})

describe("rB-7D a hidden character in the stop's reason is marked, never drawn", () => {
	const SNEAKY = "VirusTotal is ‮limiting CoPilot's requests"
	const marked = `${visibleText(SNEAKY)}, 3 not sent`
	const sneakySummary = `Ran 2 time(s) over 2 of 5 items — 1 ok, 1 failed; stopped: ${SNEAKY}, 3 item(s) not sent`
	const data = () => loopData({ stopped: { kind: "rate_limited", reason: SNEAKY, items_left: 3 } })

	it("on the card, with the hidden-character warning", () => {
		const w = card(VT, run({ status: "error", summary: sneakySummary, error: RATE, data: data() }), { foreach: true })
		const t = w.find(".pb-loop-stop-t").text()
		expect(t).toBe(marked)
		expect(t).toContain("U+202E")
		expect(t).not.toContain("‮")
		expect(w.find(".pb-hidden-warn").exists()).toBe(true)
	})

	it("in the result viewer", async () => {
		const w = mount(ResultViewer, {
			props: { result: { status: "error", summary: sneakySummary, error: RATE, data: data() } as never, nodeId: "vt", label: "virustotal_1", nodeType: "virustotal_ioc" },
			attachTo: document.body
		})
		await flushPromises()
		const t = w.find(".rv-loop-stop-t").text()
		expect(t).toBe(marked)
		expect(t).not.toContain("‮")
		w.unmount()
	})

	it("on the run timeline", () => {
		const w = mount(RunTimeline, { props: { nodes: [run({ status: "ok", summary: sneakySummary, data: data(), finished_at: "2026-11-30T10:00:00Z" })] } })
		const t = w.find(".rb-tl-stop-t").text()
		expect(t).toBe(marked)
		expect(t).not.toContain("‮")
	})
})

describe("rB-7D the run timeline never shows a stop on a Shuffle or datastore loop", () => {
	for (const t of ["shuffle_action_read", "shuffle_datastore_write", "shuffle_datastore_read"]) {
		it(t, () => {
			const nodes = [run({ node_type: t, status: "ok", summary: STOP_SUMMARY, data: loopData(), finished_at: "2026-11-30T10:00:00Z" })]
			const w = mount(RunTimeline, { props: { nodes } })
			expect(w.find("[data-test=timeline-loop-stop]").exists()).toBe(false)
		})
	}
})

describe("rB-7D 'not sent' and 'not run' read as the server worded them", () => {
	const REASON = "The connector is not configured"
	const NOT_RUN = `Ran 1 time(s) over 1 of 3 items — 1 ok; stopped: ${REASON}, 2 item(s) not run`
	const data = () => ({
		count: 1,
		ok: 1,
		failed: 0,
		items: [{}],
		results: [{ status: "ok", summary: "ok", error: null }],
		stopped: { kind: "not_configured", reason: REASON, items_left: 2 }
	})

	it("a block without egress whose summary says 'not run': the viewer and the timeline say 'not run'", async () => {
		const v = mount(ResultViewer, {
			props: { result: { status: "ok", summary: NOT_RUN, data: data() } as never, nodeId: "w", label: "lookup_1", nodeType: "event_search" },
			attachTo: document.body
		})
		await flushPromises()
		expect(v.find(".rv-loop-stop-t").text()).toBe(`${REASON}, 2 not run`)
		v.unmount()
		const t = mount(RunTimeline, {
			props: { nodes: [run({ node_id: "w", node_type: "event_search", summary: NOT_RUN, data: data(), finished_at: "2026-11-30T10:00:00Z" })] }
		})
		expect(t.find(".rb-tl-stop-t").text()).toBe(`${REASON}, 2 not run`)
	})

	it("a VirusTotal loop whose summary lacks the stop sentence: the card falls back to its egress, the viewer and the timeline to 'not run'", async () => {
		const bare = run({ status: "ok", summary: "Ran 2 time(s) over 2 of 5 items — 2 ok", data: loopData({ ok: 2, failed: 0 }), finished_at: "2026-11-30T10:00:00Z" })
		expect(card(VT, bare, { foreach: true }).find(".pb-loop-stop-t").text()).toBe(`${RATE}, 3 not sent`)
		const v = mount(ResultViewer, { props: { result: bare as never, nodeId: "vt", label: "virustotal_1", nodeType: "virustotal_ioc" }, attachTo: document.body })
		await flushPromises()
		expect(v.find(".rv-loop-stop-t").text()).toBe(`${RATE}, 3 not run`)
		v.unmount()
		expect(mount(RunTimeline, { props: { nodes: [bare] } }).find(".rb-tl-stop-t").text()).toBe(`${RATE}, 3 not run`)
	})
})

describe("rB-7D the cap note names its row by index, whatever the sort or search", () => {
	const capRow = { status: "error", summary: "", error: `${lookupCapText(50)} — 3 item(s) not sent` }
	const data = () => ({
		count: 2,
		ok: 1,
		failed: 1,
		items: [{ a: 1 }, { a: 2 }],
		results: [{ status: "ok", summary: "VirusTotal: 0/90", error: null }, { status: "error", summary: "", error: RATE }, capRow]
	})

	async function mountResults() {
		const d = data()
		const fields = listFields(d)
		const field = fields.find(f => f.parts.length === 1 && f.parts[0] === "results")
		if (!field) throw new Error("no results list")
		const w = mount(ResultTable, { props: { data: d, fields, label: "virustotal_1", nodeId: "vt", frameHeight: "60vh", field: field.key }, attachTo: document.body })
		await flushPromises()
		return w
	}

	it("sorted by the error column, the note still points at index 2, not at the row now last", async () => {
		const w = await mountResults()
		// the table keys its columns c0, c1, … in first-seen order: status, summary, error
		w.findComponent(NDataTable).vm.$emit("update:sorter", { columnKey: "c2", order: "ascend", sorter: true })
		await flushPromises()
		const shown = w.findComponent(NDataTable).props("data") as { i: number }[]
		expect(shown[shown.length - 1].i).not.toBe(2)
		const note = w.find("[data-test=rt-cap-note]").text()
		expect(note).toContain("The row with index 2 is the run's per-run limit")
		expect(note).not.toContain("last row")
		expect(note).not.toContain("The search hides that row")
		w.unmount()
	})

	it("a search that hides the cap's row says so", async () => {
		const w = await mountResults()
		await w.find(".rt-search input").setValue("0/90")
		await new Promise(resolve => setTimeout(resolve, 260))
		await flushPromises()
		const shown = w.findComponent(NDataTable).props("data") as { i: number }[]
		expect(shown.map(r => r.i)).not.toContain(2)
		const note = w.find("[data-test=rt-cap-note]").text()
		expect(note).toContain("The row with index 2 is the run's per-run limit")
		expect(note).toContain("The search hides that row.")
		w.unmount()
	})
})
