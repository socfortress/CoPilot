/**
 * RB-39D: the run page's prompt card says, as the approvals queue does, that its question carries fetched (untrusted)
 * data: the awaiting prompt row's own `untrusted_inputs` (RB-39), read through the queue's untrustedRows and shown
 * with the queue's title and lead, above the answer options. No note without the field, or on a row that isn't waiting.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { PROMPT_TAINT_LEAD, PROMPT_TAINT_TITLE, promptQuestionTaint, untrustedRows } from "../approvalsQueue"
import NodeCards from "../NodeCards.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const ORIGIN = { question: { block_id: "fetch1", block_name: "agent_info_1", block_type: "agent_info" } }

function row(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "p1", node_type: "prompt", status: "awaiting_prompt", summary: "", data: { question: "Contain host?", options: ["Yes", "No"] }, ...over }
}

function ctx(names?: Record<string, string>) {
	return {
		...(names ? { runLabels: ref(names) } : {}),
		deciding: ref(null),
		respondPrompt: vi.fn(),
		runStatus: ref({ status: "awaiting_approval" }),
		approvalNotice: () => null,
		cancelRun: vi.fn()
	}
}

function render(result: PlaybookNodeRun, names?: Record<string, string>) {
	return mount(NodeCards, {
		props: { nodeId: "p1", result, risk: "prompt", untrusted: [], prompt: { question: "Contain host?", options: ["Yes", "No"] } },
		global: { provide: { [BuilderKey]: ctx(names) } }
	})
}

describe("nodeCards prompt card: the question's fetched data (RB-39D)", () => {
	it("an origin object shows the queue's note inside the prompt card, above the options", () => {
		const w = render(row({ untrusted_inputs: ORIGIN }))
		const note = w.find(".rb-prompt [data-test=untrusted-note]")
		expect(note.exists()).toBe(true)
		const text = note.text()
		expect(text).toContain(PROMPT_TAINT_TITLE)
		expect(text).toContain(PROMPT_TAINT_LEAD)
		expect(text).toContain("question")
		expect(text).toContain("agent_info_1")
		expect(text).toContain("(agent_info)")
		const actions = w.find(".rb-prompt-actions")
		expect(actions.exists()).toBe(true)
		expect(note.element.compareDocumentPosition(actions.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
		expect(w.findAll(".rb-prompt-actions button")).toHaveLength(2)
	})

	it("the legacy block-id form names the block id", () => {
		const w = render(row({ untrusted_inputs: { question: "fetch1" } }))
		const note = w.find("[data-test=untrusted-note]")
		expect(note.exists()).toBe(true)
		expect(note.text()).toContain("fetch1")
		expect(note.text()).toContain(PROMPT_TAINT_TITLE)
	})

	it.each([
		["absent", undefined],
		["null", null],
		["an empty object", {}],
		["an array", ["question"]],
		["a string", "question"]
	])("no note when the field is %s, and the options are still there", (_label, value) => {
		const result = row()
		if (value !== undefined) Object.assign(result, { untrusted_inputs: value })
		const w = render(result)
		expect(w.find("[data-test=untrusted-note]").exists()).toBe(false)
		expect(w.findAll(".rb-prompt-actions button")).toHaveLength(2)
	})

	it("a hidden character in a block name is shown as its marker, never raw", () => {
		const w = render(row({ untrusted_inputs: { question: { block_id: "fetch1", block_name: "agent‮info", block_type: "agent_info" } } }))
		const note = w.find("[data-test=untrusted-note]")
		expect(note.text()).toContain("agent⟨U+202E⟩info")
		expect(w.text()).not.toContain("‮")
	})

	it("the helper is the queue's own reading of the same field, and reads nothing on a row that isn't waiting", () => {
		for (const field of [ORIGIN, { question: "fetch1" }]) {
			const rows = promptQuestionTaint(row({ untrusted_inputs: field }))
			expect(rows.length).toBeGreaterThan(0)
			expect(rows).toEqual(untrustedRows({ untrusted_inputs: field }))
		}
		expect(promptQuestionTaint(row({ status: "ok", untrusted_inputs: ORIGIN }))).toEqual([])
		expect(promptQuestionTaint(null)).toEqual([])
		expect(promptQuestionTaint(undefined)).toEqual([])
	})

	it("a block given by id only (the fail-closed form) is named from the run's block names", () => {
		const w = render(row({ untrusted_inputs: { question: "p1" } }), { p1: "ask_analyst", fetch1: "agent_info_1" })
		const note = w.find("[data-test=untrusted-note]")
		expect(note.text()).toContain("ask_analyst")
		expect(note.text()).not.toContain("p1 ")
	})

	it("a name the row carries wins over the run's block names", () => {
		const w = render(row({ untrusted_inputs: ORIGIN }), { fetch1: "renamed_since" })
		const note = w.find("[data-test=untrusted-note]")
		expect(note.text()).toContain("agent_info_1")
		expect(note.text()).not.toContain("renamed_since")
	})

	it("the helper and the queue's reading take the same names table", () => {
		const names = { fetch1: "host_lookup" }
		const rows = promptQuestionTaint(row({ untrusted_inputs: { question: "fetch1" } }), names)
		expect(rows).toEqual([{ input: "question", source: "host_lookup" }])
		expect(rows).toEqual(untrustedRows({ untrusted_inputs: { question: "fetch1" } }, names))
		// the queue keeps its id when it has no names
		expect(untrustedRows({ untrusted_inputs: { question: "fetch1" } })).toEqual([{ input: "question", source: "fetch1" }])
	})
})
