/**
 * SB-3D: the pure half of "Check in Shuffle". The readers of a Shuffle block's start record, settle note, partial check
 * and abort flag copy only what is shown (never the org reference or workflow id), and the recovery card offers the
 * check only as the server does: on an interrupted block and on an error that may have run, never Re-run / Skip on an
 * error, and an answer's note keeps the card visible after the server stops offering the check.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { recoveryCardView } from "../runRecovery"
import {
	SHUFFLE_CHECK_DETAIL,
	SHUFFLE_CHECK_UNAVAILABLE,
	shuffleAbortRequested,
	shuffleCheckedRecord,
	shuffleOutcomeRecord,
	shuffleStartRecord
} from "../shuffle"
import { innerRows } from "../subplaybookRuns"

const START = {
	execution_id: "3f2a-91bc-ffee",
	workflow_id: "wf-helper-123",
	org_ref: "org:7d1e2a",
	kind: "action",
	risk: "write",
	started_at: "2026-11-25T09:30:00+00:00",
	app_id: "app-1",
	app: "TheHive 5",
	action: "create_case"
}

describe("shuffleStartRecord", () => {
	it("copies the execution, start time, kind, risk and names, never the org reference or workflow id", () => {
		const v = shuffleStartRecord({ shuffle_run: START })
		expect(v).toEqual({
			executionId: "3f2a-91bc-ffee",
			startedAt: "2026-11-25T09:30:00+00:00",
			kind: "action",
			risk: "write",
			app: "TheHive 5",
			action: "create_case",
			workflowName: null
		})
		expect(JSON.stringify(v)).not.toContain("org:7d1e2a")
		expect(JSON.stringify(v)).not.toContain("wf-helper-123")
	})

	it("reads a workflow's name, and an unknown risk as null", () => {
		const v = shuffleStartRecord({ shuffle_run: { ...START, kind: "workflow", risk: "explode", workflow_name: "Contain host" } })
		expect(v?.kind).toBe("workflow")
		expect(v?.risk).toBeNull()
		expect(v?.workflowName).toBe("Contain host")
	})

	it("is null without a well-formed execution id or record", () => {
		expect(shuffleStartRecord(null)).toBeNull()
		expect(shuffleStartRecord({})).toBeNull()
		expect(shuffleStartRecord({ shuffle_run: "x" })).toBeNull()
		expect(shuffleStartRecord({ shuffle_run: { ...START, execution_id: "../../etc" } })).toBeNull()
		expect(shuffleStartRecord({ shuffle_run: { ...START, execution_id: "x".repeat(65) } })).toBeNull()
		expect(shuffleStartRecord({ shuffle_run: { ...START, execution_id: 42 } })).toBeNull()
	})
})

describe("shuffleOutcomeRecord, shuffleCheckedRecord and shuffleAbortRequested", () => {
	it("reads who settled the block from Shuffle's record, when, and what Shuffle said", () => {
		const data = { shuffle_outcome: { checked_by: "ana", checked_at: "2026-11-25T09:40:00+00:00", shuffle_status: "FINISHED", previous_status: "interrupted" } }
		expect(shuffleOutcomeRecord(data)).toEqual({ checkedBy: "ana", checkedAt: "2026-11-25T09:40:00+00:00", shuffleStatus: "FINISHED" })
		expect(shuffleOutcomeRecord({ shuffle_outcome: { checked_by: "", shuffle_status: "FINISHED" } })).toBeNull()
		expect(shuffleOutcomeRecord({ shuffle_outcome: { checked_by: "ana" } })).toBeNull()
		expect(shuffleOutcomeRecord(null)).toBeNull()
	})

	it("reads a partial final check only when it says final", () => {
		const note = { final: true, shuffle_status: "FAILED", checked_by: "bo", checked_at: "2026-11-25T09:41:00+00:00" }
		expect(shuffleCheckedRecord({ shuffle_checked: note })).toEqual({ checkedBy: "bo", checkedAt: "2026-11-25T09:41:00+00:00", shuffleStatus: "FAILED" })
		expect(shuffleCheckedRecord({ shuffle_checked: { ...note, final: false } })).toBeNull()
		expect(shuffleCheckedRecord({ shuffle_checked: { ...note, final: "true" } })).toBeNull()
		expect(shuffleCheckedRecord({})).toBeNull()
	})

	it("abort is set only by a literal true", () => {
		expect(shuffleAbortRequested({ abort_requested: true })).toBe(true)
		expect(shuffleAbortRequested({ abort_requested: "true" })).toBe(false)
		expect(shuffleAbortRequested({})).toBe(false)
		expect(shuffleAbortRequested(null)).toBe(false)
	})
})

function row(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "s1",
		node_type: "shuffle_action_write",
		status: "error",
		summary: "",
		data: { may_have_run: true, timed_out: true, timeout_seconds: 300 },
		...over
	}
}

describe("recoveryCardView with Check in Shuffle", () => {
	it("shows an error the server offers to check, with the check alone (no Re-run, no Skip, no settle note)", () => {
		const v = recoveryCardView(row({ can_check_shuffle: true, can_settle: true, settle_outcomes: ["rerun", "skip"] }), {
			risk: "write",
			runStatus: "completed"
		})
		expect(v.show).toBe(true)
		expect(v.checkShuffle).toBe(true)
		expect(v.rerun).toBe(false)
		expect(v.skip).toBe(false)
		expect(v.note).toBe("")
		expect(v.detail).toBe(SHUFFLE_CHECK_DETAIL)
		expect(v.headline).toBe("Outcome unknown — it may have run in Shuffle")
		expect(v.cause).toBe("It timed out after 300s.")
	})

	it("hides an error the server doesn't offer, unless a check's answer is still shown", () => {
		expect(recoveryCardView(row(), { risk: "write" }).show).toBe(false)
		expect(recoveryCardView(row({ can_check_shuffle: false }), { risk: "write" }).show).toBe(false)
		const noted = recoveryCardView(row({ can_check_shuffle: false }), { risk: "write", hasCheckNote: true })
		expect(noted.show).toBe(true)
		expect(noted.checkShuffle).toBe(false)
		// without the button, the card names no button: it says the check is no longer offered
		expect(noted.detail).toBe(SHUFFLE_CHECK_UNAVAILABLE)
		expect(noted.detail).not.toBe(SHUFFLE_CHECK_DETAIL)
	})

	it("an interrupted Shuffle block keeps Re-run / Skip and offers the check beside them", () => {
		const v = recoveryCardView(row({ status: "interrupted", can_check_shuffle: true, can_settle: true, settle_outcomes: ["rerun", "skip"] }), {
			risk: "write",
			runStatus: "interrupted"
		})
		expect(v.show).toBe(true)
		expect(v.rerun).toBe(true)
		expect(v.skip).toBe(true)
		expect(v.checkShuffle).toBe(true)
		expect(v.detail).toContain("Check in Shuffle reads Shuffle's own record first.")
	})

	it("an interrupted block of a finished run says Check in Shuffle can still settle it", () => {
		const v = recoveryCardView(row({ status: "interrupted", can_check_shuffle: true }), { risk: "write", runStatus: "completed" })
		expect(v.note).toContain("Check in Shuffle can still settle it from Shuffle's record.")
		const plain = recoveryCardView(row({ status: "interrupted" }), { risk: "write", runStatus: "completed" })
		expect(plain.checkShuffle).toBe(false)
		expect(plain.note).toContain("Check its target yourself.")
	})
})

describe("recoveryCardView: Shuffle wording", () => {
	it("an error that may have run names Shuffle, never the endpoint, whatever its risk", () => {
		for (const risk of ["change", "write", "read"]) {
			const v = recoveryCardView(row({ can_check_shuffle: true }), { risk })
			expect(v.headline).toBe("Outcome unknown — it may have run in Shuffle")
			expect(v.headline).not.toContain("endpoint")
		}
		const plain = recoveryCardView(row({ can_check_shuffle: true, data: {} }), { risk: "change" })
		expect(plain.headline).toBe("Shuffle run ended with an error")
	})
})

describe("subplaybook inner rows (SB-3)", () => {
	const opts = { typeLabels: {}, riskOf: () => "write", names: {} }
	it("an inner error the server offers to check carries the card; one it doesn't stays an attention row", () => {
		const offered = innerRows([{ run: row({ node_id: "sp/x", can_check_shuffle: true }), blockId: "sp", path: [], synthetic: false, deferred: false }], opts)
		expect(offered[0].hasCard).toBe(true)
		const plain = innerRows([{ run: row({ node_id: "sp/x" }), blockId: "sp", path: [], synthetic: false, deferred: false }], opts)
		expect(plain[0].hasCard).toBe(false)
	})

	it("an inner error keeps its card while a check's answer is shown, after the server stops offering the check", () => {
		const ir = { run: row({ node_id: "sp/x", can_check_shuffle: false }), blockId: "sp", path: [], synthetic: false, deferred: false }
		const noted = innerRows([ir], { ...opts, hasCheckNote: id => id === "sp/x" })
		expect(noted[0].hasCard).toBe(true)
		expect(noted[0].attention).toBe(false)
		expect(innerRows([ir], { ...opts, hasCheckNote: () => false })[0].hasCard).toBe(false)
		// a note never gives a card to a block that isn't an error
		const done = innerRows([{ ...ir, run: row({ node_id: "sp/x", status: "ok" }) }], { ...opts, hasCheckNote: () => true })
		expect(done[0].hasCard).toBe(false)
	})
})
