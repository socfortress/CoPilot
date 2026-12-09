/**
 * SB-7D: Shuffle read blocks in a bounded for-each, as pure functions. Which blocks may loop (a Shuffle read block yes;
 * a Shuffle write, change or generic workflow block, "Recent runs" and a change block never, each with the server's own
 * text), the Advanced tab's note, a for-each Shuffle block's result as a view (rows in item order, an item kept whole,
 * the server's counts, the cap note, earlier attempts without their org reference), the recovery card's reason for no
 * Check in Shuffle, and the three SB-7 validation codes treated as cross-block.
 */
import type { IdentityNode } from "../playbookIdentity"
import type { PlaybookNodeRun, PlaybookValidationIssue } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { recoveryCardView } from "../runRecovery"
import {
	CHANGE_NO_LOOP_TEXT,
	FOREACH_ITEMS_CUT,
	FOREACH_NOT_CHECKABLE,
	foreachCountsText,
	foreachNote,
	foreachRefusal,
	isShuffleForeachResult,
	isShuffleForeachType,
	RUN_CAP_REACHED,
	RUNS_IN_FOREACH_TEXT,
	SHUFFLE_FOREACH_NOTE,
	SHUFFLE_IN_FOREACH_TEXT,
	shuffleForeachView
} from "../shuffleForeach"
import { CROSS_BLOCK_CODES, issueBasis, liveServerIssues } from "../validationIssues"

const SB7_CODES = ["shuffle_foreach_too_many_items", "shuffle_foreach_items_capped", "shuffle_foreach_run_budget"]

function row(index: number, over: Record<string, unknown> = {}): Record<string, unknown> {
	return { index, item: `item-${index}`, status: "ok", execution_id: `EXEC-${index}`, result: { n: index }, error: null, ...over }
}

describe("foreachRefusal / foreachNote (SB-7D)", () => {
	it("refuses a Shuffle write, change or generic workflow block with the server's text", () => {
		for (const type of ["shuffle_action_write", "shuffle_action_change", "shuffle_workflow_write", "shuffle_workflow_change", "shuffle_workflow"]) {
			expect(foreachRefusal(type, "read")).toBe(SHUFFLE_IN_FOREACH_TEXT)
		}
		expect(SHUFFLE_IN_FOREACH_TEXT).toBe("Only a Shuffle read block can run inside a for-each (at most 10 items).")
	})

	it("refuses Recent runs of a Shuffle workflow, and a change block", () => {
		expect(foreachRefusal("shuffle_workflow_runs", "read")).toBe(RUNS_IN_FOREACH_TEXT)
		expect(foreachRefusal("velociraptor_quarantine", "change")).toBe(CHANGE_NO_LOOP_TEXT)
		expect(CHANGE_NO_LOOP_TEXT).toBe("A change block can't loop over a list — it runs once.")
	})

	it("lets Shuffle read blocks, datastore reads and writes, and plain read or write blocks loop", () => {
		for (const [type, risk] of [
			["shuffle_action_read", "read"],
			["shuffle_workflow_read", "read"],
			["shuffle_datastore_read", "read"],
			["shuffle_datastore_write", "write"],
			["virustotal_ioc", "read"],
			["alert_comment", "write"]
		]) {
			expect(foreachRefusal(type, risk)).toBeNull()
		}
	})

	it("gives the 10-items note for the two Shuffle read types only", () => {
		expect(SHUFFLE_FOREACH_NOTE).toBe("At most 10 items; each item is one Shuffle app run of the run's 10")
		expect(foreachNote("shuffle_action_read")).toBe(SHUFFLE_FOREACH_NOTE)
		expect(foreachNote("shuffle_workflow_read")).toBe(SHUFFLE_FOREACH_NOTE)
		// SB-9: a datastore read or write has its own 25-item note (datastoreForeach-sb9d.spec.ts)
		for (const type of ["shuffle_action_write", "shuffle_datastore_delete", "shuffle_workflow_runs", "virustotal_ioc", null]) expect(foreachNote(type)).toBeNull()
		expect(foreachNote("shuffle_datastore_read")).not.toBe(SHUFFLE_FOREACH_NOTE)
		expect(isShuffleForeachType("shuffle_action_read")).toBe(true)
		expect(isShuffleForeachType("shuffle_action_change")).toBe(false)
	})
})

describe("shuffleForeachView (SB-7D)", () => {
	it("lists rows in item order, whatever order the server sent", () => {
		const v = shuffleForeachView({ count: 3, ok: 3, failed: 0, runs: [row(2), row(0), row(1)] })
		expect(v?.rows.map(r => r.index)).toEqual([0, 1, 2])
		expect(v?.rows.map(r => r.position)).toEqual([1, 2, 3])
		expect(v?.rows[0]).toMatchObject({ item: "item-0", status: "ok", statusWord: "OK", tone: "success", executionId: "EXEC-0", result: { n: 0 } })
	})

	it("keeps a 500-character item whole and flags it shortened", () => {
		const long = "a".repeat(500)
		const v = shuffleForeachView({ runs: [row(0, { item: long, item_truncated: true }), row(1)] })
		expect(v?.rows[0].item).toBe(long)
		expect(v?.rows[0].item.length).toBe(500)
		expect(v?.rows[0].itemTruncated).toBe(true)
		expect(v?.rows[1].itemTruncated).toBe(false)
	})

	it("reads an unknown status as error, and keeps a not_sent row's error verbatim", () => {
		const v = shuffleForeachView({
			runs: [row(0, { status: "exploded", result: null, error: "boom" }), row(1, { status: "not_sent", execution_id: null, result: null, error: RUN_CAP_REACHED })]
		})
		expect(v?.rows[0]).toMatchObject({ status: "error", statusWord: "Error", error: "boom" })
		expect(v?.rows[1]).toMatchObject({ status: "not_sent", statusWord: "Not sent", error: RUN_CAP_REACHED, executionId: null })
	})

	it("falls back to the item's start record for its execution id, and drops a malformed one", () => {
		const v = shuffleForeachView({
			runs: [row(0, { execution_id: null, status: "interrupted" }), row(1, { execution_id: "../x" }), row(2, { execution_id: "A".repeat(65) })],
			shuffle_item_runs: [
				{ item: 0, execution_id: "START-0", started_at: "2026-11-26T10:00:00Z" },
				{ item: 1, execution_id: "../x" }
			]
		})
		expect(v?.rows.map(r => r.executionId)).toEqual(["START-0", null, null])
		expect(v?.started).toEqual([{ item: 0, executionId: "START-0", startedAt: "2026-11-26T10:00:00Z" }])
	})

	it("drops a row with an index out of range", () => {
		const v = shuffleForeachView({ runs: [row(0), row(10), row(-1), { ...row(1), index: true }, row(9)] })
		expect(v?.rows.map(r => r.index)).toEqual([0, 9])
	})

	it("keeps item_cap only when well typed", () => {
		expect(shuffleForeachView({ runs: [], item_cap: { limit: 10, total: 14, note: FOREACH_ITEMS_CUT } })?.itemCap).toEqual({ limit: 10, total: 14, note: FOREACH_ITEMS_CUT })
		expect(shuffleForeachView({ runs: [], item_cap: { limit: "10", total: 14, note: "x" } })?.itemCap).toBeNull()
		expect(shuffleForeachView({ runs: [], item_cap: { limit: 10, total: 14 } })?.itemCap).toBeNull()
		expect(shuffleForeachView({ runs: [], item_cap: [10, 14] })?.itemCap).toBeNull()
	})

	it("says every item was left unsent by the run's app-run cap only when every row is", () => {
		const capped = (i: number) => row(i, { status: "not_sent", execution_id: null, result: null, error: RUN_CAP_REACHED })
		expect(shuffleForeachView({ runs: [capped(0), capped(1)] })?.allRunCapped).toBe(true)
		expect(shuffleForeachView({ runs: [capped(0), row(1)] })?.allRunCapped).toBe(false)
		expect(shuffleForeachView({ runs: [capped(0), row(1, { status: "not_sent", error: "Not sent: the block stopped before this item" })] })?.allRunCapped).toBe(false)
		expect(shuffleForeachView({ runs: [] })?.allRunCapped).toBe(false)
	})

	it("keeps earlier attempts' attempt, item and execution id in order, never their org or workflow", () => {
		const v = shuffleForeachView({
			previous_shuffle_item_runs: [
				{ item: 0, attempt: 0, execution_id: "OLD-0", started_at: "2026-11-26T09:00:00Z", org_ref: "ORG-SECRET", workflow_id: "WF-SECRET" },
				{ item: 1, attempt: 0, execution_id: "OLD-1", org_ref: "ORG-SECRET" },
				{ item: 1, attempt: -1, execution_id: "BAD-ATTEMPT" },
				{ item: 12, attempt: 1, execution_id: "BAD-ITEM" },
				{ item: 0, attempt: 10_001, execution_id: "BAD-HIGH" },
				{ item: 0, attempt: 1, execution_id: "../x" },
				{ item: 2, attempt: 1, execution_id: "OLD-2" }
			]
		})
		expect(v?.previous.map(p => [p.attempt, p.item, p.executionId])).toEqual([
			[0, 0, "OLD-0"],
			[0, 1, "OLD-1"],
			[1, 2, "OLD-2"]
		])
		const json = JSON.stringify(v)
		expect(json).not.toContain("ORG-SECRET")
		expect(json).not.toContain("WF-SECRET")
		expect(json).not.toContain("org_ref")
		expect(json).not.toContain("workflow_id")
	})

	it("gives null for data without runs, item runs or earlier attempts", () => {
		expect(shuffleForeachView({ status: "SUCCESS", execution_id: "E1" })).toBeNull()
		expect(shuffleForeachView({ count: 2, ok: 2, failed: 0, items: [], results: [] })).toBeNull()
		expect(shuffleForeachView(null)).toBeNull()
		expect(shuffleForeachView([row(0)])).toBeNull()
	})

	it("reads the counts as the server sent them, never recomputed", () => {
		const v = shuffleForeachView({ count: 7, ok: 5, failed: 1, not_sent: 3, runs: [row(0)] })
		expect(v && foreachCountsText(v)).toBe("Ran for 7 · 5 ok · 1 failed · 3 not sent")
		const partial = shuffleForeachView({ count: "7", ok: 1, runs: [row(0)] })
		expect(partial && foreachCountsText(partial)).toBe("1 ok")
	})
})

describe("isShuffleForeachResult mirrors runs.py shuffle_outcome_checkable (SB-7D)", () => {
	it("is true for a Shuffle run block whose data holds item runs, or results and count", () => {
		expect(isShuffleForeachResult("shuffle_action_read", { shuffle_item_runs: [] })).toBe(true)
		expect(isShuffleForeachResult("shuffle_workflow_read", { results: [], count: 0 })).toBe(true)
	})

	it("is false for a plain Shuffle result, a non-Shuffle block, or results without count", () => {
		expect(isShuffleForeachResult("shuffle_action_write", { status: "SUCCESS", execution_id: "E1" })).toBe(false)
		expect(isShuffleForeachResult("shuffle_action_read", { status: "SUCCESS" })).toBe(false)
		expect(isShuffleForeachResult("shuffle_action_read", { results: [] })).toBe(false)
		expect(isShuffleForeachResult("format", { shuffle_item_runs: [] })).toBe(false)
		expect(isShuffleForeachResult("shuffle_action_read", null)).toBe(false)
	})
})

describe("recovery card: no Check in Shuffle for a for-each Shuffle block (SB-7D)", () => {
	function interrupted(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
		return {
			node_id: "s1",
			node_type: "shuffle_action_read",
			status: "interrupted",
			summary: "",
			data: { shuffle_item_runs: [{ item: 0, execution_id: "E-0" }], restarted: true },
			can_settle: true,
			settle_outcomes: ["rerun", "skip"],
			...over
		}
	}

	it("gives the server's reason for an interrupted for-each read, with no check offered", () => {
		const v = recoveryCardView(interrupted(), { risk: "read", runStatus: "interrupted" })
		expect(v.notCheckable).toBe(FOREACH_NOT_CHECKABLE)
		expect(v.checkShuffle).toBe(false)
		expect(v.show).toBe(true)
	})

	it("gives '' for a single Shuffle block and for a row without its type", () => {
		const single = interrupted({ node_type: "shuffle_action_write", data: { may_have_run: true } })
		expect(recoveryCardView(single, { risk: "write" }).notCheckable).toBe("")
		const { node_type: _t, ...untyped } = interrupted()
		expect(recoveryCardView(untyped, { risk: "read" }).notCheckable).toBe("")
	})
})

describe("the three SB-7 validation codes are cross-block (SB-7D)", () => {
	function n(id: string, over: Partial<IdentityNode["data"]> = {}): IdentityNode {
		return { id, position: { x: 0, y: 0 }, data: { def: { type: "shuffle_action_read", inputs: [] }, bindings: {}, ...over } }
	}
	function issue(code: string): PlaybookValidationIssue {
		return { code, message: `server text for ${code}`, severity: "warning", node_id: "a", input: null }
	}

	it("are in CROSS_BLOCK_CODES", () => {
		for (const code of SB7_CODES) expect(CROSS_BLOCK_CODES.has(code)).toBe(true)
	})

	it("stay live only while the whole graph is unchanged: editing the list block drops them", () => {
		const list = n("b", { def: { type: "format", inputs: [] }, bindings: { value1: "1,2,3" } })
		const reader = n("a", { foreach: { node: "b", path: "items" } })
		const before = [reader, list]
		const rec = { source: "validate" as const, issues: SB7_CODES.map(issue), basis: issueBasis(before, []) }
		expect(liveServerIssues(rec, issueBasis(before, [])).map(i => i.issue.code)).toEqual(SB7_CODES)
		// the anchor (a) is unchanged; only the list block's input moved
		const after = [reader, n("b", { def: { type: "format", inputs: [] }, bindings: { value1: "1,2" } })]
		expect(liveServerIssues(rec, issueBasis(after, []))).toEqual([])
		// a server text is kept as the server sent it
		expect(liveServerIssues(rec, issueBasis(before, []))[0].issue.message).toBe("server text for shuffle_foreach_too_many_items")
	})
})
