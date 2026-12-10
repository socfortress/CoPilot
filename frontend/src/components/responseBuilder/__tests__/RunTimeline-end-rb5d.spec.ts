/**
 * RB-5D / RB-6D: the run timeline says how a run ended when its status word can't: the status chip (icon + word) and
 * the server's fixed reason under the head; without an end notice it shows nothing more.
 */
import type { RunEndNotice } from "../blockView"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { ENGINE_FAILED_REASON, MODE_CHANGED_STOP_REASON, MODE_CHANGED_STOP_VIEW, RUN_STATUS_VIEW } from "../blockView"
import RunTimeline from "../RunTimeline.vue"

vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))

const NODES: PlaybookNodeRun[] = [
	{ node_id: "a", node_type: "agent_info", status: "ok", summary: "host found", started_at: "2026-11-23T10:00:01Z", finished_at: "2026-11-23T10:00:02Z" }
]

describe("runTimeline end notice (RB-5D / RB-6D)", () => {
	it("a failed run shows the Failed chip and the engine's reason", () => {
		const notice: RunEndNotice = { view: { ...RUN_STATUS_VIEW.failed }, reason: ENGINE_FAILED_REASON }
		const w = mount(RunTimeline, { props: { nodes: NODES, endNotice: notice } })
		const p = w.find("[data-test=timeline-end-notice]")
		expect(p.exists()).toBe(true)
		expect(p.attributes("role")).toBe("status")
		expect(p.find(".rb-status-chip").text()).toBe("Failed")
		expect(p.find(".rb-status-chip").classes()).toContain("tone-error")
		expect(p.text()).toContain(ENGINE_FAILED_REASON)
	})

	it("a run stopped by a changed endpoint mode shows the warning chip and its reason", () => {
		const w = mount(RunTimeline, { props: { nodes: NODES, endNotice: { view: { ...MODE_CHANGED_STOP_VIEW }, reason: MODE_CHANGED_STOP_REASON } } })
		const p = w.find("[data-test=timeline-end-notice]")
		expect(p.find(".rb-status-chip").text()).toBe("Stopped: endpoint mode changed")
		expect(p.find(".rb-status-chip").classes()).toContain("tone-warning")
		expect(p.text()).toContain(MODE_CHANGED_STOP_REASON)
	})

	it("without an end notice, nothing more is shown", () => {
		expect(mount(RunTimeline, { props: { nodes: NODES } }).find("[data-test=timeline-end-notice]").exists()).toBe(false)
		expect(mount(RunTimeline, { props: { nodes: NODES, endNotice: null } }).find("[data-test=timeline-end-notice]").exists()).toBe(false)
	})
})
