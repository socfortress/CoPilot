/**
 * RB-29D: a prompt answer the server couldn't save (503: RB-29's PROMPT_NOT_SAVED, or PROMPT_MAYBE_NOT_SAVED) is kept on
 * the prompt's card as an error notice, the server's message first, its options still enabled so the analyst can answer
 * again; never the 409 mode_changed closed notice. The run page's card (NodeCards) and the approvals queue's
 * (PromptQueueItem) read it through one model (promptCardView / promptQueueView).
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun, PlaybookPromptItem } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { promptQueueView } from "../approvalsQueue"
import NodeCards from "../NodeCards.vue"
import { FINISHED_PROMPT_TEXT, INTERRUPTED_PROMPT_TEXT, PROMPT_NOT_SAVED_TEXT, promptCardView } from "../promptCard"
import PromptQueueItem from "../PromptQueueItem.vue"
import { BACKEND_PROMPT_MAYBE_NOT_SAVED, BACKEND_PROMPT_NOT_SAVED } from "./fixtures/backendTexts"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const MODE = "This run was launched with live endpoint actions, and endpoint actions are simulated now. Re-launch the playbook to act."

function unsaved(message: string): ApprovalNotice {
	return { kind: "unsaved", message, rows: [] }
}

describe("promptCardView with an unsaved answer (RB-29D)", () => {
	it("keeps the prompt answerable and says the server's message", () => {
		expect(promptCardView({ runStatus: "awaiting_approval", notice: unsaved(BACKEND_PROMPT_NOT_SAVED) })).toEqual({
			answerable: true,
			lockText: "",
			modeNotice: null,
			errorText: BACKEND_PROMPT_NOT_SAVED
		})
		expect(promptCardView({ notice: unsaved(BACKEND_PROMPT_MAYBE_NOT_SAVED) }).errorText).toBe(BACKEND_PROMPT_MAYBE_NOT_SAVED)
	})

	it("an empty message claims nothing: no errorText, and the mirrored text is never put in its place", () => {
		const v = promptCardView({ runStatus: "awaiting_approval", notice: unsaved("  ") })
		expect(v.errorText).toBeUndefined()
		expect(v.answerable).toBe(true)
		expect(JSON.stringify(v)).not.toContain(PROMPT_NOT_SAVED_TEXT)
	})

	it("a frozen run's lock wins, and a changed mode keeps its own notice", () => {
		const done = promptCardView({ runStatus: "completed", notice: unsaved(BACKEND_PROMPT_NOT_SAVED) })
		expect(done).toEqual({ answerable: false, lockText: `${FINISHED_PROMPT_TEXT}.`, modeNotice: null })
		const mode = promptCardView({ runStatus: "awaiting_approval", modeChanged: MODE, notice: unsaved(BACKEND_PROMPT_NOT_SAVED) })
		expect(mode.answerable).toBe(false)
		expect(mode.modeNotice?.message).toBe(MODE)
		expect(mode.errorText).toBeUndefined()
	})

	it("an interrupted run keeps its lock text and still says the answer wasn't saved", () => {
		const v = promptCardView({ runStatus: "interrupted", notice: unsaved(BACKEND_PROMPT_NOT_SAVED) })
		expect(v.answerable).toBe(false)
		expect(v.lockText).toBe(`${INTERRUPTED_PROMPT_TEXT}.`)
		expect(v.errorText).toBe(BACKEND_PROMPT_NOT_SAVED)
	})

	it("no notice, or a mode_changed one, carries no errorText", () => {
		expect(promptCardView({ runStatus: "awaiting_approval" })).toEqual({ answerable: true, lockText: "", modeNotice: null })
		const closed: ApprovalNotice = { kind: "closed", code: "mode_changed", message: MODE, rows: [] }
		expect(promptCardView({ runStatus: "awaiting_approval", notice: closed }).errorText).toBeUndefined()
	})

	it("promptQueueView passes it through, and drops it when the caller can't answer", () => {
		const item = { needs_resume: false, mode_changed: null, can_answer: true }
		const v = promptQueueView(item, unsaved(BACKEND_PROMPT_NOT_SAVED))
		expect(v.answerable).toBe(true)
		expect(v.errorText).toBe(BACKEND_PROMPT_NOT_SAVED)
		expect(promptQueueView({ ...item, can_answer: false }, unsaved(BACKEND_PROMPT_NOT_SAVED)).errorText).toBeUndefined()
	})
})

function row(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "p1", node_type: "prompt", status: "awaiting_prompt", summary: "", ...over }
}

describe("nodeCards: an unsaved answer on the run page's prompt card (RB-29D)", () => {
	function render(notice: ApprovalNotice | null) {
		const c = {
			deciding: ref(null),
			respondPrompt: vi.fn(),
			runStatus: ref({ status: "awaiting_approval" }),
			approvalNotice: (): ApprovalNotice | null => notice,
			cancelRun: vi.fn()
		}
		const w = mount(NodeCards, {
			props: { nodeId: "p1", result: row(), risk: "prompt", untrusted: [], prompt: { question: "Continue?", options: ["Yes", "No"] } },
			global: { provide: { [BuilderKey]: c } }
		})
		return { w, c }
	}

	it("shows the server's message as an alert and keeps the options enabled to answer again", async () => {
		const { w, c } = render(unsaved(BACKEND_PROMPT_NOT_SAVED))
		const n = w.find("[data-test=prompt-unsaved]")
		expect(n.exists()).toBe(true)
		expect(n.attributes("role")).toBe("alert")
		expect(n.text()).toBe(BACKEND_PROMPT_NOT_SAVED)
		expect(w.find("[data-test=prompt-mode-changed]").exists()).toBe(false)
		const options = w.findAll(".rb-prompt-actions button")
		expect(options).toHaveLength(2)
		for (const b of options) expect(b.attributes("disabled")).toBeUndefined()
		await options[0].trigger("click")
		expect(c.respondPrompt).toHaveBeenCalledWith("p1", "Yes")
	})

	it("a message with a hidden character shows its marker, as text", () => {
		const { w } = render(unsaved("Not\u202E saved <b>x</b>"))
		const n = w.find("[data-test=prompt-unsaved]")
		expect(n.text()).toContain("⟨U+202E⟩")
		expect(n.find("b").exists()).toBe(false)
	})

	it("no notice shows nothing", () => {
		expect(render(null).w.find("[data-test=prompt-unsaved]").exists()).toBe(false)
	})
})

describe("promptQueueItem: an unsaved answer on the approvals queue's card (RB-29D)", () => {
	function item(over: Partial<PlaybookPromptItem> = {}): PlaybookPromptItem {
		return {
			kind: "prompt",
			run_id: "run_9f2c",
			node_id: "p1",
			node_type: "prompt",
			node_name: "ask_analyst",
			playbook_name: "Triage",
			alert_id: 42,
			customer_code: "acme",
			requested_by: "ana",
			self_requested: false,
			simulated: false,
			awaiting_since: "2026-11-24T10:00:00Z",
			question: "Isolate the host?",
			options: ["Yes", "No"],
			untrusted_inputs: null,
			can_answer: true,
			needs_resume: false,
			mode_changed: null,
			...over
		}
	}
	function render(notice: ApprovalNotice | null) {
		const answer = vi.fn()
		const ctx = { approvalsQueue: { deciding: ref(null), promptNotice: () => notice, answer }, openRun: vi.fn() }
		const w = mount(PromptQueueItem, { props: { item: item(), scope: "decidable", receivedAt: Date.now() }, global: { provide: { [BuilderKey]: ctx } } })
		return { w, answer }
	}

	it("shows the server's message as an alert and keeps the options enabled to answer again", async () => {
		const { w, answer } = render(unsaved(BACKEND_PROMPT_MAYBE_NOT_SAVED))
		const n = w.find("[data-test=prompt-unsaved]")
		expect(n.attributes("role")).toBe("alert")
		expect(n.text()).toBe(BACKEND_PROMPT_MAYBE_NOT_SAVED)
		expect(w.find("[data-test=prompt-mode-changed]").exists()).toBe(false)
		const options = w.findAll("[data-test=prompt-option]")
		for (const b of options) expect(b.attributes("disabled")).toBeUndefined()
		await options[1].trigger("click")
		expect(answer).toHaveBeenCalledWith(expect.objectContaining({ run_id: "run_9f2c", node_id: "p1" }), "No")
	})

	it("no notice shows nothing", () => {
		expect(render(null).w.find("[data-test=prompt-unsaved]").exists()).toBe(false)
	})
})
