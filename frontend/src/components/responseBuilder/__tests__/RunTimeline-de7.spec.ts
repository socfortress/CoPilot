/**
 * DE-7 in the run timeline: a logic block's row carries its sentence (the map the debugger hands in), under its name;
 * without the map, and on other rows, nothing changes.
 */
import type { BlockSentence } from "../blockSentence"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import { blockSentence } from "../blockSentence"
import RunTimeline from "../RunTimeline.vue"
import { DECISION, LABELS } from "./fixtures/logicBlocks"

const NODES: PlaybookNodeRun[] = [
	{ node_id: "d1", node_type: "decision", status: "ok", summary: "true", started_at: "2026-11-23T10:00:01Z", finished_at: "2026-11-23T10:00:02Z" },
	{ node_id: "c1", node_type: "alert_comment", status: "ok", summary: "comment posted", started_at: "2026-11-23T10:00:03Z", finished_at: "2026-11-23T10:00:04Z" }
]

function sentences(): Map<string, BlockSentence> {
	const s = blockSentence(DECISION, { value: { node: "vt_1", path: "malicious" }, operator: "greater_than", compare: "0" }, LABELS, {})
	return new Map(s ? [["d1", s]] : [])
}

describe("de-7 RunTimeline sentence", () => {
	it("the Decision's row shows its sentence; the comment's row shows none", () => {
		const w = mount(RunTimeline, { props: { nodes: NODES, labels: { d1: "decision_1", c1: "comment_1" }, sentences: sentences() } })
		const rows = w.findAll(".rb-tl-item")
		const decision = rows.find(r => r.text().includes("decision_1"))
		const comment = rows.find(r => r.text().includes("comment_1"))
		expect(decision?.find("[data-test=timeline-sentence]").text()).toBe("If vt_1 · malicious is greater than “0”")
		expect(decision?.find("[data-test=block-sentence]").classes()).toContain("rb-sent--row")
		expect(comment?.find("[data-test=timeline-sentence]").exists()).toBe(false)
	})

	it("the sentence and its toggle sit beside the role=button row, never inside it; a click on the sentence selects", async () => {
		const long = blockSentence(DECISION, { value: { node: "vt_1", path: "x".repeat(300) }, operator: "is_present" }, LABELS, {})
		const w = mount(RunTimeline, { props: { nodes: NODES, labels: { d1: "decision_1" }, sentences: new Map(long ? [["d1", long]] : []) } })
		expect(w.find("[data-test=timeline-sentence] button").exists()).toBe(true)
		expect(w.findAll("[role=button] button")).toHaveLength(0)
		expect(w.findAll("[role=button] [data-test=timeline-sentence]")).toHaveLength(0)
		await w.find("[data-test=timeline-sentence] .rb-sent-body").trigger("click")
		expect(w.emitted("select")).toEqual([["d1"]])
	})

	it("without the map, no row has a sentence", () => {
		const w = mount(RunTimeline, { props: { nodes: NODES } })
		expect(w.find("[data-test=timeline-sentence]").exists()).toBe(false)
		expect(w.findAll(".rb-tl-row")).toHaveLength(2)
	})

	it("the sentence's toggle doesn't select the row", async () => {
		const long = blockSentence(DECISION, { value: { node: "vt_1", path: "x".repeat(300) }, operator: "is_present" }, LABELS, {})
		const w = mount(RunTimeline, { props: { nodes: NODES, labels: { d1: "decision_1" }, sentences: new Map(long ? [["d1", long]] : []) } })
		await w.find("[data-test=timeline-sentence] button").trigger("click")
		expect(w.emitted("select")).toBeUndefined()
		await w.find(".rb-tl-row").trigger("click")
		expect(w.emitted("select")).toEqual([["d1"]])
	})
})
