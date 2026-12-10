/**
 * RB-19: one duration formatter for the whole builder (blockView.durationText), at the precision the server measured
 * it with. NodeRunOut.duration_precision is "s" when both stored times are whole seconds (MySQL DATETIME: a sub-second
 * block reads 0) and "ms" when they carry fractions; without it the precision is read from the ISO times (".000Z" is a
 * whole second). Whole-second precision never reads "0 ms" or a falsely precise "3.0 s": "under 1 s", "3 s".
 */
import type { RunSnapshot } from "../runLog"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { durationText, isoPrecision, nodeDurationPrecision } from "../blockView"
import ResultViewer from "../ResultViewer.vue"
import { diffRun } from "../runLog"
import RunTimeline from "../RunTimeline.vue"

vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", String(p.text)) })
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => vi.stubGlobal("ResizeObserver", NoResize))
afterAll(() => vi.unstubAllGlobals())

describe("durationText (RB-19)", () => {
	it("millisecond precision keeps its fraction", () => {
		expect(durationText(412, "ms")).toBe("412 ms")
		expect(durationText(1290, "ms")).toBe("1.3 s")
		expect(durationText(126_000, "ms")).toBe("2.1 min")
		expect(durationText(0, "ms")).toBe("0 ms")
		// no precision known: millisecond wording
		expect(durationText(850, null)).toBe("850 ms")
	})

	it("whole-second precision never reads 0 ms or a falsely precise 3.0 s", () => {
		expect(durationText(0, "s")).toBe("under 1 s")
		expect(durationText(3000, "s")).toBe("3 s")
		expect(durationText(59_000, "s")).toBe("59 s")
		expect(durationText(90_000, "s")).toBe("1.5 min")
		for (const ms of [0, 1000, 3000, 59_000]) {
			expect(durationText(ms, "s")).not.toMatch(/\d ms$/)
			expect(durationText(ms, "s")).not.toMatch(/\.\d s$/)
		}
	})

	it("nothing for what isn't a duration", () => {
		for (const v of [null, undefined, Number.NaN, -1, Number.POSITIVE_INFINITY]) {
			expect(durationText(v, "s")).toBe("")
			expect(durationText(v, "ms")).toBe("")
		}
	})
})

describe("nodeDurationPrecision / isoPrecision (RB-19)", () => {
	it("the server's duration_precision wins", () => {
		expect(nodeDurationPrecision({ duration_precision: "s", started_at: "2026-11-30T10:00:00.412Z", finished_at: "2026-11-30T10:00:01.100Z" })).toBe("s")
		expect(nodeDurationPrecision({ duration_precision: "ms", started_at: "2026-11-30T10:00:00.000Z", finished_at: "2026-11-30T10:00:01.000Z" })).toBe("ms")
	})

	it("else read from the times: .000Z (or no fraction) is whole seconds, a fraction is ms", () => {
		expect(nodeDurationPrecision({ started_at: "2026-11-30T10:00:11.000Z", finished_at: "2026-11-30T10:00:13.000Z" })).toBe("s")
		expect(nodeDurationPrecision({ started_at: "2026-11-30T10:00:11", finished_at: "2026-11-30T10:00:13" })).toBe("s")
		expect(nodeDurationPrecision({ started_at: "2026-11-30T10:00:11.412Z", finished_at: "2026-11-30T10:00:13.000Z" })).toBe("ms")
		expect(nodeDurationPrecision({ duration_precision: "minutes", started_at: "2026-11-30T10:00:11.412Z", finished_at: null })).toBe("ms")
	})

	it("null when no time is readable", () => {
		expect(nodeDurationPrecision({ started_at: "not a time", finished_at: null })).toBeNull()
		expect(nodeDurationPrecision(null)).toBeNull()
		expect(isoPrecision()).toBeNull()
		expect(isoPrecision(null, undefined, "")).toBeNull()
	})

	it("across many times: s only when every readable one is whole", () => {
		expect(isoPrecision("2026-11-30T10:00:00.000Z", "2026-11-30T10:00:05Z", "garbage")).toBe("s")
		expect(isoPrecision("2026-11-30T10:00:00.000Z", "2026-11-30T10:00:05.250Z")).toBe("ms")
	})
})

function node(over: Partial<PlaybookNodeRun>): PlaybookNodeRun {
	return { node_id: "a", node_type: "format", status: "ok", summary: "done", ...over }
}

describe("the surfaces word durations with the one formatter (RB-19)", () => {
	it("runTimeline: a whole-second 0 reads 'under 1 s', never 0ms; a 2 s row reads '2 s'", () => {
		const nodes = [
			node({ node_id: "a", started_at: "2026-11-30T10:00:00.000Z", finished_at: "2026-11-30T10:00:00.000Z", duration_ms: 0, duration_precision: "s" }),
			node({ node_id: "b", started_at: "2026-11-30T10:00:01.000Z", finished_at: "2026-11-30T10:00:03.000Z", duration_ms: 2000, duration_precision: "s" })
		]
		const w = mount(RunTimeline, { props: { nodes } })
		const durs = w.findAll(".rb-tl-dur").map(d => d.text())
		expect(durs).toEqual(["under 1 s", "2 s"])
		expect(w.text()).not.toMatch(/\b0 ?ms\b/)
		expect(w.find(".rb-timeline-total").text()).toBe("3 s")
		w.unmount()
	})

	it("runTimeline: a whole-second run that ended within its first second still shows its total, 'under 1 s'", () => {
		const t = "2026-11-30T10:00:00.000Z"
		const nodes = [node({ node_id: "a", started_at: t, finished_at: t }), node({ node_id: "b", started_at: t, finished_at: t })]
		const w = mount(RunTimeline, { props: { nodes } })
		expect(w.find(".rb-timeline-total").text()).toBe("under 1 s")
		w.unmount()
	})

	it("runTimeline: no total while no block has both times", () => {
		const nodes = [node({ node_id: "a", status: "running", started_at: "2026-11-30T10:00:00.000Z", finished_at: null })]
		const w = mount(RunTimeline, { props: { nodes } })
		expect(w.find(".rb-timeline-total").exists()).toBe(false)
		w.unmount()
	})

	it("runTimeline: millisecond times keep their fraction", () => {
		const nodes = [node({ started_at: "2026-11-30T10:00:00.100Z", finished_at: "2026-11-30T10:00:00.512Z" })]
		const w = mount(RunTimeline, { props: { nodes } })
		expect(w.find(".rb-tl-dur").text()).toBe("412 ms")
		w.unmount()
	})

	it("resultViewer: 'Took under 1 s' for a whole-second 0; the header reads whole seconds", async () => {
		const w = mount(ResultViewer, {
			props: {
				result: {
					status: "ok",
					summary: "done",
					data: { a: 1 },
					started_at: "2026-11-30T10:00:00.000Z",
					finished_at: "2026-11-30T10:00:00.000Z",
					duration_ms: 0,
					duration_precision: "s"
				},
				nodeId: "a",
				label: "format_1"
			}
		})
		await flushPromises()
		expect(w.find(".rv-times").text()).toContain("Took under 1 s")
		expect(w.text()).not.toMatch(/\b0 ms\b/)
		w.unmount()
	})

	it("runLog: whole seconds read '2 s', never '2.0s'", () => {
		const n = node({ started_at: "2026-11-30T10:00:01.000Z", finished_at: "2026-11-30T10:00:03.000Z" })
		const pollTime = Date.parse("2026-11-30T10:00:05Z")
		const snapshot: RunSnapshot = {
			run_id: "r",
			status: "completed",
			dry_run: false,
			created_at: "2026-11-30T10:00:00Z",
			completed_at: "2026-11-30T10:00:04Z",
			node_count: 1,
			ok_count: 1,
			nodes: [n],
			entities: {},
			pollTime
		}
		const entries = diffRun(null, snapshot, { pollTime })
		const ok = entries.find(e => e.nodeId === "a" && e.event === "OK")
		expect(ok?.text).toBe("2 s · done")
	})

	it("only blockView defines a duration formatter", () => {
		const dir = join(__dirname, "..")
		for (const f of ["runLog.ts", "nodeIo.ts", "RunTimeline.vue", "ResultViewer.vue", "BlockConfig.vue", "shuffleRuns.ts", "ShuffleRecentRuns.vue"]) {
			const src = readFileSync(join(dir, f), "utf8")
			expect(src, f).not.toMatch(/toFixed\(1\)\}\s?(?:s|m|min)`/)
			expect(src, f).not.toMatch(/\}\s?ms`/)
			expect(src, f).not.toContain("durationMsText")
			// a seconds formatter of its own ("45s", "3m 20s")
			expect(src, f).not.toMatch(/\}m \$\{|\}s`/)
		}
		expect(readFileSync(join(dir, "blockView.ts"), "utf8")).toContain("export function durationText(")
	})
})
