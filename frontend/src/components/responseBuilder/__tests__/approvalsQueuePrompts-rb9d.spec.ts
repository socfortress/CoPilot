/**
 * RB-9D: the queue's open prompts as a pure model: read without trusting their shape (each once, only prompts with a
 * run, node and type, only string options, the question whole), `prompt_count` (else counted), `prompts_truncated`;
 * the approvals' read unchanged by them; the fetched-data rows; the card's state by RB-6D's rules; the empty line and
 * the count wording.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookPromptItem } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { MODE_CHANGED_TITLE } from "../approvalCard"
import {
	approvalsEmptyText,
	DECIDABLE_EMPTY,
	DECIDABLE_EMPTY_CHANGES,
	MINE_EMPTY,
	PROMPT_NOT_ANSWERABLE,
	PROMPT_QUEUE_CLOSE_HINT,
	promptBadgeLabel,
	promptCountText,
	promptQueueView,
	QUEUE_TRUNCATED_EMPTY,
	readApprovals,
	readPrompts,
	untrustedRows
} from "../approvalsQueue"
import { INTERRUPTED_PROMPT_TEXT, PROMPT_CLOSE_HINT } from "../promptCard"

function prompt(over: Record<string, unknown> = {}): Record<string, unknown> {
	return {
		kind: "prompt",
		run_id: "r1",
		node_id: "p1",
		node_type: "prompt",
		node_name: "ask_analyst",
		playbook_name: "Triage",
		alert_id: 7,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: true,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		question: "  Isolate host?\nIt beaconed.  ",
		options: ["Yes", "No"],
		untrusted_inputs: null,
		can_answer: true,
		needs_resume: false,
		mode_changed: null,
		...over
	}
}

function item(over: Partial<PlaybookPromptItem> = {}): PlaybookPromptItem {
	return { ...readPrompts({ prompts: [prompt()] }).prompts[0], ...over }
}

describe("readPrompts", () => {
	it("keeps the server's order, lists each prompt once, and skips approvals and rows without ids", () => {
		const read = readPrompts({
			prompts: [
				prompt(),
				prompt({ node_id: "p2" }),
				prompt(),
				prompt({ kind: "approval", node_id: "p3" }),
				prompt({ run_id: "" }),
				prompt({ node_type: null }),
				"nope",
				prompt({ kind: undefined, node_id: "p4" })
			]
		})
		expect(read.prompts.map(p => p.node_id)).toEqual(["p1", "p2", "p4"])
	})

	it("keeps only string options in order, the question whole, and strict flags", () => {
		const [p] = readPrompts({
			prompts: [prompt({ options: ["Yes", 3, null, "No", { a: 1 }], can_answer: "true", needs_resume: 1, self_requested: true, alert_id: 2.5 })]
		}).prompts
		expect(p.options).toEqual(["Yes", "No"])
		expect(p.question).toBe("  Isolate host?\nIt beaconed.  ")
		expect(p.can_answer).toBe(false)
		expect(p.needs_resume).toBe(false)
		expect(p.self_requested).toBe(true)
		expect(p.alert_id).toBeNull()
		expect(readPrompts({ prompts: [prompt({ question: 42 })] }).prompts[0].question).toBe("")
	})

	it("uses prompt_count, else counts what can be answered, and reads prompts_truncated strictly", () => {
		const two = [prompt(), prompt({ node_id: "p2", can_answer: false })]
		expect(readPrompts({ prompts: two, prompt_count: 5, prompts_truncated: true })).toMatchObject({ promptCount: 5, promptsTruncated: true })
		expect(readPrompts({ prompts: two, prompt_count: -1 }).promptCount).toBe(1)
		expect(readPrompts({ prompts: two, prompt_count: 1.5 }).promptCount).toBe(1)
		expect(readPrompts({ prompts: two, prompt_count: "3" }).promptCount).toBe(1)
		expect(readPrompts({ prompts: two, prompts_truncated: "yes" }).promptsTruncated).toBe(false)
		expect(readPrompts(null)).toEqual({ prompts: [], promptCount: 0, promptsTruncated: false })
	})

	it("leaves the approvals' read unchanged", () => {
		const body = { approvals: [], empty_reason: null, truncated: false }
		expect(readApprovals({ ...body, prompts: [prompt()], prompt_count: 1, prompts_truncated: true })).toEqual(readApprovals(body))
	})
})

describe("untrustedRows on a prompt", () => {
	it("names the block the question came from, as an origin object or a bare id", () => {
		expect(untrustedRows(item({ untrusted_inputs: { question: { block_id: "b1", block_name: "vt_lookup", block_type: "virustotal" } } }))).toEqual([
			{ input: "question", source: "vt_lookup", blockType: "virustotal" }
		])
		expect(untrustedRows(item({ untrusted_inputs: { question: "fetch1" } }))).toEqual([{ input: "question", source: "fetch1" }])
		expect(untrustedRows(item())).toEqual([])
	})
})

describe("promptQueueView", () => {
	it("is answerable on an open prompt the caller may answer", () => {
		expect(promptQueueView(item(), null)).toEqual({ answerable: true, lockText: "", modeNotice: null })
	})

	it("says to resume an interrupted run", () => {
		const v = promptQueueView(item({ needs_resume: true }), null)
		expect(v.answerable).toBe(false)
		expect(v.lockText).toBe(`${INTERRUPTED_PROMPT_TEXT}.`)
	})

	it("disables the options with the mode notice when the mode changed", () => {
		const v = promptQueueView(item({ mode_changed: "Endpoint actions are now live." }), null)
		expect(v.answerable).toBe(false)
		expect(v.modeNotice).toMatchObject({ title: MODE_CHANGED_TITLE, message: "Endpoint actions are now live.", refused: false, hint: PROMPT_QUEUE_CLOSE_HINT })
		// the queue card has no Cancel and doesn't know can_cancel: it never tells the caller to cancel from here
		expect(v.modeNotice?.cancel).toBe(false)
		expect(v.modeNotice?.hint).not.toBe(PROMPT_CLOSE_HINT)
	})

	it("a kept 409 mode_changed refusal wins and is said as a refusal", () => {
		const notice: ApprovalNotice = { kind: "closed", code: "mode_changed", message: `Changed mode. ${PROMPT_CLOSE_HINT}`, rows: [] }
		const v = promptQueueView(item({ mode_changed: "older text" }), notice)
		expect(v.modeNotice).toMatchObject({ refused: true, message: "Changed mode.", hint: PROMPT_QUEUE_CLOSE_HINT, cancel: false })
		expect(promptQueueView(item(), notice).answerable).toBe(false)
	})

	it("says who may answer a prompt the caller can't", () => {
		expect(promptQueueView(item({ can_answer: false }), null)).toEqual({ answerable: false, lockText: PROMPT_NOT_ANSWERABLE, modeNotice: null })
	})
})

describe("approvalsEmptyText", () => {
	it("says no change is waiting on the decidable tab only with prompts listed and no reason of the server", () => {
		const p = [item()]
		expect(approvalsEmptyText({ emptyReason: null, truncated: false, prompts: p }, "decidable")).toBe(DECIDABLE_EMPTY_CHANGES)
		expect(approvalsEmptyText({ emptyReason: null, truncated: false, prompts: [] }, "decidable")).toBe(DECIDABLE_EMPTY)
		expect(approvalsEmptyText({ emptyReason: "Your role can't decide endpoint changes", truncated: false, prompts: p }, "decidable")).toBe(
			"Your role can't decide endpoint changes"
		)
		expect(approvalsEmptyText({ emptyReason: null, truncated: true, prompts: p }, "decidable")).toBe(QUEUE_TRUNCATED_EMPTY)
		expect(approvalsEmptyText({ emptyReason: null, truncated: false, prompts: p }, "mine")).toBe(MINE_EMPTY)
	})
})

describe("prompt count wording", () => {
	it("words the count and the badge's name", () => {
		expect(promptCountText(1)).toBe("1 prompt")
		expect(promptCountText(3)).toBe("3 prompts")
		expect(promptBadgeLabel(1, false)).toBe("1 prompt waiting for your answer")
		expect(promptBadgeLabel(4, false)).toBe("4 prompts waiting for your answer")
		expect(promptBadgeLabel(200, true)).toBe("more than 200 prompts waiting for your answer")
	})

	it("promptCountText says N+ when the server listed only the newest", () => {
		expect(promptCountText(200, true)).toBe("200+ prompts")
		expect(promptCountText(1, false)).toBe("1 prompt")
		expect(promptCountText(0, true)).toBe("0 prompts")
	})
})
