/**
 * CF-7: the client copies of the backend's failure-branch and block-result rules (failurePaths.ts): which blocks may
 * have a failure edge, where a failure path and a normal path meet (a forward walk that stops at Joins), which
 * block-result reads are refused, how a result reads as `block_status`, how a run took each edge, the Decision
 * quick-picks and the Connections menu's "Run on failure". The fixed texts are the backend's, verbatim.
 */
import type { FailureEdge, FailureNode } from "../failurePaths"
import { describe, expect, it } from "vitest"
import { STATUS_VIEW, statusView } from "../blockView"
import {
	blockStatusChips,
	blockStatusOf,
	branchOptionsFor,
	decisionSide,
	EDGE_HELD,
	EDGE_NOT_TAKEN,
	EDGE_RUN_LABEL,
	edgeOutcomes,
	edgeRunPill,
	edgeTakenBy,
	edgeTakenInRun,
	FAILURE_OPTION,
	FAILURE_TEXTS,
	failureConflictSources,
	failureNotAllowedSources,
	hasEnded,
	isDeepMetaPath,
	isMetaPath,
	mayHaveRun,
	metaPathIssues,
	nodeRefSourceOf,
	readsBlockStatus,
	statusChipPlan,
	statusSideNote
} from "../failurePaths"

function n(id: string, type = "format", over: Partial<FailureNode["data"]> & { can_fail?: boolean } = {}): FailureNode {
	const { can_fail: canFail, ...rest } = over
	return { id, data: { def: { type, ...(canFail === undefined ? {} : { can_fail: canFail }) }, bindings: {}, foreach: null, ...rest } }
}
function e(source: string, target: string, branch: string | null = null): FailureEdge {
	return { source, target, branch }
}
const byIdOf = (nodes: FailureNode[]) => new Map(nodes.map(x => [x.id, x]))

describe("failurePaths: the fixed texts", () => {
	it("are the backend's validate.py texts, verbatim", () => {
		expect(FAILURE_TEXTS.failure_branch_not_allowed).toBe(
			"A failure branch may only leave a block that can fail: not a Join, a Prompt or a Sub-playbook block (draw the failure path inside the sub-playbook)."
		)
		expect(FAILURE_TEXTS.failure_branch_conflict).toBe(
			"A block can't follow both a block's failure path and its normal path, directly or further on: that block could never run. Join them with a Join to run after either."
		)
		expect(FAILURE_TEXTS.invalid_block_meta_path).toBe("A block result is read as block_status or block_error, and is never a for-each list.")
		expect(FAILURE_TEXTS.block_meta_of_subplaybook).toBe("A sub-playbook has no single result; read block_status or block_error of a block inside it.")
	})
})

describe("failurePaths: meta paths", () => {
	it("tells a whole block-result path from a deeper one", () => {
		expect(isMetaPath("block_status")).toBe(true)
		expect(isMetaPath("block_error")).toBe(true)
		expect(isMetaPath("block_status.x")).toBe(false)
		expect(isMetaPath("status")).toBe(false)
		expect(isMetaPath(null)).toBe(false)
		expect(isDeepMetaPath("block_status.x")).toBe(true)
		expect(isDeepMetaPath("block_error.0")).toBe(true)
		expect(isDeepMetaPath("block_status")).toBe(false)
		expect(isDeepMetaPath("block_statusx")).toBe(false)
	})
})

describe("failureNotAllowedSources", () => {
	it("flags a Join, a Prompt and a Sub-playbook block (can_fail false), once each, sorted", () => {
		const nodes = [n("j", "join", { can_fail: false }), n("p", "prompt", { can_fail: false }), n("s", "subplaybook", { can_fail: false }), n("f", "format", { can_fail: true }), n("x")]
		const edges = [e("s", "x", "failure"), e("j", "x", "failure"), e("j", "f", "failure"), e("p", "x", "failure"), e("f", "x", "failure")]
		expect(failureNotAllowedSources(nodes, edges)).toEqual(["j", "p", "s"])
	})

	it("ignores an unknown can_fail (an older backend) and plain edges", () => {
		const nodes = [n("a"), n("j", "join", { can_fail: false }), n("b")]
		expect(failureNotAllowedSources(nodes, [e("a", "b", "failure"), e("j", "b")])).toEqual([])
	})
})

describe("failureConflictSources (validate.py _failure_conflicts)", () => {
	const J = (id: string) => n(id, "join", { can_fail: false })

	it("flags a direct meet: A -failure-> B and A -> B", () => {
		expect(failureConflictSources([n("a"), n("b")], [e("a", "b", "failure"), e("a", "b")])).toEqual(["a"])
	})

	it("flags a meet further on: A -> B and A -failure-> C -> B", () => {
		expect(failureConflictSources([n("a"), n("b"), n("c")], [e("a", "b"), e("a", "c", "failure"), e("c", "b")])).toEqual(["a"])
	})

	it("a meet only at a Join is clean, and so is a Join as the failure target", () => {
		const nodes = [n("a"), n("b"), n("c"), J("j"), n("d")]
		expect(failureConflictSources(nodes, [e("a", "b"), e("a", "c", "failure"), e("b", "j"), e("c", "j"), e("j", "d")])).toEqual([])
		expect(failureConflictSources([n("a"), n("b"), J("j")], [e("a", "j", "failure"), e("a", "b"), e("b", "j")])).toEqual([])
	})

	it("a Decision's true edge and failure edge meeting at a Join is clean", () => {
		const nodes = [n("d", "decision", { can_fail: true }), n("t"), n("f"), J("j")]
		expect(failureConflictSources(nodes, [e("d", "t", "true"), e("d", "f", "failure"), e("t", "j"), e("f", "j")])).toEqual([])
	})

	it("terminates on a loop and ignores dangling edges and self-edges", () => {
		const nodes = [n("a"), n("b"), n("c")]
		expect(failureConflictSources(nodes, [e("a", "b", "failure"), e("a", "c"), e("b", "c"), e("c", "b"), e("a", "zz"), e("a", "a")])).toEqual(["a"])
		expect(failureConflictSources([n("a"), n("b")], [e("a", "b", "failure"), e("a", "gone"), e("a", "a")])).toEqual([])
	})

	it("needs both sides: only failure edges, or only plain ones, is clean", () => {
		expect(failureConflictSources([n("a"), n("b"), n("c")], [e("a", "b", "failure"), e("a", "c", "failure")])).toEqual([])
		expect(failureConflictSources([n("a"), n("b")], [e("a", "b")])).toEqual([])
	})
})

describe("metaPathIssues", () => {
	it("a deeper path is meta-path on its input; a for-each over a block result is meta-path with no input", () => {
		const reader = n("r", "format", { bindings: { value1: { node: "a", path: "block_status.x" } } })
		expect(metaPathIssues(reader, byIdOf([n("a"), reader]))).toEqual([{ kind: "meta-path", input: "value1" }])
		for (const path of ["block_error", "block_status", "block_status.x"]) {
			const loop = n("l", "format", { foreach: { node: "a", path } })
			expect(metaPathIssues(loop, byIdOf([n("a"), loop]))).toEqual([{ kind: "meta-path" }])
		}
	})

	it("a block result of a Sub-playbook block is meta-subplaybook; of a Format block, nothing", () => {
		const sub = n("s", "subplaybook", { can_fail: false })
		const fmt = n("f")
		const reader = n("r", "format", { bindings: { a: { node: "s", path: "block_status" }, b: { node: "f", path: "block_status" }, c: { node: "f", path: "block_error" } } })
		expect(metaPathIssues(reader, byIdOf([sub, fmt, reader]))).toEqual([{ kind: "meta-subplaybook", input: "a" }])
	})

	it("ignores literals, entities, item refs and a reference to the block itself", () => {
		const reader = n("r", "format", { bindings: { a: "block_status.x", b: { entity: "ip" }, c: { item: "block_status.x" }, d: { node: "r", path: "block_status.x" } } })
		expect(metaPathIssues(reader, byIdOf([reader]))).toEqual([])
	})
})

describe("blockStatusOf (outputs.py block_status_of)", () => {
	it("reads ok/empty/blocked as success, an error as failed or unknown, anything else as skipped", () => {
		expect(blockStatusOf("ok")).toBe("success")
		expect(blockStatusOf("empty")).toBe("success")
		expect(blockStatusOf("blocked")).toBe("success")
		expect(blockStatusOf("error")).toBe("failed")
		expect(blockStatusOf("error", { may_have_run: true })).toBe("unknown")
		expect(blockStatusOf("error", { may_have_run: "yes" })).toBe("failed")
		expect(blockStatusOf("skipped")).toBe("skipped")
		expect(blockStatusOf("pending")).toBe("skipped")
		expect(blockStatusOf(null)).toBe("skipped")
	})

	it("mayHaveRun needs an error carrying may_have_run: true", () => {
		expect(mayHaveRun("error", { may_have_run: true })).toBe(true)
		expect(mayHaveRun("interrupted", { may_have_run: true })).toBe(false)
		expect(mayHaveRun("error", null)).toBe(false)
	})
})

describe("edgeOutcomes (executor.py _edge_taken, for the canvas)", () => {
	const edges = [
		{ id: "f", source: "a", target: "h", branch: "failure" },
		{ id: "p", source: "a", target: "n", branch: null },
		{ id: "q", source: "b", target: "n" },
		{ id: "t", source: "d", target: "x", branch: "true" }
	]
	const outcomes = (results: Record<string, { status: string; data?: unknown } | null>) => edgeOutcomes(edges, id => results[id] ?? null)

	it("a failure edge is taken on an error and not taken when its source ran; the plain edge beside it is not taken on an error", () => {
		expect(outcomes({ a: { status: "error" } })).toMatchObject({ f: "taken", p: "not-taken", q: null, t: null })
		expect(outcomes({ a: { status: "ok" } })).toMatchObject({ f: "not-taken", p: null })
		expect(outcomes({ a: { status: "blocked" } })).toMatchObject({ f: "not-taken", p: null })
	})

	it("an error after which the block may have run takes neither path", () => {
		expect(outcomes({ a: { status: "error", data: { may_have_run: true } } })).toMatchObject({ f: "unknown", p: "unknown" })
	})

	it("is null for a dry run, a source still pending or without a result, and for a source with no failure path", () => {
		expect(outcomes({ a: { status: "skipped", data: { dry_run: true, failure_path: true } } })).toMatchObject({ f: null, p: null })
		expect(outcomes({ a: { status: "ok", data: { dry_run: true } } })).toMatchObject({ f: null, p: null })
		expect(outcomes({ a: { status: "running" } })).toMatchObject({ f: null, p: null })
		expect(outcomes({})).toMatchObject({ f: null, p: null })
		expect(outcomes({ b: { status: "error" }, d: { status: "error" } })).toMatchObject({ q: null, t: null })
	})

	it("labels say what happened in words", () => {
		expect(EDGE_RUN_LABEL.failure.base).toBe("On failure")
		expect(EDGE_RUN_LABEL.failure.taken).toBe("On failure · taken")
		expect(EDGE_RUN_LABEL.failure["not-taken"]).toBe("On failure · not taken")
		expect(EDGE_RUN_LABEL.failure.unknown).toBe("On failure · may have run — neither path ran")
		expect(EDGE_RUN_LABEL.plain["not-taken"]).toBe("Not taken: the failure path ran")
		expect(EDGE_RUN_LABEL.plain.unknown).toBe("May have run — neither path ran")
	})
})

describe("the Decision quick-picks and the Connections option", () => {
	it("blockStatusChips labels the server's values in its order; an unknown one reads as a plain question", () => {
		expect(blockStatusChips(["success", "failed", "unknown"])).toEqual([
			{ value: "success", label: "Succeeded?" },
			{ value: "failed", label: "Failed?" },
			{ value: "unknown", label: "Outcome unknown?" }
		])
		expect(blockStatusChips(["x"])).toEqual([{ value: "x", label: 'Is "x"?' }])
		expect(blockStatusChips([])).toEqual([])
	})

	it("readsBlockStatus is a NodeRef to block_status only", () => {
		expect(readsBlockStatus({ node: "a", path: "block_status" })).toBe(true)
		expect(readsBlockStatus({ node: "a", path: "block_error" })).toBe(false)
		expect(readsBlockStatus("block_status")).toBe(false)
		expect(readsBlockStatus(undefined)).toBe(false)
	})

	it("branchOptionsFor adds 'Run on failure' only for a block that can fail, or an edge that already is one", () => {
		const base = [{ label: "always (plain)", value: "__none__" }]
		expect(branchOptionsFor(base, { can_fail: true }, null)).toEqual([...base, FAILURE_OPTION])
		expect(branchOptionsFor(base, { can_fail: false }, null)).toEqual(base)
		expect(branchOptionsFor(base, {}, undefined)).toEqual(base)
		expect(branchOptionsFor(base, { can_fail: false }, "failure")).toEqual([...base, FAILURE_OPTION])
		expect(FAILURE_OPTION).toEqual({ label: "Run on failure", value: "failure" })
	})
})

// --- review fixes: a chip never builds a branch that can't run, and a block that hasn't ended has no block_status ---
describe("decisionSide / statusChipPlan: the quick-picks that can come true where the Decision sits", () => {
	const VALUES = ["success", "failed", "unknown"]
	const labels = (p: { chips: { label: string }[] }) => p.chips.map(c => c.label)
	const no = () => false
	// src -> dec (plain), src -> handler (failure): the review's graph; dec's True branch on "failed" could never run
	const nodes = [n("src", "virustotal_ip"), n("dec", "decision"), n("handler", "format"), n("j", "join"), n("after", "decision"), n("far", "decision")]

	it("a Decision on the normal path of a block with a failure path never sees it fail: Failed? and Outcome unknown? are left out", () => {
		const edges = [e("src", "dec"), e("src", "handler", "failure")]
		expect(decisionSide("dec", "src", nodes, edges, no)).toBe("normal")
		const plan = statusChipPlan("dec", "src", nodes, edges, no, VALUES)
		expect(labels(plan)).toEqual(["Succeeded?"])
		expect(statusSideNote("normal", "vt_lookup")).toBe(
			"This Decision runs only when vt_lookup succeeds: put it on the failure path, or after a Join, to test a failure."
		)
	})

	it("further down the normal path too, but not past a Join", () => {
		const edges = [e("src", "handler"), e("src", "dec", "failure"), e("handler", "after"), e("handler", "j"), e("dec", "j"), e("j", "far")]
		expect(decisionSide("after", "src", nodes, edges, no)).toBe("normal")
		expect(decisionSide("far", "src", nodes, edges, no)).toBeNull()
		expect(labels(statusChipPlan("far", "src", nodes, edges, no, VALUES))).toEqual(["Succeeded?", "Failed?", "Outcome unknown?"])
	})

	it("a Decision on the failure path runs only after a failure: Succeeded? and Outcome unknown? are left out", () => {
		const edges = [e("src", "dec", "failure"), e("src", "handler")]
		expect(decisionSide("dec", "src", nodes, edges, no)).toBe("failure")
		expect(labels(statusChipPlan("dec", "src", nodes, edges, no, VALUES))).toEqual(["Failed?"])
		expect(statusSideNote("failure", "vt")).toBe("This Decision is on the failure path of vt, so it runs only when vt failed.")
	})

	it("a plain edge out of a change action closes on error like a routed one", () => {
		const edges = [e("src", "dec")]
		expect(decisionSide("dec", "src", nodes, edges, no)).toBeNull()
		expect(decisionSide("dec", "src", nodes, edges, id => id === "src")).toBe("normal")
		expect(labels(statusChipPlan("dec", "src", nodes, edges, id => id === "src", VALUES))).toEqual(["Succeeded?"])
	})

	it("a true/false edge is never taken on error, whatever the source", () => {
		const edges = [e("src", "dec", "true")]
		expect(decisionSide("dec", "src", nodes, edges, no)).toBe("normal")
	})

	it("a plain edge out of a block with no failure path keeps every chip (an error still takes it)", () => {
		expect(labels(statusChipPlan("dec", "src", nodes, [e("src", "dec")], no, VALUES))).toEqual(["Succeeded?", "Failed?", "Outcome unknown?"])
	})

	it("a Decision on both paths never runs: no chip, and the note says so", () => {
		const edges = [e("src", "dec"), e("src", "handler", "failure"), e("handler", "dec")]
		expect(decisionSide("dec", "src", nodes, edges, no)).toBe("both")
		expect(statusChipPlan("dec", "src", nodes, edges, no, VALUES).chips).toEqual([])
		expect(statusSideNote("both", "vt")).toBe("This Decision follows both paths of vt, so it never runs: join them with a Join.")
	})

	it("a source not on the canvas, or the Decision itself, decides nothing", () => {
		expect(decisionSide("dec", "ghost", nodes, [], no)).toBeNull()
		expect(decisionSide("dec", "dec", nodes, [], no)).toBeNull()
		expect(nodeRefSourceOf({ node: "src", path: "block_status" })).toBe("src")
		expect(nodeRefSourceOf({ entity: "ip" })).toBeNull()
	})
})

describe("hasEnded: what block_status may read", () => {
	it("ok, empty, blocked and error have ended; anything else, and a dry run, has not", () => {
		for (const s of ["ok", "empty", "blocked", "error"]) expect(hasEnded(s)).toBe(true)
		for (const s of ["pending", "running", "awaiting_approval", "awaiting_prompt", "skipped", "interrupted", null, undefined]) {
			expect(hasEnded(s)).toBe(false)
		}
		expect(hasEnded("ok", { dry_run: true })).toBe(false)
		expect(hasEnded("ok", { dry_run: false })).toBe(true)
	})
})

// --- DE-4: the run's path on the edges (taken, not taken, running), on top of CF-7's rules ---------------------------
describe("edgeOutcomes: the run path (DE-4)", () => {
	type R = Record<string, { status: string; data?: unknown } | null>
	// d (a Decision) -> t (true), d -> f (false); t and f -> j (a Join) -> z; a -> b plain; c (a change action) -> j
	const edges = [
		{ id: "dt", source: "d", target: "t", branch: "true" },
		{ id: "df", source: "d", target: "f", branch: "false" },
		{ id: "tj", source: "t", target: "j" },
		{ id: "fj", source: "f", target: "j" },
		{ id: "jz", source: "j", target: "z" },
		{ id: "ab", source: "a", target: "b" },
		{ id: "cj", source: "c", target: "j" }
	]
	const joins = new Set(["j"])
	const run = (results: R, opts: Parameters<typeof edgeOutcomes>[2] = {}) =>
		edgeOutcomes(edges, id => results[id] ?? null, { isJoin: id => joins.has(id), ...opts })

	it("a Decision that did not match: its true edge is not taken and its false edge taken; a match the reverse", () => {
		expect(run({ d: { status: "blocked" }, t: { status: "skipped" }, f: { status: "ok" } })).toMatchObject({ dt: "not-taken", df: "taken" })
		expect(run({ d: { status: "ok" }, t: { status: "ok" }, f: { status: "skipped" } })).toMatchObject({ dt: "taken", df: "not-taken" })
	})

	it("an edge into a block running or awaiting a human is active; so is a CF-7 failure edge taken into a running handler", () => {
		expect(run({ a: { status: "ok" }, b: { status: "running" } }).ab).toBe("active")
		expect(run({ a: { status: "ok" }, b: { status: "awaiting_approval" } }).ab).toBe("active")
		expect(run({ a: { status: "ok" }, b: { status: "awaiting_prompt" } }).ab).toBe("active")
		const fe = [{ id: "f", source: "a", target: "h", branch: "failure" }]
		const running: R = { a: { status: "error" }, h: { status: "running" } }
		const ran: R = { a: { status: "error" }, h: { status: "ok" } }
		expect(edgeOutcomes(fe, id => running[id] ?? null).f).toBe("active")
		expect(edgeOutcomes(fe, id => ran[id] ?? null).f).toBe("taken")
	})

	it("a Join that ran took only the edges whose source took them (any one edge runs it)", () => {
		const r = run({ d: { status: "blocked" }, t: { status: "skipped" }, f: { status: "ok" }, j: { status: "ok" }, c: { status: "ok" } })
		expect(r).toMatchObject({ tj: "closed", fj: "taken", cj: "taken" })
		expect(run({ t: { status: "blocked" }, f: { status: "ok" }, j: { status: "ok" } }).tj).toBe("closed")
	})

	it("an edge its source took into a block skipped anyway is held (never 'not taken')", () => {
		expect(run({ a: { status: "ok" }, b: { status: "skipped" } }).ab).toBe("held")
	})

	it("a Decision that matched True, whose True block was skipped by another parent: held, never 'not taken'", () => {
		// d matched (true); t also needs x -> t, and x's edge was not taken, so the executor skipped t
		const two = [
			{ id: "dt", source: "d", target: "t", branch: "true" },
			{ id: "df", source: "d", target: "f", branch: "false" },
			{ id: "xt", source: "x", target: "t" }
		]
		const results: R = { d: { status: "ok" }, x: { status: "skipped" }, t: { status: "skipped" }, f: { status: "skipped" } }
		const r = edgeOutcomes(two, id => results[id] ?? null)
		expect(r).toEqual({ dt: "held", df: "not-taken", xt: "closed" })
		expect(edgeRunPill("true", r.dt)).toBe("Next block skipped")
		expect(edgeRunPill("false", r.df)).toBe("Not taken")
	})

	it("a True / False edge out of a Decision that never ran is closed: the Decision chose nothing", () => {
		const r = run({ d: { status: "skipped" }, t: { status: "skipped" }, f: { status: "skipped" } })
		expect(r).toMatchObject({ dt: "closed", df: "closed" })
	})

	it("a dismissed or cancelled block closes its edges like a skip, so the closed path reads one way end to end", () => {
		const chain = [
			{ id: "ab", source: "a", target: "b" },
			{ id: "bc", source: "b", target: "c" }
		]
		for (const end of ["dismissed", "cancelled"]) {
			const results: R = { a: { status: end }, b: { status: "skipped" }, c: { status: "skipped" } }
			expect(edgeOutcomes(chain, id => results[id] ?? null)).toEqual({ ab: "closed", bc: "closed" })
		}
		// a run cancelled as a whole: the blocks after it are cancelled too, and the path stays neutral end to end
		const stopped: R = { a: { status: "cancelled" }, b: { status: "cancelled" }, c: { status: "cancelled" } }
		expect(edgeOutcomes(chain, id => stopped[id] ?? null)).toEqual({ ab: null, bc: null })
	})

	it("a change action that errored: its plain edge into a Join that ran is closed; any other source that errored took it", () => {
		const results: R = { c: { status: "error" }, j: { status: "ok" } }
		expect(run(results, { isChange: id => id === "c" }).cj).toBe("closed")
		expect(run(results).cj).toBe("taken")
		// a block other than a Join that ran had every incoming edge taken, whatever the client thinks
		expect(run({ a: { status: "error" }, b: { status: "ok" } }).ab).toBe("taken")
	})

	it("a dry run decides nothing: every edge is idle", () => {
		const live: R = { d: { status: "blocked" }, t: { status: "skipped" }, f: { status: "ok" } }
		expect(Object.values(run(live, { dryRun: true })).every(v => v === null)).toBe(true)
		expect(run({ d: { status: "ok", data: { dry_run: true } }, t: { status: "ok" } }).dt).toBeNull()
		expect(run({ d: { status: "ok" }, t: { status: "ok", data: { dry_run: true } } }).dt).toBeNull()
	})

	it("a skip only deferred behind an open block, and an edge the run never had, stay idle", () => {
		expect(run({ a: { status: "ok" }, b: { status: "skipped" } }, { isDeferred: id => id === "b" }).ab).toBeNull()
		expect(run({ t: { status: "skipped" }, j: { status: "skipped" } }, { isDeferred: id => id === "t" }).tj).toBeNull()
		expect(run({ a: { status: "ok" }, b: { status: "ok" } }, { ranEdge: x => x.id !== "ab" }).ab).toBeNull()
		expect(run({ a: { status: "ok" }, b: { status: "ok" } }, { ranEdge: () => true }).ab).toBe("taken")
	})

	it("is idle while either end has not settled, or its target was cancelled or dismissed; a target that started reads taken", () => {
		for (const target of ["pending", "cancelled", "dismissed"]) expect(run({ a: { status: "ok" }, b: { status: target } }).ab).toBeNull()
		for (const source of ["interrupted", "running", "awaiting_approval", "awaiting_prompt", "pending"]) {
			expect(run({ a: { status: source }, b: { status: "skipped" } }).ab).toBeNull()
		}
		for (const target of ["interrupted", "denied", "expired", "withdrawn", "error", "empty", "blocked"]) {
			expect(run({ a: { status: "ok" }, b: { status: target } }).ab).toBe("taken")
		}
		expect(run({ a: { status: "ok" } }).ab).toBeNull()
		expect(run({ b: { status: "ok" } }).ab).toBeNull()
	})

	it("never changes the edges it reads", () => {
		const frozen = Object.freeze(edges.map(x => Object.freeze({ ...x })))
		const before = JSON.stringify(frozen)
		const results: R = { d: { status: "blocked" }, t: { status: "skipped" }, f: { status: "ok" } }
		edgeOutcomes(frozen, id => results[id] ?? null, { isJoin: id => id === "j" })
		expect(JSON.stringify(frozen)).toBe(before)
	})

	it("keeps CF-7's pinned answers when only the source has a result", () => {
		const cf7 = [
			{ id: "f", source: "a", target: "h", branch: "failure" },
			{ id: "p", source: "a", target: "n", branch: null },
			{ id: "q", source: "b", target: "n" },
			{ id: "t", source: "d", target: "x", branch: "true" }
		]
		const results: R = { a: { status: "error" } }
		expect(edgeOutcomes(cf7, id => results[id] ?? null)).toEqual({ f: "taken", p: "not-taken", q: null, t: null })
	})

	it("an edge out of a sub-playbook block follows the run's own answer (takesOf), never the block's rollup", () => {
		// x is a sub-playbook block whose rollup reads denied (an inner change was denied) while its exit Join ran
		const sub = [
			{ id: "xb", source: "x", target: "b" },
			{ id: "xj", source: "x", target: "j" }
		]
		const results: R = { x: { status: "denied" }, b: { status: "running" }, j: { status: "ok" } }
		const out = (takes: boolean | null | undefined) =>
			edgeOutcomes(sub, id => results[id] ?? null, { isJoin: id => id === "j", takesOf: () => takes })
		// judged from the rollup (the bug): a denied source takes no plain edge
		expect(out(undefined)).toEqual({ xb: "closed", xj: "closed" })
		expect(out(true)).toEqual({ xb: "active", xj: "taken" })
		expect(out(false)).toEqual({ xb: "closed", xj: "closed" })
		// the block inside has not settled yet: nothing is decided
		expect(out(null)).toEqual({ xb: null, xj: null })
		// the run's answer still needs a target result, and a dry run still decides nothing
		expect(edgeOutcomes(sub, id => (id === "x" ? { status: "ok" } : null), { takesOf: () => true })).toEqual({ xb: null, xj: null })
		expect(edgeOutcomes(sub, id => results[id] ?? null, { takesOf: () => true, dryRun: true })).toEqual({ xb: null, xj: null })
	})
})

describe("edgeTakenInRun (one edge of the run's own graph)", () => {
	it("is _edge_taken on a settled row, and null while the row is missing, open or a dry run's", () => {
		expect(edgeTakenInRun(null, { status: "ok" })).toBe(true)
		expect(edgeTakenInRun(null, { status: "denied" })).toBe(false)
		expect(edgeTakenInRun(null, { status: "error" }, { failureRouted: true })).toBe(false)
		expect(edgeTakenInRun(null, { status: "error" }, { change: true })).toBe(false)
		expect(edgeTakenInRun("failure", { status: "error" })).toBe(true)
		expect(edgeTakenInRun("failure", { status: "error", data: { may_have_run: true } })).toBe(false)
		expect(edgeTakenInRun("false", { status: "blocked" })).toBe(true)
		expect(edgeTakenInRun(null, null)).toBeNull()
		for (const st of ["pending", "running", "awaiting_approval", "awaiting_prompt", "interrupted"]) expect(edgeTakenInRun(null, { status: st })).toBeNull()
		expect(edgeTakenInRun(null, { status: "ok", data: { dry_run: true } })).toBeNull()
	})
})

describe("edgeTakenBy (executor.py _edge_taken)", () => {
	it("follows the executor's rules for each label", () => {
		expect(edgeTakenBy("failure", "error")).toBe(true)
		expect(edgeTakenBy("failure", "error", { unknown: true })).toBe(false)
		expect(edgeTakenBy("failure", "ok")).toBe(false)
		expect(edgeTakenBy("true", "ok")).toBe(true)
		expect(edgeTakenBy("true", "empty")).toBe(true)
		expect(edgeTakenBy("true", "blocked")).toBe(false)
		expect(edgeTakenBy("false", "blocked")).toBe(true)
		expect(edgeTakenBy("false", "ok")).toBe(false)
		expect(edgeTakenBy(null, "error", { failureRouted: true })).toBe(false)
		expect(edgeTakenBy(null, "error")).toBe(true)
		expect(edgeTakenBy(null, "error", { change: true })).toBe(false)
		expect(edgeTakenBy(null, "ok", { change: true })).toBe(true)
		for (const st of ["blocked", "skipped", "denied", "expired", "withdrawn", "cancelled", "dismissed", "running", "interrupted", "awaiting_approval", "awaiting_prompt"]) {
			expect(edgeTakenBy(undefined, st)).toBe(false)
		}
		expect(edgeTakenBy(undefined, "ok")).toBe(true)
	})
})

describe("the DE-4 words", () => {
	it("a True / False edge the run didn't go through gets a 'Not taken' pill; nothing else does", () => {
		expect(EDGE_NOT_TAKEN).toBe("Not taken")
		expect(edgeRunPill("true", "not-taken")).toBe("Not taken")
		expect(edgeRunPill("false", "closed")).toBe("Not taken")
		expect(edgeRunPill("true", "taken")).toBeNull()
		expect(edgeRunPill("true", null)).toBeNull()
		expect(edgeRunPill("failure", "not-taken")).toBeNull()
		expect(edgeRunPill(undefined, "closed")).toBeNull()
		expect(edgeRunPill("true", "held")).toBe(EDGE_HELD)
		expect(EDGE_HELD).toBe("Next block skipped")
	})

	it("the edge's 'Not taken' is never a block's word: a Decision whose condition was false reads 'Took False'", () => {
		expect(statusView("blocked").word).toBe("Took False")
		const words = Object.keys(STATUS_VIEW).map(s => statusView(s).word)
		expect(words).not.toContain(EDGE_NOT_TAKEN)
		expect(words).not.toContain(EDGE_HELD)
	})

	it("the new label keys read whole phrases, and CF-7's are unchanged", () => {
		expect(EDGE_RUN_LABEL.failure.active).toBe("On failure · taken")
		expect(EDGE_RUN_LABEL.failure.closed).toBe("On failure · not taken")
		expect(EDGE_RUN_LABEL.plain.closed).toBe("Not taken")
		expect(EDGE_RUN_LABEL.plain["not-taken"]).toBe("Not taken: the failure path ran")
		expect(EDGE_RUN_LABEL.plain.held).toBe("Next block skipped")
		expect(EDGE_RUN_LABEL.failure.held).toBe("On failure · next block skipped")
	})
})

describe("edgeOutcomes: a looped logic block takes no edge (RB-2, opts.closes)", () => {
	type R = Record<string, { status: string; data?: unknown } | null>
	const looped = (id: string) => id === "d"
	const isJoin = (id: string) => id === "j"
	// d: a Decision given a for-each (refused, ends 'error'); `after` follows it; a Join `j` is fed by d and c
	const plain = [
		{ id: "da", source: "d", target: "after" },
		{ id: "dj", source: "d", target: "j" },
		{ id: "cj", source: "c", target: "j" }
	]
	const settled: R = { d: { status: "error" }, after: { status: "skipped" }, c: { status: "ok" }, j: { status: "ok" } }

	it("an edge into the block it skipped reads 'closed' (Not taken), never 'held' (Next block skipped)", () => {
		expect(edgeOutcomes(plain, id => settled[id] ?? null, { closes: looped, isJoin })).toMatchObject({ da: "closed" })
		expect(edgeOutcomes(plain, id => settled[id] ?? null, { isJoin })).toMatchObject({ da: "held" })
	})

	it("a Join that ran through a sibling: the looped block's edge into it is not taken, the sibling's is", () => {
		expect(edgeOutcomes(plain, id => settled[id] ?? null, { closes: looped, isJoin })).toMatchObject({ dj: "closed", cj: "taken" })
		expect(edgeOutcomes(plain, id => settled[id] ?? null, { isJoin })).toMatchObject({ dj: "taken", cj: "taken" })
	})

	it("a failure edge out of it is not taken either (the run skips that block too), unlike an ordinary error", () => {
		const withFailure = [{ id: "dh", source: "d", target: "h", branch: "failure" }]
		const r: R = { d: { status: "error" }, h: { status: "skipped" } }
		expect(edgeOutcomes(withFailure, id => r[id] ?? null, { closes: looped })).toMatchObject({ dh: "closed" })
		expect(edgeOutcomes(withFailure, id => r[id] ?? null)).toMatchObject({ dh: "taken" })
	})

	it("decides nothing while the looped block is still open or its target has no result", () => {
		expect(edgeOutcomes(plain, id => ({ d: { status: "pending" }, after: { status: "pending" } })[id] ?? null, { closes: looped })).toMatchObject({ da: null })
		expect(edgeOutcomes(plain, id => ({ d: { status: "error" } })[id] ?? null, { closes: looped })).toMatchObject({ da: null })
	})
})
