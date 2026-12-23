/**
 * SH2: a Shuffle block's run above its result: the status, the execution id and each step, as text (hidden
 * characters marked, nothing cut); nothing for an output that isn't a Shuffle run. The Data pane shows it only
 * for a Shuffle block, above the full ResultViewer.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import ShuffleRunSummary from "../ShuffleRunSummary.vue"
import { ZWSP } from "./fixtures/catalogSources"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../ResultViewer.vue", () => ({
	// the viewer's stand-in draws what the pane puts above the result's Summary (its `summary-top` slot), then the result
	default: defineComponent({
		name: "ResultViewer",
		props: { result: Object, nodeId: String, label: String },
		setup: (_, { slots }) => () => h("div", { class: "rv-stub" }, [slots["summary-top"]?.(), "result"])
	})
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", props: { variant: String }, setup: () => () => h("div", { class: "dbg-stub" }) })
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

const LONG = `step-${"x".repeat(300)}`

describe("shuffleRunSummary", () => {
	it("shows the status, the execution id and every step in full", () => {
		const w = mount(ShuffleRunSummary, {
			props: {
				data: {
					status: "SUCCESS",
					execution_id: "exec-123",
					result: { id: "case-1" },
					steps: [
						{ label: "Get case", status: "SUCCESS" },
						{ label: LONG, status: "FAILURE" }
					]
				}
			}
		})
		expect(w.find(".rb-shuffle-run-status").text()).toBe("SUCCESS")
		expect(w.find(".rb-shuffle-run-status").classes()).toContain("tone-success")
		expect(w.find(".rb-shuffle-run-exec").text()).toContain("exec-123")
		const steps = w.findAll(".rb-shuffle-run-steps li")
		expect(steps).toHaveLength(2)
		expect(steps[0].text()).toContain("Get case")
		// numbered in order (a flex li draws no marker)
		expect(steps.map(s => s.find(".rb-shuffle-run-step-num").text())).toEqual(["1.", "2."])
		expect(steps[1].find(".rb-shuffle-run-step").text()).toBe(LONG)
		expect(steps[1].find(".rb-shuffle-run-step-status").classes()).toContain("tone-error")
		expect(w.html()).not.toContain("…")
	})

	it("marks hidden characters and never renders markup", () => {
		const w = mount(ShuffleRunSummary, { props: { data: { status: `<b>ok</b>${ZWSP}`, steps: [{ label: "<img src=x onerror=alert(1)>" }] } } })
		expect(w.find("b").exists()).toBe(false)
		expect(w.find("img").exists()).toBe(false)
		expect(w.find(".rb-shuffle-run-status").text()).toContain("<b>ok</b>")
		expect(w.find(".rb-shuffle-run-status").text()).not.toContain(ZWSP)
		expect(w.find(".rb-shuffle-run-status").text()).toContain("U+200B")
		expect(w.find(".rb-shuffle-run-step").text()).toBe("<img src=x onerror=alert(1)>")
	})

	it("renders nothing for an output that isn't a Shuffle run", () => {
		expect(mount(ShuffleRunSummary, { props: { data: null } }).find(".rb-shuffle-run").exists()).toBe(false)
		expect(mount(ShuffleRunSummary, { props: { data: { rows: [] } } }).find(".rb-shuffle-run").exists()).toBe(false)
	})
})

describe("dataPanel with a Shuffle block", () => {
	function ctxFor(type: string) {
		return {
			nodes: ref([
				{ id: "a", data: { def: { type, label: "Get case" }, result: { status: "ok", summary: "", data: { status: "SUCCESS", execution_id: "e1", steps: [] } } } }
			]),
			selectedId: ref<string | null>("a"),
			runOrderIds: ref(["a"]),
			nodeLabels: ref({}),
			ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
			dataTab: ref("results"),
			dataPinnedId: ref<string | null>(null)
		}
	}

	it("shows the run summary above the full result for a Shuffle block only", async () => {
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctxFor("shuffle_action_read") } } })
		await flushPromises()
		expect(w.find(".rb-shuffle-run").exists()).toBe(true)
		expect(w.find(".rv-stub").exists()).toBe(true)
		w.unmount()
		const plain = mount(DataPanel, { global: { provide: { [BuilderKey]: ctxFor("virustotal_ioc") } } })
		await flushPromises()
		expect(plain.find(".rb-shuffle-run").exists()).toBe(false)
		expect(plain.find(".rv-stub").exists()).toBe(true)
		plain.unmount()
	})
})

// SB-3D: what CoPilot recorded of a Shuffle run (its start record), a settle from Shuffle's own record, a check that
// found the record final but partly done, and CoPilot's request that Shuffle stop the run: all as text, nothing cut,
// never the org reference or workflow id the start record also carries.
describe("shuffleRunSummary: SB-3 records", () => {
	const START = {
		execution_id: "3f2a-91bc-ffee",
		workflow_id: "wf-helper-123",
		org_ref: "org:7d1e2a",
		kind: "action",
		risk: "write",
		started_at: "2026-11-25T09:30:00+00:00",
		app: "TheHive 5",
		action: "create_case"
	}

	it("shows the execution id and start time from the start record alone", () => {
		const w = mount(ShuffleRunSummary, { props: { data: { error: "timed out", shuffle_run: START } } })
		expect(w.find(".rb-shuffle-run").exists()).toBe(true)
		expect(w.find(".rb-shuffle-run-exec").text()).toContain("3f2a-91bc-ffee")
		const started = w.find(".rb-shuffle-run-started")
		expect(started.text()).toMatch(/^Started \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/) // DE-9: no milliseconds
		expect(started.attributes("title")).toBe("2026-11-25T09:30:00.000Z")
		expect(w.text()).not.toContain("org:7d1e2a")
		expect(w.text()).not.toContain("wf-helper-123")
	})

	it("prefers the output's own execution id, and shows an unparsable start time as text", () => {
		const w = mount(ShuffleRunSummary, { props: { data: { execution_id: "out-1", shuffle_run: { ...START, started_at: "yesterday" } } } })
		expect(w.find(".rb-shuffle-run-exec").text()).toContain("out-1")
		expect(w.find(".rb-shuffle-run-started").text()).toBe("Started yesterday")
	})

	it("tags a block settled from Shuffle's record with who checked, when and Shuffle's status", () => {
		const w = mount(ShuffleRunSummary, {
			props: {
				data: {
					status: "FINISHED",
					execution_id: "3f2a-91bc-ffee",
					shuffle_run: START,
					shuffle_outcome: { checked_by: "ana", checked_at: "2026-11-25T09:40:00+00:00", shuffle_status: "FINISHED", previous_status: "interrupted" }
				}
			}
		})
		const settled = w.find(".rb-shuffle-run-settled")
		expect(settled.find(".rb-shuffle-run-settled-tag").text()).toBe("Settled from Shuffle's record")
		expect(settled.text()).toMatch(/checked by ana at \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?!\.\d)/) // DE-9: no milliseconds
		// the settle time carries its UTC form on hover, like the start time
		expect(settled.find(".rb-shuffle-run-time").attributes("title")).toBe("2026-11-25T09:40:00.000Z")
		expect(settled.find(".rb-shuffle-run-status").text()).toBe("FINISHED")
		expect(settled.find(".rb-shuffle-run-status").classes()).toContain("tone-success")
	})

	it("says when a check found Shuffle's record final but only partly done", () => {
		const w = mount(ShuffleRunSummary, {
			props: { data: { shuffle_run: START, shuffle_checked: { final: true, shuffle_status: "FAILED", checked_by: "bo", checked_at: "2026-11-25T09:41:00+00:00" } } }
		})
		const p = w.find(".rb-shuffle-run-checked")
		expect(p.text()).toMatch(/^Checked in Shuffle by bo at .+: Shuffle said FAILED; its record can't settle this block\.$/)
		expect(p.find(".rb-shuffle-run-time").attributes("title")).toBe("2026-11-25T09:41:00.000Z")
		expect(w.find(".rb-shuffle-run-settled").exists()).toBe(false)
	})

	it("says CoPilot asked Shuffle to stop the run when abort_requested is set", () => {
		const w = mount(ShuffleRunSummary, { props: { data: { shuffle_run: START, abort_requested: true } } })
		expect(w.find(".rb-shuffle-run-abort").text()).toBe("CoPilot asked Shuffle to stop this run")
		expect(mount(ShuffleRunSummary, { props: { data: { shuffle_run: START } } }).find(".rb-shuffle-run-abort").exists()).toBe(false)
		// the flag alone is enough to show the section
		expect(mount(ShuffleRunSummary, { props: { data: { abort_requested: true } } }).find(".rb-shuffle-run-abort").exists()).toBe(true)
	})

	it("shows a long checked_by whole and markup in it as text", () => {
		const who = `<b>${"a".repeat(300)}</b>`
		const w = mount(ShuffleRunSummary, {
			props: { data: { shuffle_outcome: { checked_by: who, checked_at: "2026-11-25T09:40:00+00:00", shuffle_status: "FINISHED" } } }
		})
		expect(w.find(".rb-shuffle-run-settled-by").text()).toContain(who)
		expect(w.find("b").exists()).toBe(false)
		expect(w.html()).not.toContain("…")
	})
})
