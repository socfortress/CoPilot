/**
 * RB-5D / RB-6D: the prompt card's model. A frozen run (completed, failed, cancelled, interrupted) answers no prompt and
 * says why in the server's words; a run whose endpoint mode changed since launch (the run read, or a 409 mode_changed
 * refusal) shows the mode notice and disables the options; anything else is answerable. Pure.
 */
import type { ApprovalNotice } from "../approvalCard"
import { describe, expect, it } from "vitest"
import { MODE_CHANGED_TITLE } from "../approvalCard"
import {
	CANCELLED_PROMPT_TEXT,
	FAILED_PROMPT_TEXT,
	FINISHED_PROMPT_TEXT,
	INTERRUPTED_PROMPT_TEXT,
	MODE_CHANGED_PROMPT_FALLBACK,
	PROMPT_CLOSE_HINT,
	PROMPT_CLOSE_WHO,
	promptCardView
} from "../promptCard"

const MODE = "This run was launched with live endpoint actions, and endpoint actions are simulated now. Re-launch the playbook to act."
function refused(message: string): ApprovalNotice {
	return { kind: "closed", code: "mode_changed", message, rows: [] }
}

describe("promptCardView (RB-5D / RB-6D)", () => {
	it("a frozen run answers nothing, with the server's own text", () => {
		const cases: [string, string][] = [
			["completed", FINISHED_PROMPT_TEXT],
			["failed", FAILED_PROMPT_TEXT],
			["cancelled", CANCELLED_PROMPT_TEXT],
			["interrupted", INTERRUPTED_PROMPT_TEXT]
		]
		for (const [status, text] of cases) {
			const v = promptCardView({ runStatus: status })
			expect(v.answerable, status).toBe(false)
			expect(v.lockText, status).toBe(`${text}.`)
			expect(v.modeNotice, status).toBeNull()
		}
	})

	it("a completed, failed or cancelled status wins over a changed mode", () => {
		const cases: [string, string][] = [
			["failed", FAILED_PROMPT_TEXT],
			["completed", FINISHED_PROMPT_TEXT],
			["cancelled", CANCELLED_PROMPT_TEXT]
		]
		for (const [status, text] of cases) {
			const v = promptCardView({ runStatus: status, modeChanged: MODE, notice: refused(`${MODE} Nothing ran. ${PROMPT_CLOSE_HINT}`) })
			expect(v.answerable, status).toBe(false)
			expect(v.lockText, status).toBe(`${text}.`)
			expect(v.modeNotice, status).toBeNull()
		}
	})

	it("an interrupted run whose mode changed shows the mode notice, never the dead-end 'resume it first' line", () => {
		// the server never offers Resume while the mode changed (can_resume false), so cancelling is the only way out
		const v = promptCardView({ runStatus: "interrupted", modeChanged: MODE, canCancel: true })
		expect(v.answerable).toBe(false)
		expect(v.lockText).toBe("")
		expect(v.lockText).not.toContain("resume")
		expect(v.modeNotice).toEqual({ title: MODE_CHANGED_TITLE, message: MODE, hint: PROMPT_CLOSE_HINT, cancel: true, refused: false })
		const r = promptCardView({ runStatus: "interrupted", notice: refused(`${MODE} Nothing ran. ${PROMPT_CLOSE_HINT}`) })
		expect(r.lockText).toBe("")
		expect(r.modeNotice?.refused).toBe(true)
	})

	it("a mode_changed refusal kept for the block shows the 409's message, its trailing hint worded once by the card", () => {
		const msg = `${MODE} Nothing ran. ${PROMPT_CLOSE_HINT}`
		const v = promptCardView({ runStatus: "awaiting_approval", notice: refused(msg) })
		expect(v.answerable).toBe(false)
		expect(v.lockText).toBe("")
		expect(v.modeNotice).toEqual({ title: MODE_CHANGED_TITLE, message: `${MODE} Nothing ran.`, hint: PROMPT_CLOSE_HINT, cancel: true, refused: true })
	})

	it("a refusal with no message falls back to the run's text, else a fixed one", () => {
		expect(promptCardView({ runStatus: "awaiting_approval", modeChanged: MODE, notice: refused("  ") }).modeNotice).toEqual({
			title: MODE_CHANGED_TITLE,
			message: MODE,
			hint: PROMPT_CLOSE_HINT,
			cancel: true,
			refused: true
		})
		const fixed = promptCardView({ runStatus: "awaiting_approval", notice: refused("") }).modeNotice
		expect(MODE_CHANGED_PROMPT_FALLBACK.startsWith(fixed?.message ?? "-")).toBe(true)
		expect(fixed?.message).not.toContain(PROMPT_CLOSE_HINT)
		expect(fixed?.hint).toBe(PROMPT_CLOSE_HINT)
	})

	it("the run's own mode_changed disables the options and says how to close the prompt", () => {
		const v = promptCardView({ runStatus: "awaiting_approval", modeChanged: MODE })
		expect(v.answerable).toBe(false)
		expect(v.modeNotice).toEqual({ title: MODE_CHANGED_TITLE, message: MODE, hint: PROMPT_CLOSE_HINT, cancel: true, refused: false })
	})

	it("a caller the server doesn't let cancel the run is told who may close the prompt, with no Cancel offered", () => {
		const v = promptCardView({ runStatus: "awaiting_approval", modeChanged: MODE, canCancel: false })
		expect(v.modeNotice).toEqual({ title: MODE_CHANGED_TITLE, message: MODE, hint: PROMPT_CLOSE_WHO, cancel: false, refused: false })
		const r = promptCardView({ runStatus: "awaiting_approval", notice: refused(`${MODE} Nothing ran. ${PROMPT_CLOSE_HINT}`), canCancel: false })
		expect(r.modeNotice?.message).toBe(`${MODE} Nothing ran.`)
		expect(r.modeNotice?.hint).toBe(PROMPT_CLOSE_WHO)
		expect(r.modeNotice?.cancel).toBe(false)
	})

	it("an open run, or one not read yet, is answerable; another kind of notice changes nothing", () => {
		for (const s of [null, undefined, "awaiting_approval", "running"]) {
			expect(promptCardView({ runStatus: s, modeChanged: "  " })).toEqual({ answerable: true, lockText: "", modeNotice: null })
		}
		const other: ApprovalNotice = { kind: "closed", code: "target_changed", message: "x", rows: [] }
		expect(promptCardView({ runStatus: "awaiting_approval", notice: other }).answerable).toBe(true)
	})
})
