/**
 * RB-9D: one open prompt in the approvals queue: the question as text (markup never parsed), the fetched-data warning
 * only when the question echoes a bound value (naming its block), each option a button answering through the queue
 * (the prompt's own run), the options disabled with the mode notice when the endpoint mode changed, an interrupted
 * run's lock with the resume hint, the fixed line for a prompt the caller can't answer, Open run, the alert link and
 * the customer; nothing truncated.
 */
import type { PlaybookPromptItem } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import AlertLink from "../AlertLink.vue"
import { PROMPT_NOT_ANSWERABLE, PROMPT_QUEUE_CLOSE_HINT, PROMPT_RESUME_HINT, PROMPT_TAINT_TITLE } from "../approvalsQueue"
import { INTERRUPTED_PROMPT_TEXT, PROMPT_CLOSE_HINT } from "../promptCard"
import PromptQueueItem from "../PromptQueueItem.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean, loading: Boolean, size: String, type: String, secondary: Boolean },
		emits: ["click"],
		setup: (p, { slots, emit, attrs }) => () =>
			h(
				"button",
				{ class: "n-button-stub", "data-test": attrs["data-test"], disabled: p.disabled, "data-loading": p.loading ? "yes" : "no", onClick: () => emit("click") },
				slots.default?.()
			)
	})
}))

function prompt(over: Partial<PlaybookPromptItem> = {}): PlaybookPromptItem {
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

function render(item: PlaybookPromptItem, o: { notice?: unknown; deciding?: unknown } = {}) {
	const answer = vi.fn()
	const openRun = vi.fn()
	const ctx = {
		approvalsQueue: { deciding: ref(o.deciding ?? null), promptNotice: () => o.notice ?? null, answer },
		openRun
	}
	const w = mount(PromptQueueItem, { props: { item, scope: "decidable", receivedAt: Date.now() }, global: { provide: { [BuilderKey]: ctx } } })
	return { w, answer, openRun }
}

function options(w: ReturnType<typeof render>["w"]) {
	return w.findAll("[data-test=\"prompt-option\"]")
}

describe("promptQueueItem (RB-9D)", () => {
	it("shows the question as text: markup is never parsed", () => {
		const { w } = render(prompt({ question: "Block <img src=x onerror=alert(1)> now?" }))
		expect(w.find("img").exists()).toBe(false)
		expect(w.find("[data-test=\"prompt-question\"]").text()).toContain("<img src=x onerror=alert(1)>")
	})

	it("warns of fetched data only when the question echoes a bound value, naming its block", () => {
		expect(render(prompt()).w.find("[data-test=\"untrusted-note\"]").exists()).toBe(false)
		const { w } = render(prompt({ untrusted_inputs: { question: { block_id: "b1", block_name: "vt_lookup", block_type: "virustotal" } } }))
		const note = w.find("[data-test=\"untrusted-note\"]")
		expect(note.text()).toContain(PROMPT_TAINT_TITLE)
		expect(note.text()).toContain("vt_lookup")
		expect(note.text()).toContain("virustotal")
	})

	it("answers through the queue with the clicked option", async () => {
		const { w, answer } = render(prompt())
		expect(options(w).map(b => b.text())).toEqual(["Yes", "No"])
		await options(w)[1].trigger("click")
		expect(answer).toHaveBeenCalledWith(expect.objectContaining({ run_id: "run_9f2c", node_id: "p1" }), "No")
	})

	it("disables the options with the mode notice when the endpoint mode changed", () => {
		const { w } = render(prompt({ mode_changed: "Endpoint actions are now <b>live</b>." }))
		expect(options(w).every(b => b.attributes("disabled") !== undefined)).toBe(true)
		const n = w.find("[data-test=\"prompt-mode-changed\"]")
		expect(n.attributes("role")).toBe("status")
		expect(n.text()).toContain("Endpoint actions are now <b>live</b>.")
		expect(n.find("b").exists()).toBe(false)
		// no Cancel on the queue card: it sends the analyst to the run page and says who can cancel
		expect(n.text()).toContain(PROMPT_QUEUE_CLOSE_HINT)
		expect(n.text()).not.toContain(PROMPT_CLOSE_HINT)
	})

	it("a kept mode_changed refusal is said as an alert", () => {
		const { w } = render(prompt(), { notice: { kind: "closed", code: "mode_changed", message: "Changed.", rows: [] } })
		expect(w.find("[data-test=\"prompt-mode-changed\"]").attributes("role")).toBe("alert")
		expect(options(w).every(b => b.attributes("disabled") !== undefined)).toBe(true)
	})

	it("says to resume an interrupted run", () => {
		const { w } = render(prompt({ needs_resume: true }))
		const lock = w.find("[data-test=\"prompt-locked\"]").text()
		expect(lock).toContain(INTERRUPTED_PROMPT_TEXT)
		expect(lock).toContain(PROMPT_RESUME_HINT)
		expect(w.find("[data-test=\"prompt-needs-resume\"]").exists()).toBe(true)
		expect(options(w).every(b => b.attributes("disabled") !== undefined)).toBe(true)
	})

	it("says who may answer a prompt this caller can't", () => {
		const { w } = render(prompt({ can_answer: false }))
		expect(w.find("[data-test=\"prompt-locked\"]").text()).toBe(PROMPT_NOT_ANSWERABLE)
		expect(options(w).every(b => b.attributes("disabled") !== undefined)).toBe(true)
	})

	it("shows the answering option's spinner and waits while any decision is in flight", () => {
		const { w } = render(prompt(), { deciding: { runId: "run_9f2c", nodeId: "p1", kind: "respond", option: "Yes" } })
		expect(options(w)[0].attributes("data-loading")).toBe("yes")
		expect(options(w)[1].attributes("data-loading")).toBe("no")
		expect(options(w).every(b => b.attributes("disabled") !== undefined)).toBe(true)
	})

	it("opens the run, links the alert, and names the customer and run in full", async () => {
		const { w, openRun } = render(prompt({ customer_code: "acme-holdings-international" }))
		await w.find("[data-test=\"prompt-open-run\"]").trigger("click")
		expect(openRun).toHaveBeenCalledWith("run_9f2c")
		expect(w.findComponent(AlertLink).exists()).toBe(true)
		expect(w.text()).toContain("#42")
		expect(w.find("[data-test=\"prompt-customer\"]").text()).toBe("acme-holdings-international")
		expect(w.text()).toContain("run_9f2c")
		expect(w.html()).not.toMatch(/ellipsis|line-clamp/)
	})
})
