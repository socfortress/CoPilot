/**
 * D24, the pure half of a sub-playbook's inner run state (no mount): which run rows gather onto which block, the
 * rollup's status precedence, the deferred skips behind an open gate, `k/n inner`, the rolled-up result, and the
 * labels the timeline and the inspector show. The payloads have the backend's shape (expand.py: `<block>/<inner id>`,
 * an unnamed `join` at `<block>/__exit`), which verify_D24 pins against the live backend.
 */
import type { InnerRun } from "../subplaybookRuns"
import type { PlaybookGraph, PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	canvasBlockFor,
	deferredSkipIds,
	emptySubResult,
	failedInnerText,
	gatherInnerRuns,
	innerIdentifier,
	innerLabel,
	innerPath,
	innerProgress,
	innerProgressText,
	innerRows,
	isExitJoin,
	isRollup,
	logRowLabel,
	namespaceText,
	notRunNote,
	outerBlockId,
	outerNamesOf,
	promptOptionsOf,
	promptQuestionOf,
	ROLLUP_ORDER,
	rollupRank,
	rollupResult,
	rollupStatus,
	rowsAsShown,
	runDependencies,
	runProgressOf,
	runRowLabel,
	stripOuterPrefix,
	wouldRun
} from "../subplaybookRuns"

type Status = PlaybookNodeRun["status"]

function nr(node_id: string, status: Status, over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type: "format", status, summary: "", ...over }
}
function ir(run: PlaybookNodeRun, over: Partial<InnerRun> = {}): InnerRun {
	return { run, blockId: outerBlockId(run.node_id) ?? run.node_id, path: innerPath(run.node_id), synthetic: isExitJoin(run), deferred: false, ...over }
}

/** The prompt-gated-containment template inlined under `sub`, then `tail` after it (expand.py's real shape). */
const GRAPH: PlaybookGraph = {
	nodes: [
		{ id: "sub/ask", type: "prompt", inputs: { question: "Contain this host?", options: "Quarantine, Skip" } },
		{ id: "sub/dec", type: "decision", inputs: { value: { node: "sub/ask", path: "answer" }, operator: "equals", compare: "Quarantine" } },
		{ id: "sub/q", type: "velociraptor_quarantine", inputs: { hostname: { entity: "host" } } },
		{ id: "sub/note", type: "alert_comment", inputs: { body: "noted" } },
		{ id: "sub/__exit", type: "join", inputs: {} },
		{ id: "tail", type: "format", inputs: { template: "after" } }
	],
	edges: [
		{ source: "sub/ask", target: "sub/dec" },
		{ source: "sub/dec", target: "sub/q", branch: "true" },
		{ source: "sub/ask", target: "sub/note" },
		{ source: "sub/q", target: "sub/__exit" },
		{ source: "sub/note", target: "sub/__exit" },
		{ source: "sub/__exit", target: "tail" }
	]
}
const BLOCKS = [
	{ id: "sub", type: "subplaybook" },
	{ id: "tail", type: "format" }
]
function askWaiting(): PlaybookNodeRun[] {
	return [
		nr("sub/ask", "awaiting_prompt", { node_type: "prompt", data: { question: "Contain this host?", options: ["Quarantine", "Skip"] } }),
		nr("sub/dec", "skipped", { node_type: "decision" }),
		nr("sub/q", "skipped", { node_type: "velociraptor_quarantine" }),
		nr("sub/note", "skipped", { node_type: "alert_comment" }),
		nr("sub/__exit", "skipped", { node_type: "join", name: null }),
		nr("tail", "skipped")
	]
}

describe("ids", () => {
	it("outerBlockId and innerPath read the namespace", () => {
		expect(outerBlockId("sp/x")).toBe("sp")
		expect(innerPath("sp/x")).toEqual([])
		expect(outerBlockId("a/b/c")).toBe("a")
		expect(innerPath("a/b/c")).toEqual(["b"])
		expect(innerPath("a/b/c/d")).toEqual(["b", "c"])
		for (const id of ["/x", "x", ""]) {
			expect(outerBlockId(id)).toBeNull()
			expect(innerPath(id)).toEqual([])
		}
	})

	it("isExitJoin is only an unnamed inner join named __exit[N]", () => {
		expect(isExitJoin(nr("sp/__exit", "ok", { node_type: "join", name: null }))).toBe(true)
		expect(isExitJoin(nr("sp/__exit2", "ok", { node_type: "join" }))).toBe(true)
		expect(isExitJoin(nr("sp/__exit", "ok", { node_type: "join", name: "merge_here" }))).toBe(false)
		expect(isExitJoin(nr("__exit", "ok", { node_type: "join" }))).toBe(false)
		expect(isExitJoin(nr("sp/__exit", "ok", { node_type: "format" }))).toBe(false)
		expect(isExitJoin(nr("sp/__exitx", "ok", { node_type: "join" }))).toBe(false)
	})

	it("canvasBlockFor maps an inner id to its outer block on the canvas", () => {
		const canvas = new Set(["sub", "tail"])
		expect(canvasBlockFor("tail", canvas)).toBe("tail")
		expect(canvasBlockFor("sub/ask", canvas)).toBe("sub")
		expect(canvasBlockFor("sub/inner/x", canvas)).toBe("sub")
		expect(canvasBlockFor("gone/x", canvas)).toBeNull()
		expect(canvasBlockFor("gone", canvas)).toBeNull()
	})
})

describe("gatherInnerRuns", () => {
	it("gathers only under sub-playbook blocks, never a canvas block's own row, keeping the server's order", () => {
		const runs = [nr("tail", "ok"), nr("sub/b", "ok"), nr("sub/a", "ok"), nr("fmt/x", "ok"), nr("sub2/x", "ok")]
		const out = gatherInnerRuns(
			[
				{ id: "sub", type: "subplaybook" },
				{ id: "fmt", type: "format" },
				{ id: "tail", type: "format" }
			],
			runs
		)
		expect([...out.keys()]).toEqual(["sub"])
		expect(out.get("sub")?.map(i => i.run.node_id)).toEqual(["sub/b", "sub/a"])
	})

	it("never mixes 'sp' and 'sp2', and nests 'a/b/c' under 'a'", () => {
		const out = gatherInnerRuns(
			[
				{ id: "sp", type: "subplaybook" },
				{ id: "sp2", type: "subplaybook" },
				{ id: "a", type: "subplaybook" }
			],
			[nr("sp/x", "ok"), nr("sp2/x", "ok"), nr("a/b/c", "ok")]
		)
		expect(out.get("sp")?.map(i => i.run.node_id)).toEqual(["sp/x"])
		expect(out.get("sp2")?.map(i => i.run.node_id)).toEqual(["sp2/x"])
		expect(out.get("a")?.[0]).toMatchObject({ blockId: "a", path: ["b"] })
	})

	it("a run whose id is itself a block on the canvas stays that block's (a reopened expanded canvas)", () => {
		const out = gatherInnerRuns(
			[
				{ id: "sub", type: "subplaybook" },
				{ id: "sub/ask", type: "prompt" }
			],
			[nr("sub/ask", "ok"), nr("sub/dec", "ok")]
		)
		expect(out.get("sub")?.map(i => i.run.node_id)).toEqual(["sub/dec"])
	})

	it("marks the exit join synthetic", () => {
		const out = gatherInnerRuns(BLOCKS, askWaiting(), { graph: GRAPH })
		expect(out.get("sub")?.filter(i => i.synthetic).map(i => i.run.node_id)).toEqual(["sub/__exit"])
	})
})

describe("precedence", () => {
	it("rOLLUP_ORDER is pinned element by element", () => {
		expect(ROLLUP_ORDER).toEqual([
			"awaiting_approval",
			"awaiting_prompt",
			"running",
			"interrupted",
			"error",
			"pending",
			"denied",
			"expired",
			"ok",
			"empty",
			"withdrawn",
			"dismissed",
			"cancelled",
			"skipped",
			"blocked"
		])
	})

	it("every adjacent pair: the more urgent wins, whichever order the rows come in", () => {
		for (let i = 0; i + 1 < ROLLUP_ORDER.length; i++) {
			const hi = ROLLUP_ORDER[i]
			const lo = ROLLUP_ORDER[i + 1]
			expect(rollupStatus([ir(nr("s/a", hi)), ir(nr("s/b", lo))], { live: false })).toBe(hi)
			expect(rollupStatus([ir(nr("s/a", lo)), ir(nr("s/b", hi))], { live: false })).toBe(hi)
		}
	})

	it("holds the spec's chain: awaiting > running > interrupted > error > ok > empty > the last tier", () => {
		const chain: Status[] = ["awaiting_prompt", "running", "interrupted", "error", "ok", "empty"]
		for (let i = 0; i + 1 < chain.length; i++) expect(rollupRank(chain[i])).toBeLessThan(rollupRank(chain[i + 1]))
		for (const last of ["skipped", "withdrawn", "dismissed", "cancelled"] as Status[]) expect(rollupRank("empty")).toBeLessThan(rollupRank(last))
		expect(rollupRank("awaiting_approval")).toBeLessThan(rollupRank("running"))
	})

	it("an unknown status ranks right after error; pending above ok", () => {
		expect(rollupRank("mystery")).toBeGreaterThan(rollupRank("error"))
		expect(rollupRank("mystery")).toBeLessThan(rollupRank("pending"))
		expect(rollupRank("pending")).toBeLessThan(rollupRank("ok"))
	})

	it("no inner rows is null", () => {
		expect(rollupStatus([], { live: true })).toBeNull()
	})

	it("pending beside a settled row reads running only while the run is live", () => {
		const rows = [ir(nr("s/a", "ok")), ir(nr("s/b", "pending"))]
		expect(rollupStatus(rows, { live: true })).toBe("running")
		expect(rollupStatus(rows, { live: false })).toBe("pending")
		expect(rollupStatus([ir(nr("s/a", "pending"))], { live: true })).toBe("pending")
	})

	it("a pending exit join keeps the block off ok", () => {
		const rows = [ir(nr("s/a", "ok")), ir(nr("s/__exit", "pending", { node_type: "join" }))]
		expect(rollupStatus(rows, { live: false })).toBe("pending")
	})
})

describe("deferral and progress", () => {
	it("runDependencies covers node inputs, for-each and edges, never a self edge", () => {
		const deps = runDependencies({
			nodes: [
				{ id: "a", type: "format", inputs: {} },
				{ id: "b", type: "format", inputs: { x: { node: "a", path: "" }, y: { node: "b" } }, foreach: { node: "c" } },
				{ id: "c", type: "format", inputs: {} }
			],
			edges: [
				{ source: "c", target: "a" },
				{ source: "a", target: "a" }
			]
		})
		expect([...(deps.get("b") ?? [])].sort()).toEqual(["a", "c"])
		expect([...(deps.get("a") ?? [])]).toEqual(["c"])
		expect([...(deps.get("c") ?? [])]).toEqual([])
	})

	it("matches the backend's deferred_skipped_ids", () => {
		// behind an awaiting prompt, and through another deferred skip
		expect([...deferredSkipIds(GRAPH, askWaiting())].sort()).toEqual(["sub/__exit", "sub/dec", "sub/note", "sub/q", "tail"])
		// behind a settled false Decision (the gate is closed for good): final
		const settled = [
			nr("sub/ask", "ok"),
			nr("sub/dec", "blocked"),
			nr("sub/q", "skipped"),
			nr("sub/note", "ok"),
			nr("sub/__exit", "ok", { node_type: "join" }),
			nr("tail", "ok")
		]
		expect([...deferredSkipIds(GRAPH, settled)]).toEqual([])
		// behind a denied change
		const denied = [nr("q", "denied"), nr("after", "skipped")]
		expect([...deferredSkipIds({ nodes: [{ id: "q", type: "x", inputs: {} }, { id: "after", type: "x", inputs: {} }], edges: [{ source: "q", target: "after" }] }, denied)]).toEqual([])
	})

	it("without a graph, every skip is deferred while any node is open", () => {
		expect([...deferredSkipIds(null, [nr("a", "awaiting_prompt"), nr("b", "skipped")])]).toEqual(["b"])
		expect([...deferredSkipIds(undefined, [nr("a", "ok"), nr("b", "skipped")])]).toEqual([])
	})

	it("an outer gate before the sub-playbook: the block reads pending 0/5 inner, never skipped", () => {
		const graph: PlaybookGraph = { nodes: [{ id: "gate", type: "prompt", inputs: {} }, ...GRAPH.nodes], edges: [{ source: "gate", target: "sub/ask" }, ...GRAPH.edges] }
		const runs = [nr("gate", "awaiting_prompt"), ...askWaiting().map(r => (r.node_id === "sub/ask" ? { ...r, status: "skipped" as Status, data: null } : r))]
		const inner = gatherInnerRuns([{ id: "gate", type: "prompt" }, ...BLOCKS], runs, { graph }).get("sub") ?? []
		const res = rollupResult("sub", inner, { live: false })
		expect(res.status).toBe("pending")
		expect(res.summary).toBe("0/5 inner")
	})

	it("an inner prompt waiting: the block awaits its answer, 0/5 inner", () => {
		const inner = gatherInnerRuns(BLOCKS, askWaiting(), { graph: GRAPH }).get("sub") ?? []
		expect(rollupStatus(inner, { live: false })).toBe("awaiting_prompt")
		expect(innerProgressText(innerProgress(inner))).toBe("0/5 inner")
	})

	it("innerProgress counts the exit join in both k and n", () => {
		const inner = [ir(nr("s/a", "ok")), ir(nr("s/b", "running")), ir(nr("s/__exit", "ok", { node_type: "join" })), ir(nr("s/c", "skipped"), { deferred: true }), ir(nr("s/d", "pending"))]
		expect(innerProgress(inner)).toEqual({ settled: 2, total: 5 })
		expect(innerProgressText(innerProgress(inner))).toBe("2/5 inner")
	})

	it("runProgressOf leaves the exit joins out", () => {
		const runs = [nr("a", "ok"), nr("s/x", "running"), nr("s/__exit", "ok", { node_type: "join" }), nr("t", "pending")]
		expect(runProgressOf(runs)).toEqual({ done: 1, total: 3 })
	})
})

describe("results", () => {
	it("rollupResult carries no data and no decision, the earliest start and, once all settled, the latest finish", () => {
		const open = [
			ir(nr("s/a", "ok", { started_at: "2026-11-23T10:00:05Z", finished_at: "2026-11-23T10:00:06Z" })),
			ir(nr("s/b", "running", { started_at: "2026-11-23T10:00:02Z" }))
		]
		const r = rollupResult("s", open, { live: true, receivedAt: 42 })
		expect(r).toMatchObject({ node_id: "s", node_type: "subplaybook", status: "running", summary: "1/2 inner", data: null, error: null, can_decide: false, can_withdraw: false })
		expect(r.started_at).toBe("2026-11-23T10:00:02Z")
		expect(r.finished_at).toBeNull()
		expect(r.inner_rollup).toEqual({ settled: 1, total: 2 })
		expect(r.received_at).toBe(42)
		const done = [
			ir(nr("s/a", "ok", { started_at: "2026-11-23T10:00:05Z", finished_at: "2026-11-23T10:00:09Z" })),
			ir(nr("s/b", "error", { started_at: "2026-11-23T10:00:02Z", finished_at: "2026-11-23T10:00:03Z" }))
		]
		const d = rollupResult("s", done, { live: false })
		expect(d.status).toBe("error")
		expect(d.finished_at).toBe("2026-11-23T10:00:09Z")
		expect(isRollup(d)).toBe(true)
	})

	it("emptySubResult settles a sub-playbook that expanded to nothing", () => {
		const e = emptySubResult("s", 7)
		expect(e).toMatchObject({ status: "empty", summary: "0/0 inner", inner_rollup: { settled: 0, total: 0 }, data: null, received_at: 7 })
		expect(isRollup(e)).toBe(true)
		expect(isRollup(nr("s", "pending"))).toBe(false)
		expect(isRollup(null)).toBe(false)
	})
})

describe("labels", () => {
	const typeLabels = { prompt: "Prompt", format: "Format" }
	const long = `inner_${"x".repeat(294)}`

	it("innerLabel keeps a long name whole, else the type label, else the raw type", () => {
		expect(innerLabel({ name: long, node_type: "format" }, typeLabels)).toBe(long)
		expect(innerLabel({ name: null, node_type: "prompt" }, typeLabels)).toBe("Prompt")
		expect(innerLabel({ name: "  ", node_type: "unknown_type" }, typeLabels)).toBe("unknown_type")
	})

	it("runRowLabel: a canvas label wins; an inner row its own name or type; a top-level row its type", () => {
		const labels = { sub: "Enrich IP", tail: "tail_1" }
		expect(runRowLabel(nr("tail", "ok"), labels, typeLabels)).toBe("tail_1")
		expect(runRowLabel(nr("sub/ask", "ok", { node_type: "prompt" }), labels, typeLabels)).toBe("Prompt")
		expect(runRowLabel(nr("sub/ask", "ok", { node_type: "prompt", name: "enrich_ip__ask" }), labels, typeLabels)).toBe("enrich_ip__ask")
		expect(runRowLabel(nr("other", "ok", { node_type: "format" }), labels, typeLabels)).toBe("Format")
	})

	it("namespaceText names the outer block, then the nested path, else its raw id", () => {
		const labels = { sub: "Enrich IP" }
		expect(namespaceText("sub/ask", labels)).toBe("Enrich IP")
		expect(namespaceText("sub/b/c", labels)).toBe("Enrich IP › b")
		expect(namespaceText("gone/x", labels)).toBe("gone")
		expect(namespaceText("top", labels)).toBe("")
	})

	it("promptQuestionOf / promptOptionsOf read the prompt's data defensively", () => {
		expect(promptQuestionOf({ data: { question: "Contain?" } })).toBe("Contain?")
		expect(promptQuestionOf({ data: { question: " " } })).toBe("Choose an option")
		expect(promptQuestionOf(null)).toBe("Choose an option")
		expect(promptOptionsOf({ data: { options: ["a", 2, "b", null] } })).toEqual(["a", "b"])
		expect(promptOptionsOf({ data: { options: "a, b" } })).toEqual([])
		expect(promptOptionsOf({ data: ["a"] })).toEqual([])
	})
})

describe("innerRows", () => {
	const typeLabels = { prompt: "Prompt", velociraptor_quarantine: "Quarantine host", format: "Format" }
	const riskOf = (t: string) => (t === "velociraptor_quarantine" ? "change" : t === "prompt" ? "prompt" : "read")

	it("drops the exit, puts the rows with a card first, and fills risk, untrusted names and the prompt", () => {
		const runs: PlaybookNodeRun[] = [
			nr("sub/fmt", "ok"),
			nr("sub/q", "awaiting_approval", {
				node_type: "velociraptor_quarantine",
				data: { untrusted_sources: { hostname: { block_id: "sub/fetch" } } }
			}),
			nr("sub/ask", "awaiting_prompt", { node_type: "prompt", data: { question: "Contain?", options: ["Yes", "No"] } }),
			nr("sub/run", "running", { node_type: "velociraptor_quarantine", decided_by: "ana" }),
			nr("sub/__exit", "pending", { node_type: "join" })
		]
		const inner = gatherInnerRuns([{ id: "sub", type: "subplaybook" }], runs).get("sub") ?? []
		const rows = innerRows(inner, { typeLabels, riskOf, names: { "sub/fetch": "sub__fetch_host" } })
		expect(rows.map(r => r.nodeId)).toEqual(["sub/q", "sub/ask", "sub/run", "sub/fmt"])
		expect(rows.map(r => r.hasCard)).toEqual([true, true, true, false])
		expect(rows[0]).toMatchObject({ label: "Quarantine host", risk: "change", path: null, prompt: null })
		expect(rows[0].untrusted).toEqual([{ input: "hostname", source: "sub__fetch_host" }])
		expect(rows[1].prompt).toEqual({ question: "Contain?", options: ["Yes", "No"] })
	})

	it("a nested row carries its path; a running read block has no card", () => {
		const inner = gatherInnerRuns([{ id: "a", type: "subplaybook" }], [nr("a/b/c", "running")]).get("a") ?? []
		const [row] = innerRows(inner, { typeLabels, riskOf, names: {} })
		expect(row.path).toBe("b")
		expect(row.hasCard).toBe(false)
	})
})

describe("review fixes: precedence of a change that did not run", () => {
	it("denied and expired rank below pending and above ok; withdrawn stays below empty", () => {
		expect(rollupRank("pending")).toBeLessThan(rollupRank("denied"))
		expect(rollupRank("denied")).toBeLessThan(rollupRank("ok"))
		expect(rollupRank("expired")).toBeLessThan(rollupRank("ok"))
		expect(rollupRank("empty")).toBeLessThan(rollupRank("withdrawn"))
	})

	it("a containment whose quarantine expired never reads OK, and its summary says one did not run", () => {
		const inner = [ir(nr("sub/ask", "ok")), ir(nr("sub/q", "expired", { node_type: "velociraptor_quarantine" })), ir(nr("sub/note", "ok"))]
		const r = rollupResult("sub", inner, { live: false })
		expect(r.status).toBe("expired")
		expect(r.summary).toBe("3/3 inner · 1 not run")
		expect(notRunNote([ir(nr("s/a", "withdrawn")), ir(nr("s/b", "denied")), ir(nr("s/c", "skipped"), { deferred: true })])).toBe("2 not run")
		expect(notRunNote([ir(nr("s/a", "ok"))])).toBe("")
	})

	it("an error rollup names every inner block that failed, whole", () => {
		const long = `fmt_${"z".repeat(200)}`
		const inner = [ir(nr("sub/a", "error", { name: long })), ir(nr("sub/b", "error", { node_type: "prompt" })), ir(nr("sub/c", "ok"))]
		const label = (x: InnerRun) => innerLabel(x.run, { prompt: "Prompt" })
		const r = rollupResult("sub", inner, { live: false, label })
		expect(r.status).toBe("error")
		expect(r.error).toBe(`2 inner blocks failed: ${long}, Prompt`)
		expect(failedInnerText([ir(nr("sub/a", "error"))], label)).toBe("1 inner block failed: format")
		expect(failedInnerText([ir(nr("sub/a", "ok"))], label)).toBeNull()
	})
})

describe("review fixes: a skip the resume is about to run (the executor's second deferral rule)", () => {
	const isChange = (id: string) => id === "sub/q"
	// decide_respond's own answer: the prompt saved ok, the run marked running, the resume still in the background.
	function answered(): PlaybookNodeRun[] {
		return [
			nr("sub/ask", "ok", { node_type: "prompt", started_at: "2026-11-23T10:00:00Z", finished_at: "2026-11-23T10:00:05Z" }),
			nr("sub/dec", "skipped", { node_type: "decision", finished_at: "2026-11-23T10:00:01Z" }),
			nr("sub/q", "skipped", { node_type: "velociraptor_quarantine", finished_at: "2026-11-23T10:00:01Z" }),
			nr("sub/note", "skipped", { node_type: "alert_comment", finished_at: "2026-11-23T10:00:01Z" }),
			nr("sub/__exit", "skipped", { node_type: "join", name: null, finished_at: "2026-11-23T10:00:01Z" }),
			nr("tail", "skipped", { finished_at: "2026-11-23T10:00:01Z" })
		]
	}

	it("while the run is open, every skip behind the answered prompt is still to run", () => {
		expect([...deferredSkipIds(GRAPH, answered(), { runOpen: true, isChange })].sort()).toEqual(["sub/__exit", "sub/dec", "sub/note", "sub/q", "tail"])
		// once the run is over, nothing is deferred any more (the first rule alone)
		expect([...deferredSkipIds(GRAPH, answered(), { runOpen: false, isChange })]).toEqual([])
	})

	it("the block is under way, not OK: nothing but the prompt settled, and no finish time", () => {
		const inner = gatherInnerRuns(BLOCKS, answered(), { graph: GRAPH, runOpen: true, riskOf: t => (t === "velociraptor_quarantine" ? "change" : null) }).get("sub") ?? []
		const r = rollupResult("sub", inner, { live: true })
		expect(r.status).toBe("running")
		expect(r.summary).toBe("1/5 inner")
		expect(r.inner_rollup).toEqual({ settled: 1, total: 5 })
		expect(r.finished_at).toBeNull()
	})

	it("a skip whose upstream settled against it stays final, run open or not", () => {
		// a false Decision: the true branch's quarantine is closed for good; the rest ran
		const falseDecision = [
			nr("sub/ask", "ok"),
			nr("sub/dec", "blocked"),
			nr("sub/q", "skipped"),
			nr("sub/note", "ok"),
			nr("sub/__exit", "ok", { node_type: "join" }),
			nr("tail", "running")
		]
		expect([...deferredSkipIds(GRAPH, falseDecision, { runOpen: true, isChange })]).toEqual([])
		// a denied change closes its reader; an approved one saved ok lets it run
		const graph: PlaybookGraph = {
			nodes: [
				{ id: "q", type: "velociraptor_quarantine", inputs: {} },
				{ id: "after", type: "format", inputs: { x: { node: "q", path: "" } } }
			],
			edges: [{ source: "q", target: "after" }]
		}
		const change = (id: string) => id === "q"
		expect([...deferredSkipIds(graph, [nr("q", "denied"), nr("after", "skipped")], { runOpen: true, isChange: change })]).toEqual([])
		expect([...deferredSkipIds(graph, [nr("q", "error"), nr("after", "skipped")], { runOpen: true, isChange: change })]).toEqual([])
		expect([...deferredSkipIds(graph, [nr("q", "ok"), nr("after", "skipped")], { runOpen: true, isChange: change })]).toEqual(["after"])
	})

	it("wouldRun: a join needs one taken edge, a normal node every one, a branch edge its Decision's outcome", () => {
		const g: PlaybookGraph = {
			nodes: [
				{ id: "d", type: "decision", inputs: {} },
				{ id: "t", type: "format", inputs: {} },
				{ id: "f", type: "format", inputs: {} },
				{ id: "j", type: "join", inputs: {} },
				{ id: "both", type: "format", inputs: {} }
			],
			edges: [
				{ source: "d", target: "t", branch: "true" },
				{ source: "d", target: "f", branch: "false" },
				{ source: "t", target: "j" },
				{ source: "f", target: "j" },
				{ source: "t", target: "both" },
				{ source: "f", target: "both" }
			]
		}
		const node = (id: string) => g.nodes.find(n => n.id === id) ?? g.nodes[0]
		const st = new Map([
			["d", "ok"],
			["t", "ok"],
			["f", "skipped"]
		])
		const no = () => false
		expect(wouldRun(node("t"), g, st, no)).toBe(true)
		expect(wouldRun(node("f"), g, st, no)).toBe(false)
		expect(wouldRun(node("j"), g, st, no)).toBe(true)
		expect(wouldRun(node("both"), g, st, no)).toBe(false)
		expect(wouldRun(node("f"), g, new Map([["d", "blocked"]]), no)).toBe(true)
	})
})

describe("review fixes: labels", () => {
	const typeLabels = { prompt: "Prompt", format: "Format", velociraptor_quarantine: "Quarantine host" }

	it("stripOuterPrefix drops the inlined outer prefix (whole or shortened), never anything else", () => {
		expect(stripOuterPrefix("enrich_ip__ask_1", ["enrich_ip", "sub"])).toBe("ask_1")
		expect(stripOuterPrefix("enri__ask_1", ["enrich_ip"])).toBe("ask_1")
		expect(stripOuterPrefix("sub__ask", ["Enrich IP", "sub"])).toBe("ask")
		expect(stripOuterPrefix("outer__middle__leaf", ["outer"])).toBe("middle__leaf")
		expect(stripOuterPrefix("other__ask", ["enrich_ip", "sub"])).toBe("other__ask")
		expect(stripOuterPrefix("enrich_ip__", ["enrich_ip"])).toBe("enrich_ip__")
		expect(stripOuterPrefix("plain", ["enrich_ip"])).toBe("plain")
		expect(stripOuterPrefix("enrich_ip__ask", [])).toBe("enrich_ip__ask")
	})

	it("an inner label no longer repeats its badge; outerNamesOf reads the outer block's label and id", () => {
		const labels = { sub: "enrich_ip" }
		expect(outerNamesOf("sub/ask", labels)).toEqual(["enrich_ip", "sub"])
		expect(outerNamesOf("gone/ask", labels)).toEqual(["gone"])
		expect(outerNamesOf("top", labels)).toEqual([])
		expect(runRowLabel(nr("sub/ask", "ok", { node_type: "prompt", name: "enrich_ip__ask_1" }), labels, typeLabels)).toBe("ask_1")
		expect(innerLabel({ name: "enrich_ip__ask_1", node_type: "prompt" }, typeLabels, ["enrich_ip"])).toBe("ask_1")
	})

	it("logRowLabel names an inner block by its own name behind its outer block, so siblings of one type read apart", () => {
		const labels = { sub: "Enrich IP", tail: "tail_1" }
		const q1 = nr("sub/q1", "awaiting_approval", { node_type: "velociraptor_quarantine", name: "sub__isolate_web" })
		const q2 = nr("sub/q2", "awaiting_approval", { node_type: "velociraptor_quarantine", name: "sub__isolate_db" })
		expect(logRowLabel(q1, labels, typeLabels)).toBe("Enrich IP › isolate_web")
		expect(logRowLabel(q2, labels, typeLabels)).toBe("Enrich IP › isolate_db")
		expect(logRowLabel(nr("sub/b/c", "ok", { node_type: "prompt" }), labels, typeLabels)).toBe("Enrich IP › b › Prompt")
		expect(logRowLabel(nr("tail", "ok"), labels, typeLabels)).toBe("tail_1")
		expect(logRowLabel(nr("loose", "ok"), labels, typeLabels)).toBe("Format")
	})
})

describe("review fixes: innerRows shows the kind, the target and what needs attention", () => {
	const typeLabels = { prompt: "Prompt", velociraptor_quarantine: "Quarantine host", velociraptor_command: "Run command", format: "Format" }
	const riskOf = (t: string) => (t.startsWith("velociraptor_") ? "change" : t === "prompt" ? "prompt" : "read")

	it("a named change always carries its type label and what it runs", () => {
		const runs = [
			nr("sub/q", "awaiting_approval", {
				node_type: "velociraptor_quarantine",
				name: "Enrich IP__check reputation",
				data: { pending_inputs: { hostname: "dc01", action: "quarantine" } }
			}),
			nr("sub/c", "ok", { node_type: "velociraptor_command", data: { shell: "powershell" } })
		]
		const inner = gatherInnerRuns([{ id: "sub", type: "subplaybook" }], runs).get("sub") ?? []
		const rows = innerRows(inner, { typeLabels, riskOf, names: {}, outerNames: ["Enrich IP", "sub"] })
		expect(rows[0]).toMatchObject({ label: "check reputation", typeLabel: "Quarantine host", identifier: "quarantine" })
		expect(rows[1]).toMatchObject({ typeLabel: "Run command", identifier: "powershell" })
		expect(innerIdentifier({ node_type: "format", data: { x: 1 } })).toBeNull()
		expect(innerIdentifier({ node_type: "velociraptor_quarantine", data: null })).toBeNull()
	})

	it("orders cards, then failures and changes that did not run, then the rest; a deferred skip is flagged", () => {
		const runs = [
			nr("sub/a", "ok"),
			nr("sub/b", "error", { error: "boom" }),
			nr("sub/ask", "awaiting_prompt", { node_type: "prompt", data: { question: "Go?", options: ["Yes"] } }),
			nr("sub/q", "expired", { node_type: "velociraptor_quarantine" }),
			nr("sub/after", "skipped")
		]
		const graph: PlaybookGraph = {
			nodes: runs.map(r => ({ id: r.node_id, type: r.node_type, inputs: {} })),
			edges: [{ source: "sub/ask", target: "sub/after" }]
		}
		const inner = gatherInnerRuns([{ id: "sub", type: "subplaybook" }], runs, { graph }).get("sub") ?? []
		const rows = innerRows(inner, { typeLabels, riskOf, names: {} })
		expect(rows.map(r => r.nodeId)).toEqual(["sub/ask", "sub/b", "sub/q", "sub/a", "sub/after"])
		expect(rows.map(r => r.attention)).toEqual([false, true, true, false, false])
		expect(rows.find(r => r.nodeId === "sub/after")?.deferred).toBe(true)
	})
})

// --- CF-7: "on failure" edges in the deferred-skip port (executor.py _edge_taken / _branch_skipped) ----------
describe("wouldRun / deferredSkipIds: failure paths (CF-7)", () => {
	const g: PlaybookGraph = {
		nodes: [
			{ id: "a", type: "virustotal_ip", inputs: {} },
			{ id: "h", type: "format", inputs: { value1: { node: "a", path: "block_error" } } },
			{ id: "n", type: "format", inputs: {} },
			{ id: "r", type: "format", inputs: { value1: { node: "a", path: "malicious" } } },
			{ id: "m", type: "format", inputs: { value1: { node: "a", path: "block_status" } } }
		],
		edges: [
			{ source: "a", target: "h", branch: "failure" },
			{ source: "a", target: "n" }
		]
	}
	const nodeOf = (id: string) => g.nodes.find(x => x.id === id) ?? g.nodes[0]
	const no = () => false

	it("a failure edge runs its target only when the source errored with a known outcome", () => {
		expect(wouldRun(nodeOf("h"), g, new Map([["a", "ok"]]), no)).toBe(false)
		expect(wouldRun(nodeOf("h"), g, new Map([["a", "error"]]), no)).toBe(true)
		expect(wouldRun(nodeOf("h"), g, new Map([["a", "error"]]), no, new Set(["a"]))).toBe(false)
	})

	it("the plain edge beside it is not taken when the source errored, and is when it ran", () => {
		expect(wouldRun(nodeOf("n"), g, new Map([["a", "error"]]), no)).toBe(false)
		expect(wouldRun(nodeOf("n"), g, new Map([["a", "ok"]]), no)).toBe(true)
	})

	it("an ordinary reader of an errored source with a failure path is routed away; a block_status reader is not", () => {
		expect(wouldRun(nodeOf("r"), g, new Map([["a", "error"]]), no)).toBe(false)
		expect(wouldRun(nodeOf("m"), g, new Map([["a", "error"]]), no)).toBe(true)
		// after an unknown outcome a block_status read is still allowed; any other read closes
		expect(wouldRun(nodeOf("m"), g, new Map([["a", "error"]]), no, new Set(["a"]))).toBe(true)
		expect(wouldRun(nodeOf("r"), g, new Map([["a", "error"]]), no, new Set(["a"]))).toBe(false)
	})

	it("a source without a failure path keeps the rule from before (an error is a plain upstream)", () => {
		const plain: PlaybookGraph = { nodes: [{ id: "a", type: "x", inputs: {} }, { id: "b", type: "x", inputs: { v: { node: "a", path: "p" } } }], edges: [{ source: "a", target: "b" }] }
		expect(wouldRun(plain.nodes[1], plain, new Map([["a", "error"]]), no)).toBe(true)
	})

	it("a failure-path skip behind an ok source is final, not deferred, while the run is open", () => {
		const runs: (Pick<PlaybookNodeRun, "node_id" | "status"> & { data?: unknown })[] = [
			{ node_id: "a", status: "ok" },
			{ node_id: "h", status: "skipped" },
			{ node_id: "n", status: "awaiting_approval" }
		]
		expect([...deferredSkipIds(g, runs, { runOpen: true })]).not.toContain("h")
	})

	it("an errored source's may_have_run data reaches wouldRun: a failure-path skip behind it stays final", () => {
		const runs: (Pick<PlaybookNodeRun, "node_id" | "status"> & { data?: unknown })[] = [
			{ node_id: "a", status: "error", data: { may_have_run: true } },
			{ node_id: "h", status: "skipped" },
			{ node_id: "n", status: "awaiting_approval" }
		]
		expect([...deferredSkipIds(g, runs, { runOpen: true })]).not.toContain("h")
		const known = runs.map(r => (r.node_id === "a" ? { ...r, data: null } : r))
		expect([...deferredSkipIds(g, known, { runOpen: true })]).toContain("h")
	})
	it("differs from executor.py deferred_skips on purpose: an OUTCOME_UNKNOWN_SKIP stays final while the run is open", () => {
		// The backend's view holds statuses only, so it reads the errored source's failure edge as taken and would count
		// this skip as deferred (a cancel settling it `cancelled`); the client reads may_have_run from the row's data and
		// keeps the skip final, as a resume would. A plain-path skip behind the same source is final either way.
		const runs: (Pick<PlaybookNodeRun, "node_id" | "status"> & { data?: unknown })[] = [
			{ node_id: "a", status: "error", data: { may_have_run: true } },
			{ node_id: "h", status: "skipped" },
			{ node_id: "n", status: "skipped" },
			{ node_id: "r", status: "skipped" },
			{ node_id: "m", status: "awaiting_approval" }
		]
		const deferred = deferredSkipIds(g, runs, { runOpen: true })
		expect(deferred.has("h")).toBe(false)
		expect(deferred.has("n")).toBe(false)
		expect(deferred.has("r")).toBe(false)
		// with the same rows read by status alone (the backend's view), the failure-path skip would read as deferred
		const statusOnly = runs.map(r => ({ node_id: r.node_id, status: r.status }))
		expect(deferredSkipIds(g, statusOnly, { runOpen: true }).has("h")).toBe(true)
	})
})

describe("wouldRun / deferredSkipIds: looped logic and the Join wait (RB-2D)", () => {
	const no = () => false
	const LOOP = { node: "ev", path: "events" }
	/** `src` (a logic block, looped or not) followed by a NodeRef reader, a for-each reader and a plain edge target. */
	function logicGraph(type: string, looped: boolean): PlaybookGraph {
		return {
			nodes: [
				{ id: "ev", type: "event_search", inputs: {} },
				{ id: "src", type, inputs: {}, foreach: looped ? LOOP : null },
				{ id: "reader", type: "format", inputs: { value1: { node: "src", path: "value" } } },
				{ id: "each", type: "format", inputs: {}, foreach: { node: "src", path: "items" } },
				{ id: "after", type: "format", inputs: {} }
			],
			edges: [
				{ source: "ev", target: "src" },
				{ source: "src", target: "after" }
			]
		}
	}
	const at = (g: PlaybookGraph, id: string) => g.nodes.find(n => n.id === id) ?? g.nodes[0]
	const errored = new Map([
		["ev", "ok"],
		["src", "error"]
	])

	it("a NodeRef reader of a looped logic block never runs (the same graph without the loop does)", () => {
		for (const type of ["decision", "prompt", "join", "subplaybook"]) {
			expect([type, wouldRun(at(logicGraph(type, true), "reader"), logicGraph(type, true), errored, no)]).toEqual([type, false])
			expect([type, wouldRun(at(logicGraph(type, false), "reader"), logicGraph(type, false), errored, no)]).toEqual([type, true])
		}
	})

	it("a for-each over a looped logic block's list never runs", () => {
		const g = logicGraph("prompt", true)
		expect(wouldRun(at(g, "each"), g, errored, no)).toBe(false)
		const plain = logicGraph("prompt", false)
		expect(wouldRun(at(plain, "each"), plain, errored, no)).toBe(true)
	})

	it("a plain edge out of a looped logic block is never taken", () => {
		const g = logicGraph("join", true)
		expect(wouldRun(at(g, "after"), g, errored, no)).toBe(false)
		const plain = logicGraph("join", false)
		expect(wouldRun(at(plain, "after"), plain, errored, no)).toBe(true)
	})

	it("a looped source with no status yet is ignored, as the executor does", () => {
		const g = logicGraph("decision", true)
		const none = new Map([["ev", "ok"]])
		expect(wouldRun(at(g, "reader"), g, none, no)).toBe(true)
		expect(wouldRun(at(g, "each"), g, none, no)).toBe(true)
		expect(wouldRun(at(g, "after"), g, none, no)).toBe(true)
	})

	/** A Join fed by `a` (a looped Decision), `b` (behind a gate `g0`) and `c`. */
	const JOIN: PlaybookGraph = {
		nodes: [
			{ id: "ev", type: "event_search", inputs: {} },
			{ id: "a", type: "decision", inputs: {}, foreach: LOOP },
			{ id: "g0", type: "velociraptor_quarantine", inputs: {} },
			{ id: "b", type: "format", inputs: {} },
			{ id: "c", type: "format", inputs: {} },
			{ id: "j", type: "join", inputs: {} }
		],
		edges: [
			{ source: "ev", target: "a" },
			{ source: "g0", target: "b" },
			{ source: "a", target: "j" },
			{ source: "b", target: "j" },
			{ source: "c", target: "j" }
		]
	}
	const joinNode = at(JOIN, "j")
	const change = (id: string) => id === "g0"

	it("a Join never counts a looped logic block as a branch taken, but runs through a sibling that was", () => {
		expect(wouldRun(joinNode, JOIN, new Map([["a", "error"]]), change)).toBe(false)
		expect(
			wouldRun(
				joinNode,
				JOIN,
				new Map([
					["a", "error"],
					["g0", "denied"],
					["b", "skipped"]
				]),
				change
			)
		).toBe(false)
		expect(
			wouldRun(
				joinNode,
				JOIN,
				new Map([
					["a", "error"],
					["c", "ok"]
				]),
				change
			)
		).toBe(true)
	})

	it("rB-1: a Join waits while an incoming branch is open, or a skip only deferred behind one", () => {
		const ok = (extra: [string, string][]) => new Map<string, string>([["c", "ok"], ...extra])
		expect(wouldRun(joinNode, JOIN, ok([]), change)).toBe(true)
		expect(wouldRun(joinNode, JOIN, ok([["b", "awaiting_approval"]]), change)).toBe(false)
		expect(wouldRun(joinNode, JOIN, ok([["b", "pending"]]), change)).toBe(false)
		expect(wouldRun(joinNode, JOIN, ok([["b", "awaiting_prompt"]]), change)).toBe(false)
		expect(wouldRun(joinNode, JOIN, ok([["b", "interrupted"]]), change)).toBe(false)
		expect(
			wouldRun(
				joinNode,
				JOIN,
				ok([
					["g0", "awaiting_approval"],
					["b", "skipped"]
				]),
				change
			)
		).toBe(false)
	})

	it("rB-1: a settled closure never holds a Join: a final skip or a denied change on another branch", () => {
		const settled = new Map([
			["c", "ok"],
			["g0", "denied"],
			["b", "skipped"]
		])
		expect(wouldRun(joinNode, JOIN, settled, change)).toBe(true)
		const deniedEdge: PlaybookGraph = {
			nodes: [...JOIN.nodes],
			edges: [
				{ source: "g0", target: "j" },
				{ source: "c", target: "j" }
			]
		}
		expect(
			wouldRun(
				at(deniedEdge, "j"),
				deniedEdge,
				new Map([
					["g0", "denied"],
					["c", "ok"]
				]),
				change
			)
		).toBe(true)
	})

	// The Join case below holds with or without RB-1's wait in wouldRun: `j` depends on `b` (an edge source), so
	// deferredSkipIds' first rule already defers it, as runs.deferred_skipped_ids does first in the backend. The
	// wouldRun cases above are RB-1's own assertions; this one pins that the surfaces keep reading it as deferred.
	it("deferredSkipIds: a skip behind a looped Decision is final (never 'Waiting'); a Join behind an approval is deferred", () => {
		const g = logicGraph("decision", true)
		const rows = [nr("ev", "ok"), nr("src", "error", { node_type: "decision" }), nr("reader", "skipped"), nr("each", "skipped"), nr("after", "skipped")]
		expect([...deferredSkipIds(g, rows, { runOpen: true })]).toEqual([])
		const plain = logicGraph("decision", false)
		expect([...deferredSkipIds(plain, rows, { runOpen: true })].sort()).toEqual(["after", "each", "reader"])
		const waiting = [nr("c", "ok"), nr("g0", "awaiting_approval", { node_type: "velociraptor_quarantine" }), nr("b", "skipped"), nr("j", "skipped", { node_type: "join" })]
		expect([...deferredSkipIds(JOIN, waiting, { runOpen: true, isChange: change })].sort()).toEqual(["b", "j"])
	})
})

describe("rowsAsShown: a block behind an open one has not started", () => {
	const graph = {
		nodes: ["ask", "check", "act", "gate", "off"].map(id => ({ id, type: "x", inputs: {} })),
		edges: [
			{ source: "ask", target: "check" },
			{ source: "check", target: "act" },
			{ source: "gate", target: "off" }
		]
	} as unknown as PlaybookGraph
	const row = (node_id: string, status: string) => ({ node_id, node_type: "x", status, summary: status === "skipped" ? "Skipped" : "" }) as PlaybookNodeRun
	const rows = (ask: string) => [row("ask", ask), row("check", "skipped"), row("act", "skipped"), row("gate", "denied"), row("off", "skipped")]

	it("while a prompt waits, what comes after it is pending with nothing said; a skip behind a denied change is final", () => {
		const shown = rowsAsShown(rows("awaiting_prompt"), graph, { runOpen: true })
		expect(shown.map(r => r.status)).toEqual(["awaiting_prompt", "pending", "pending", "denied", "skipped"])
		expect(shown[1].summary).toBe("")
		expect(shown[4].summary).toBe("Skipped")
	})

	it("once the run is over every row is the server's, and the rows given are never changed", () => {
		const given = rows("awaiting_prompt")
		rowsAsShown(given, graph, { runOpen: true })
		expect(given[1].status).toBe("skipped")
		expect(rowsAsShown(rows("expired"), graph, { runOpen: false }).map(r => r.status)).toEqual(["expired", "skipped", "skipped", "denied", "skipped"])
	})
})
