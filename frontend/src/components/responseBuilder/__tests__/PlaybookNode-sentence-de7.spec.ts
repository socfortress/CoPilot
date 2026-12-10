/**
 * DE-7 on the block card: a logic block's summary line is its sentence ("If vt_1 · … is greater than “0”"), its select
 * rows read by their labels (never "greater_than"), the overview hides the sentence, a Join reads "Runs when any
 * incoming branch arrives", any other block has no sentence, and a reopened run that kept no inputs claims none.
 */
import type { PlaybookBinding, PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import PlaybookNode from "../PlaybookNode.vue"
import { COMMENT, DECISION, JOIN, LABELS } from "./fixtures/logicBlocks"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i") })
}))

function card(def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>, opts: { zoom?: number; result?: PlaybookNodeRun | null } = {}) {
	return mount(PlaybookNode, {
		props: {
			id: "d1",
			data: { def, bindings, result: opts.result ?? null },
			nodeLabels: LABELS,
			entities: { ip: "10.0.0.1" },
			zoom: opts.zoom ?? 1
		}
	})
}

const MALICIOUS = { value: { node: "vt_1", path: "last_analysis_stats.malicious" }, operator: "greater_than", compare: "0" }

describe("de-7 PlaybookNode sentence", () => {
	it("a Decision card reads as a sentence, and its Condition row by its label", () => {
		const w = card(DECISION, MALICIOUS)
		const line = w.find("[data-test=pb-sentence]")
		expect(line.exists()).toBe(true)
		expect(line.text()).toBe("If vt_1 · last_analysis_stats.malicious is greater than “0”")
		expect(line.findAll("bdi.rb-sent-op").length).toBe(2)
		const rows = w.findAll(".pb-in").map(r => r.text())
		expect(rows.some(r => r.includes("Condition") && r.includes("is greater than"))).toBe(true)
		expect(w.text()).not.toContain("greater_than")
	})

	it("the overview hides the sentence", () => {
		expect(card(DECISION, MALICIOUS, { zoom: 0.3 }).find("[data-test=pb-sentence]").exists()).toBe(false)
	})

	it("a Join card reads its fixed sentence; a non-logic card has none", () => {
		expect(card(JOIN, {}).find("[data-test=pb-sentence]").text()).toBe("Runs once every incoming branch has settled, if any reached it")
		expect(card(COMMENT, { body: "hello" }).find("[data-test=pb-sentence]").exists()).toBe(false)
	})

	it("a reopened run that kept no inputs shows no sentence", () => {
		const result: PlaybookNodeRun = { node_id: "d1", node_type: "decision", status: "ok", summary: "true" }
		const w = card(DECISION, {}, { result })
		expect(w.find("[data-test=pb-sentence]").exists()).toBe(false)
		expect(w.text()).toContain("Inputs are not stored with a reopened run")
	})

	it("a hidden character in an operand raises the card's warning line", () => {
		const w = card(DECISION, { value: { entity: "ip" }, operator: "equals", compare: "a‮b" })
		expect(w.find(".pb-hidden-warn").exists()).toBe(true)
		expect(w.find("[data-test=pb-sentence]").text()).toContain("⟨U+202E⟩")
	})
})
