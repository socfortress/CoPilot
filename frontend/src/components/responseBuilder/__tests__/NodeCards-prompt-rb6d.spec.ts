/**
 * RB-5D / RB-6D: the prompt card. On an open run its options answer; on a run whose endpoint mode changed since launch
 * (the run read says so, or an answer was refused 409 mode_changed) its options are disabled under the mode notice, as
 * an approval card's Approve is; on a frozen run (an old failed run with the row still open included) they are
 * disabled and the server's reason is shown. The question and options are untrusted text, never markup.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { MODE_CHANGED_TITLE } from "../approvalCard"
import NodeCards from "../NodeCards.vue"
import { FAILED_PROMPT_TEXT, INTERRUPTED_PROMPT_TEXT, PROMPT_CLOSE_HINT, PROMPT_CLOSE_WHO } from "../promptCard"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const MODE = "This run was launched with live endpoint actions, and endpoint actions are simulated now. Re-launch the playbook to act."

function row(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "p1", node_type: "prompt", status: "awaiting_prompt", summary: "", ...over }
}

function ctx(runStatus: Record<string, unknown> | null, notice: ApprovalNotice | null = null, canCancelRun: boolean | null = null) {
	return {
		deciding: ref(null),
		respondPrompt: vi.fn(),
		runStatus: ref(runStatus),
		approvalNotice: (): ApprovalNotice | null => notice,
		cancelRun: vi.fn(),
		...(canCancelRun === null ? {} : { canCancelRun: ref(canCancelRun) })
	}
}

function render(c: ReturnType<typeof ctx>, prompt = { question: "Continue?", options: ["Yes", "No"] }) {
	return mount(NodeCards, { props: { nodeId: "p1", result: row(), risk: "prompt", untrusted: [], prompt }, global: { provide: { [BuilderKey]: c } } })
}

function options(w: ReturnType<typeof render>) {
	return w.findAll(".rb-prompt-actions button")
}

describe("nodeCards prompt card (RB-5D / RB-6D)", () => {
	it("on an open run the options answer", async () => {
		const c = ctx({ status: "awaiting_approval" })
		const w = render(c)
		expect(options(w)).toHaveLength(2)
		for (const b of options(w)) expect(b.attributes("disabled")).toBeUndefined()
		await options(w)[0].trigger("click")
		expect(c.respondPrompt).toHaveBeenCalledWith("p1", "Yes")
		expect(w.find("[data-test=prompt-mode-changed]").exists()).toBe(false)
		expect(w.find("[data-test=prompt-locked]").exists()).toBe(false)
	})

	it("with the run's mode_changed, the options are disabled under the mode notice and its close hint", async () => {
		const c = ctx({ status: "awaiting_approval", mode_changed: MODE })
		const w = render(c)
		for (const b of options(w)) expect(b.attributes("disabled")).toBeDefined()
		await options(w)[0].trigger("click")
		expect(c.respondPrompt).not.toHaveBeenCalled()
		const n = w.find("[data-test=prompt-mode-changed]")
		expect(n.attributes("role")).toBe("status")
		expect(n.text()).toContain(MODE_CHANGED_TITLE)
		expect(n.text()).toContain(MODE)
		expect(n.text()).toContain(PROMPT_CLOSE_HINT)
	})

	it("a mode_changed refusal kept for the block shows its message as an alert", () => {
		const msg = `${MODE} Nothing ran. ${PROMPT_CLOSE_HINT}`
		const w = render(ctx({ status: "awaiting_approval" }, { kind: "closed", code: "mode_changed", message: msg, rows: [] }))
		const n = w.find("[data-test=prompt-mode-changed]")
		expect(n.attributes("role")).toBe("alert")
		expect(n.text()).toContain(`${MODE} Nothing ran.`)
		// the server's trailing hint is said once, by the card's own close line
		expect(n.text().split(PROMPT_CLOSE_HINT)).toHaveLength(2)
		for (const b of options(w)) expect(b.attributes("disabled")).toBeDefined()
	})

	it("with can_cancel, the mode notice offers Cancel run, through the builder's confirmation", async () => {
		const c = ctx({ status: "awaiting_approval", mode_changed: MODE, can_cancel: true }, null, true)
		const w = render(c)
		expect(w.find("[data-test=prompt-close-hint]").text()).toBe(PROMPT_CLOSE_HINT)
		const b = w.find("[data-test=prompt-cancel-run]")
		expect(b.exists()).toBe(true)
		expect(b.text()).toContain("Cancel run")
		await b.trigger("click")
		expect(c.cancelRun).toHaveBeenCalledTimes(1)
		expect(c.respondPrompt).not.toHaveBeenCalled()
	})

	it("without can_cancel, no Cancel is offered and the notice says who may close the prompt", () => {
		const c = ctx({ status: "awaiting_approval", mode_changed: MODE, can_cancel: false }, null, false)
		const w = render(c)
		expect(w.find("[data-test=prompt-cancel-run]").exists()).toBe(false)
		expect(w.find("[data-test=prompt-close-hint]").text()).toBe(PROMPT_CLOSE_WHO)
		expect(w.text()).not.toContain(PROMPT_CLOSE_HINT)
	})

	it("an interrupted run whose mode changed shows the mode notice, not 'resume it first'", () => {
		const w = render(ctx({ status: "interrupted", mode_changed: MODE, can_cancel: true }, null, true))
		expect(w.find("[data-test=prompt-mode-changed]").exists()).toBe(true)
		expect(w.find("[data-test=prompt-locked]").exists()).toBe(false)
		expect(w.text()).not.toContain(INTERRUPTED_PROMPT_TEXT)
		expect(w.find("[data-test=prompt-cancel-run]").exists()).toBe(true)
		for (const b of options(w)) expect(b.attributes("disabled")).toBeDefined()
	})

	it("an old failed run with the prompt still open disables the options and says why", () => {
		const w = render(ctx({ status: "failed" }))
		for (const b of options(w)) expect(b.attributes("disabled")).toBeDefined()
		expect(w.find("[data-test=prompt-locked]").text()).toBe(`${FAILED_PROMPT_TEXT}.`)
		expect(w.find("[data-test=prompt-mode-changed]").exists()).toBe(false)
	})

	it("a run not read yet stays answerable (the server decides)", () => {
		const w = render(ctx(null))
		for (const b of options(w)) expect(b.attributes("disabled")).toBeUndefined()
	})

	it("the question and options are shown as text, never markup", () => {
		const w = render(ctx({ status: "awaiting_approval" }), { question: "<b>bold?</b>", options: ["<i>yes</i>"] })
		expect(w.find(".rb-prompt b").exists()).toBe(false)
		expect(w.find(".rb-prompt i:not(.icon-stub)").exists()).toBe(false)
		expect(w.text()).toContain("<b>bold?</b>")
		expect(w.text()).toContain("<i>yes</i>")
	})
})
