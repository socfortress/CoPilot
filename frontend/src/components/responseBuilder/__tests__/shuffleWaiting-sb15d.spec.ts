/**
 * SB-15D: a Shuffle workflow parked at a User Input step. The predicates mirror backend domain/shuffle.py
 * `waiting_for_input`; a waiting write or change reads "Waiting for User Input in Shuffle" (warning, icon plus word) and a
 * read stopped at one "Stopped at User Input", never "Interrupted — may have run", "Failed" or a timeout; the run's
 * end toast is a warning that names the wait.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { inFlightLabel, resultStatusView, statusView } from "../blockView"
import { runDoneView } from "../runState"
import {
	isShuffleStoppedAtInput,
	isShuffleWaiting,
	isWaitingStepStatus,
	onlyWaitsForShuffleInput,
	RUN_WAITING_INPUT,
	STOPPED_AT_INPUT_VIEW,
	WAITING_INPUT_SUMMARY,
	WAITING_INPUT_VIEW,
	waitingInputIds
} from "../shuffleWaiting"

const WAITING = { may_have_run: true, execution_id: "e-1", steps: [{ label: "ask", status: "WAITING" }], shuffle_waiting: true }

function nr(node_id: string, status: PlaybookNodeRun["status"], data?: unknown): PlaybookNodeRun {
	return { node_id, node_type: "shuffle_workflow_write", status, summary: "", data }
}

describe("isShuffleWaiting (backend waiting_for_input)", () => {
	it("is true for an interrupted block flagged shuffle_waiting", () => {
		expect(isShuffleWaiting("interrupted", WAITING)).toBe(true)
		expect(isShuffleWaiting("interrupted", { shuffle_waiting: true, shuffle_checked: { final: false } })).toBe(true)
	})

	it("is false once a check settled it or found it final, for another status, a non-boolean flag or a non-object", () => {
		expect(isShuffleWaiting("interrupted", { ...WAITING, shuffle_outcome: { shuffle_status: "FINISHED" } })).toBe(false)
		expect(isShuffleWaiting("interrupted", { ...WAITING, shuffle_checked: { final: true } })).toBe(false)
		expect(isShuffleWaiting("error", WAITING)).toBe(false)
		expect(isShuffleWaiting("interrupted", { shuffle_waiting: "true" })).toBe(false)
		expect(isShuffleWaiting("interrupted", [WAITING])).toBe(false)
		expect(isShuffleWaiting("interrupted", null)).toBe(false)
		expect(isShuffleWaiting("interrupted", undefined)).toBe(false)
	})
})

describe("isShuffleStoppedAtInput and isWaitingStepStatus", () => {
	it("is true only for an error flagged shuffle_stopped_at_input", () => {
		expect(isShuffleStoppedAtInput("error", { shuffle_stopped_at_input: true, abort_requested: true })).toBe(true)
		expect(isShuffleStoppedAtInput("interrupted", { shuffle_stopped_at_input: true })).toBe(false)
		expect(isShuffleStoppedAtInput("error", { shuffle_stopped_at_input: 1 })).toBe(false)
		expect(isShuffleStoppedAtInput("error", [])).toBe(false)
	})

	it("reads WAITING in any case, trimmed", () => {
		expect(isWaitingStepStatus("WAITING")).toBe(true)
		expect(isWaitingStepStatus(" waiting ")).toBe(true)
		expect(isWaitingStepStatus("SUCCESS")).toBe(false)
		expect(isWaitingStepStatus(null)).toBe(false)
	})

	it("lists the waiting blocks and says when the interrupted ones all wait", () => {
		const nodes = [nr("a", "ok"), nr("w", "interrupted", WAITING)]
		expect(waitingInputIds(nodes)).toEqual(["w"])
		expect(onlyWaitsForShuffleInput(nodes)).toBe(true)
		expect(onlyWaitsForShuffleInput([...nodes, nr("t", "interrupted", { may_have_run: true, timed_out: true })])).toBe(false)
		expect(onlyWaitsForShuffleInput([nr("a", "ok")])).toBe(false)
		expect(onlyWaitsForShuffleInput(null)).toBe(false)
	})
})

describe("statusView (SB-15D)", () => {
	it("a waiting write reads Waiting for User Input in Shuffle, warning, help-filled", () => {
		const v = statusView("interrupted", WAITING)
		expect(v).toEqual({ word: "Waiting for User Input in Shuffle", icon: "carbon:help-filled", tone: "warning" })
		expect(v).toEqual({ ...WAITING_INPUT_VIEW })
		for (const bad of ["may have run", "Failed", "timed out", "Interrupted"]) expect(v.word).not.toContain(bad)
		expect(resultStatusView({ status: "interrupted", data: WAITING })).toEqual(v)
	})

	it("a read stopped at a User Input step reads Stopped at User Input, warning", () => {
		const v = statusView("error", { shuffle_stopped_at_input: true, abort_requested: true })
		expect(v).toEqual({ word: "Stopped at User Input", icon: "carbon:warning-alt", tone: "warning" })
		expect(v).toEqual({ ...STOPPED_AT_INPUT_VIEW })
		expect(v.word).not.toContain("Waiting")
	})

	it("leaves every other interrupted or error block as it was", () => {
		expect(statusView("interrupted", { may_have_run: true }).word).toBe("Interrupted — may have run")
		expect(statusView("interrupted", { ...WAITING, shuffle_outcome: {} }).word).toBe("Interrupted — may have run")
		expect(statusView("error", { may_have_run: true }).word).toBe("Error — may have run")
		expect(statusView("error").word).toBe("Error")
	})

	it("the timeline's in-flight label of a waiting block names the wait", () => {
		expect(inFlightLabel("interrupted", WAITING)).toBe("waiting for User Input in Shuffle")
		expect(inFlightLabel("interrupted", { may_have_run: true })).toBe("interrupted")
	})
})

describe("runDoneView (SB-15D)", () => {
	it("an interrupted run whose only interrupted block waits is a warning naming the wait", () => {
		const nodes = [nr("a", "ok"), { ...nr("w", "interrupted", WAITING), error: RUN_WAITING_INPUT, summary: WAITING_INPUT_SUMMARY }]
		const v = runDoneView({ dry_run: false, status: "interrupted", nodes, node_count: 2, simulated: false })
		expect(v.type).toBe("warning")
		expect(v.text).toContain("waiting for a User Input answer in Shuffle")
		expect(v.text).not.toContain("interrupted")
	})

	it("any other interrupted run still reads 'interrupted' (DE-9: in the vocabulary's warning tone, as its chip)", () => {
		const nodes = [nr("w", "interrupted", WAITING), nr("t", "interrupted", { timed_out: true })]
		const v = runDoneView({ dry_run: false, status: "interrupted", nodes, node_count: 2, simulated: false })
		expect(v.type).toBe("warning")
		expect(v.text.startsWith("Run interrupted")).toBe(true)
		expect(v.text).not.toContain("User Input")
	})
})
