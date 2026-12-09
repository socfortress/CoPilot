/**
 * SB-6D: "Recent runs of a Shuffle workflow" in the Data pane. A header naming the workflow and the server's flags
 * (more runs, listing cut, entries left out); one row per run newest first with its status pill (icon and word), its
 * times (local, UTC in the title), duration, whole execution id with Copy, an app refused inside a success, its steps on
 * request ("+ more steps not shown", "didn't list its steps") and its result in a scrolled tree ("Result cut at
 * 16 KB"). An empty listing says so; a failed or running block renders nothing (ResultViewer shows its error). Every
 * value is text, hidden characters marked; the source holds no v-html, ellipsis or line clamp.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ShuffleRecentRuns from "../ShuffleRecentRuns.vue"
import {
	APP_REFUSED_TEXT,
	LISTING_CUT_TAG,
	MORE_TAG,
	RESULT_CUT_TAG,
	RUNS_EMPTY_TEXT,
	RUNS_RATE_LIMITED,
	STEPS_UNLISTED_TEXT
} from "../shuffleRuns"
import { runsData } from "./fixtures/shuffleRuns"

const { writeClipboard } = vi.hoisted(() => ({ writeClipboard: vi.fn(async (_t: string) => true) }))
vi.mock("../clipboard", () => ({ writeClipboard }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const RLO = String.fromCharCode(0x202E)

function render(data: unknown) {
	return mount(ShuffleRecentRuns, { props: { data, label: "recent_runs_1" }, attachTo: document.body })
}

describe("shuffleRecentRuns (SB-6D)", () => {
	it("lists every run newest first with its pill, times, duration and whole execution id", async () => {
		const w = render(runsData())
		expect(w.find(".rb-srr-title").text()).toBe("2 recent run(s) of Enrich IP")
		const rows = w.findAll(".rb-srr-row")
		expect(rows.map(r => r.find(".rb-srr-pos").text())).toEqual(["Run 1", "Run 2"])
		const pill = rows[0].find(".rb-srr-row-head .rb-srr-pill")
		expect(pill.text()).toBe("Finished")
		expect(pill.classes()).toContain("tone-success")
		expect(pill.attributes("title")).toBe("FINISHED")
		expect(pill.find(".icon-stub").attributes("data-icon")).toBe("carbon:checkmark-filled")
		const aborted = rows[1].find(".rb-srr-row-head .rb-srr-pill")
		expect(aborted.text()).toBe("Aborted")
		expect(aborted.classes()).toContain("tone-error")
		const times = rows[0].findAll("time")
		expect(times[0].attributes("datetime")).toBe("2026-11-26T10:00:00.000Z")
		expect(times[0].attributes("title")).toBe("UTC 2026-11-26T10:00:00.000Z")
		expect(times[0].text()).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/) // DE-9: no milliseconds
		expect(rows[0].text()).toContain("Took 3.3 min")
		expect(rows[1].findAll("time")).toHaveLength(0)
		expect(rows[0].find(".rb-srr-exec code").text()).toBe("3f1c9a2e-7b1d-4c55-9a0e-1d2b3c4d5e6f")
		await rows[0].find(".rb-srr-exec button").trigger("click")
		await flushPromises()
		expect(writeClipboard).toHaveBeenCalledWith("3f1c9a2e-7b1d-4c55-9a0e-1d2b3c4d5e6f")
		expect(w.findAll(".rb-srr-row")[0].find(".rb-srr-copied").text()).toBe("copied")
		w.unmount()
	})

	it("tags more runs, a cut listing and the entries left out", () => {
		const w = render(runsData({ more: true, listing_truncated: true, dropped: 4 }))
		const tags = w.findAll(".rb-srr-head .rb-srr-tag").map(t => t.text())
		expect(tags).toEqual([MORE_TAG, LISTING_CUT_TAG, "4 entries left out"])
		const plain = render(runsData())
		expect(plain.findAll(".rb-srr-head .rb-srr-tag")).toHaveLength(0)
		w.unmount()
		plain.unmount()
	})

	it("says when an app refused inside a success", () => {
		const w = render(runsData())
		const rows = w.findAll(".rb-srr-row")
		expect(rows[0].text()).toContain(APP_REFUSED_TEXT)
		expect(rows[1].text()).not.toContain(APP_REFUSED_TEXT)
		w.unmount()
	})

	it("shows the steps on request, each with its label, app · action and pill", async () => {
		const data = runsData()
		data.runs[0] = { ...data.runs[0], steps_truncated: true, step_count: 30 }
		const w = render(data)
		const toggle = w.find(".rb-srr-row .rb-srr-toggle")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(toggle.text()).toBe("Steps (30)")
		expect(w.find(".rb-srr-step").exists()).toBe(false)
		await toggle.trigger("click")
		expect(w.find(".rb-srr-row .rb-srr-toggle").attributes("aria-expanded")).toBe("true")
		const steps = w.findAll(".rb-srr-step")
		expect(steps.map(s => s.find(".rb-srr-step-label").text())).toEqual(["Look up IP", "Open case"])
		expect(steps.map(s => s.find(".rb-srr-step-what").text())).toEqual(["OpenCTI · search", "TheHive 5 · create_case"])
		expect(steps.map(s => s.find(".rb-srr-pill").text())).toEqual(["Succeeded", "Failed"])
		expect(w.find(".rb-srr-row").text()).toContain("+ more steps not shown (of 30)")
		w.unmount()
	})

	it("says Shuffle didn't list a run's steps, with no toggle", () => {
		const w = render(runsData())
		const second = w.findAll(".rb-srr-row")[1]
		expect(second.text()).toContain(STEPS_UNLISTED_TEXT)
		expect(second.find(".rb-srr-toggle").exists()).toBe(false)
		w.unmount()
	})

	it("shows the result in a scrolled tree, tagged when the server cut it", () => {
		const data = runsData()
		data.runs[0] = { ...data.runs[0], result_truncated: true }
		const w = render(data)
		const box = w.find(".rb-srr-row .rb-srr-result")
		expect(box.exists()).toBe(true)
		expect(box.text()).toContain("verdict")
		expect(box.text()).toContain("benign")
		expect(w.findAll(".rb-srr-row")[0].text()).toContain(RESULT_CUT_TAG)
		expect(w.findAll(".rb-srr-row")[1].find(".rb-srr-result").exists()).toBe(false)
		w.unmount()
	})

	it("an empty listing says Shuffle has no runs of the workflow", () => {
		const w = render(runsData({ runs: [], count: 0 }))
		expect(w.find(".rb-srr-empty").text()).toBe(RUNS_EMPTY_TEXT)
		expect(w.find(".rb-srr-title").text()).toBe("Recent runs of Enrich IP")
		expect(w.text()).not.toContain("0 recent run(s)")
		expect(w.find(".rb-srr-row").exists()).toBe(false)
		w.unmount()
	})

	it("renders nothing for a failed or running block's data", () => {
		for (const d of [null, { error: RUNS_RATE_LIMITED }, {}]) {
			const w = render(d)
			expect(w.find(".rb-srr").exists()).toBe(false)
			w.unmount()
		}
	})

	it("marks hidden characters in a workflow name and a step label", async () => {
		const data = runsData({ workflow_name: `Enrich${RLO}PI` })
		data.runs[0] = { ...data.runs[0], steps: [{ label: `Look${RLO}up`, app: "OpenCTI", action: "search", status: "SUCCESS" }] }
		const w = render(data)
		expect(w.find(".rb-srr-title").text()).toBe("2 recent run(s) of Enrich⟨U+202E⟩PI")
		await w.find(".rb-srr-toggle").trigger("click")
		expect(w.find(".rb-srr-step-label").text()).toBe("Look⟨U+202E⟩up")
		expect(w.html()).not.toContain(RLO)
		w.unmount()
	})

	it("binds text only: no v-html, no ellipsis, no line clamp", () => {
		const src = readFileSync(join(__dirname, "..", "ShuffleRecentRuns.vue"), "utf8")
		expect(src).not.toContain("v-html")
		expect(src).not.toContain("line-clamp")
		expect(src).not.toContain("text-overflow")
	})
})
