/**
 * runState (D26, D27): whether the open run is simulated (its banner and badges) and what the poller does with
 * each answer: keep a live run polled, settle a few reads after a decision, then stop. Pure; nothing mounted.
 */
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	CHANGE_NODE_TYPES,
	DECISION_SETTLE_POLLS,
	isSimulatedNode,
	isSimulatedRun,
	MAX_POLL_FAILURES,
	MAX_SETTLE_POLLS,
	pollDelay,
	pollRetryDelay,
	pollVerdict,
	runBanners,
	runDoneText,
	runDoneView,
	SIMULATED_RUN_LIVE_TEXT,
	SIMULATED_RUN_TEXT,
	simulationState,
	unconfirmedChanges
} from "../runState"

function node(status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: `n-${status}`, node_type: "agent_info", status, summary: "", ...over }
}

function run(status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[], over: Partial<PlaybookRunStatusResponse> = {}): PlaybookRunStatusResponse {
	return { success: true, run_id: "r1", status, dry_run: false, mode: "live", simulated: false, node_count: nodes.length, ok_count: 0, nodes, ...over }
}

describe("pollVerdict", () => {
	it("keeps a running run, or any run with a block still running, live", () => {
		expect(pollVerdict(run("running", []), 0)).toBe("poll")
		expect(pollVerdict(run("completed", [], { in_flight: 1 }), 0)).toBe("poll")
		expect(pollVerdict(run("cancelled", [], { in_flight: 1 }), 0)).toBe("poll")
		// no in_flight from the server: counted from the blocks
		expect(pollVerdict(run("completed", [node("running")]), 0)).toBe("poll")
	})

	it("stops on a finished run", () => {
		for (const s of ["completed", "failed", "cancelled", "interrupted"] as const) {
			expect(pollVerdict(run(s, [node("ok")], { in_flight: 0 }), 0)).toBe("stop")
			// a decision's settle reads never re-read a run that has ended
			expect(pollVerdict(run(s, [node("ok")], { in_flight: 0 }), 0, DECISION_SETTLE_POLLS)).toBe("stop")
		}
	})

	it("waits for an open decision, but settles the reads that follow a decision", () => {
		for (const open of ["awaiting_approval", "awaiting_prompt"] as const) {
			const st = run("awaiting_approval", [node(open)])
			expect(pollVerdict(st, 0)).toBe("stop")
			expect(pollVerdict(st, 0, DECISION_SETTLE_POLLS)).toBe("settle")
			expect(pollVerdict(st, DECISION_SETTLE_POLLS - 1, DECISION_SETTLE_POLLS)).toBe("settle")
			expect(pollVerdict(st, DECISION_SETTLE_POLLS, DECISION_SETTLE_POLLS)).toBe("stop")
		}
	})

	it("settles a run row a deny or withdraw left awaiting with nothing open, for a bounded number of reads", () => {
		const st = run("awaiting_approval", [node("withdrawn"), node("pending")])
		expect(pollVerdict(st, 0)).toBe("settle")
		expect(pollVerdict(st, MAX_SETTLE_POLLS - 1)).toBe("settle")
		expect(pollVerdict(st, MAX_SETTLE_POLLS)).toBe("stop")
	})
})

describe("pollDelay", () => {
	it("is fast at first, then backs off", () => {
		expect(pollDelay(0)).toBe(800)
		expect(pollDelay(3)).toBe(800)
		expect(pollDelay(4)).toBe(1500)
		expect(pollDelay(11)).toBe(1500)
		expect(pollDelay(12)).toBe(3000)
	})
})

describe("simulated runs (D26)", () => {
	it("a simulated run has exactly the amber banner; a live run none", () => {
		expect(runBanners({ simulated: true })).toEqual([{ kind: "simulated-run", text: "Simulated run — no endpoint was changed" }])
		expect(SIMULATED_RUN_TEXT).toBe("Simulated run — no endpoint was changed")
		expect(runBanners({ simulated: false })).toEqual([])
		expect(runBanners(undefined)).toEqual([])
		expect(runBanners(null)).toEqual([])
	})

	it("only `simulated === true` counts, for the run and for a block", () => {
		expect(isSimulatedRun({ simulated: true })).toBe(true)
		expect(isSimulatedRun({})).toBe(false)
		expect(isSimulatedNode({ data: { simulated: true } })).toBe(true)
		expect(isSimulatedNode({ data: { simulated: "true" } })).toBe(false)
		expect(isSimulatedNode({ data: null })).toBe(false)
		expect(isSimulatedNode({ data: [true] })).toBe(false)
	})

	it("the run-done text marks a simulated run", () => {
		expect(runDoneText(run("completed", [node("ok")], { simulated: true }))).toBe("Run completed (simulated) — 1/1 with results")
		expect(runDoneText(run("completed", [node("ok", { data: { dry_run: true } })], { dry_run: true }))).toBe("Dry run finished — 1/1 would run")
	})
})

// The run's `simulated` flag is set at launch, but each change action reads the switch again when it runs: only
// the change actions' own results can prove "no endpoint was changed".
describe("simulation proven by each change action's own result", () => {
	const quarantine = (status: PlaybookNodeRun["status"], data: unknown) => node(status, { node_id: "q1", node_type: "velociraptor_quarantine", data })

	it("a run launched simulated whose quarantine ran without data.simulated never claims nothing changed", () => {
		const st = run("completed", [quarantine("ok", { hostname: "h1", action: "quarantine" })], { simulated: true, mode: "simulated" })
		expect(simulationState(st)).toBe("simulated-live")
		expect(unconfirmedChanges(st.nodes)).toEqual(["q1"])
		const banners = runBanners(st)
		expect(banners).toEqual([{ kind: "simulated-run-live", text: SIMULATED_RUN_LIVE_TEXT }])
		expect(banners.some(b => b.text.includes("no endpoint was changed"))).toBe(false)
		expect(runDoneText(st)).not.toContain("(simulated)")
		expect(runDoneView(st).type).toBe("warning")
	})

	it("faked change actions, and changes not run yet, keep the amber claim; an error or interruption without the flag doesn't", () => {
		expect(simulationState(run("completed", [quarantine("ok", { simulated: true })], { simulated: true }))).toBe("simulated")
		for (const status of ["awaiting_approval", "denied", "withdrawn", "skipped", "running"] as const) {
			expect(simulationState(run("awaiting_approval", [quarantine(status, null)], { simulated: true }))).toBe("simulated")
		}
		for (const status of ["error", "interrupted", "empty"] as const) {
			expect(simulationState(run("failed", [quarantine(status, null)], { simulated: true }))).toBe("simulated-live")
		}
		// a read block without the flag is not a change action
		expect(simulationState(run("completed", [node("ok")], { simulated: true }))).toBe("simulated")
		// a registry change type beyond the built-in set counts when passed
		const custom = run("completed", [node("ok", { node_type: "new_change" })], { simulated: true })
		expect(simulationState(custom)).toBe("simulated")
		expect(simulationState(custom, new Set([...CHANGE_NODE_TYPES, "new_change"]))).toBe("simulated-live")
		expect(simulationState(run("completed", [quarantine("ok", null)]))).toBe("live")
	})
})

describe("runDoneView: the toast is typed and worded by how the run ended", () => {
	it("typed by the run-status vocabulary's tone (DE-9): completed success, failed error, interrupted warning, cancelled info", () => {
		expect(runDoneView(run("completed", [node("ok")]))).toEqual({ type: "success", text: "Run completed — 1/1 with results" })
		expect(runDoneView(run("failed", [node("error")]))).toEqual({ type: "error", text: "Run failed — 0/1 with results" })
		expect(runDoneView(run("interrupted", [node("ok")]))).toEqual({ type: "warning", text: "Run interrupted — 1/1 with results" })
		expect(runDoneView(run("cancelled", [node("ok")]))).toEqual({ type: "info", text: "Run cancelled — 1/1 with results" })
		// a completed run with an error block is a warning, as its chip and End card say
		expect(runDoneView(run("completed", [node("ok"), node("error")])).type).toBe("warning")
		// DE-3: a finished dry run executed nothing: an info toast saying what would run, never a success
		expect(runDoneView(run("completed", [node("ok", { data: { dry_run: true } })], { dry_run: true }))).toEqual({ type: "info", text: "Dry run finished — 1/1 would run" })
	})

	it("a run waiting on a person says what to do, never 'awaiting_approval'", () => {
		const approval = runDoneView(run("awaiting_approval", [node("ok"), node("awaiting_approval")]))
		expect(approval.type).toBe("warning")
		expect(approval.text).toBe("Run waiting for approval — select the locked block to decide — 1/2 with results")
		expect(approval.text).not.toContain("_")
		const prompt = runDoneView(run("awaiting_approval", [node("awaiting_prompt")]))
		expect(prompt.text.startsWith("Run waiting for an answer")).toBe(true)
	})

	it("a simulated run that ended well says so", () => {
		const st = run("completed", [node("ok", { node_type: "velociraptor_quarantine", data: { simulated: true } })], { simulated: true })
		expect(runDoneView(st)).toEqual({ type: "success", text: "Run completed (simulated) — 1/1 with results" })
	})
})

describe("poll retries", () => {
	it("backs off 1 s, 2 s, 4 s, capped at 8 s, and gives up after MAX_POLL_FAILURES", () => {
		expect([1, 2, 3, 4, 5, 9].map(pollRetryDelay)).toEqual([1000, 2000, 4000, 8000, 8000, 8000])
		expect(MAX_POLL_FAILURES).toBe(4)
	})
})
