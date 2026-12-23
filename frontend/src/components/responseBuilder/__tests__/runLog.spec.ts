import type { LogEntry, RunSnapshot } from "../runLog"
/**
 * runLog (D17): the pure run-log derivation. diffRun(prev, next) is a function of two run snapshots →
 * ordered entries; prev === null reconstructs the whole log, an incremental prev emits only the delta,
 * and every summary and error text survives in full. Pure; no Vue, no I/O, no clock inside diffRun.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { diffRun, formatLog, logEntryKeys, nodeEvents, resolvedInputs, viewedRunEntities } from "../runLog"

const POLL = 1_700_000_000_000

function node(partial: Partial<PlaybookNodeRun> & { node_id: string }): PlaybookNodeRun {
	return { node_type: "virustotal_ioc", status: "pending", summary: "", ...partial }
}

function snap(partial: Partial<RunSnapshot> & { nodes: PlaybookNodeRun[] }): RunSnapshot {
	return {
		run_id: "run-abc",
		status: "completed",
		dry_run: false,
		created_at: "2026-11-17T10:00:00",
		completed_at: "2026-11-17T10:00:05",
		node_count: partial.nodes.length,
		ok_count: partial.nodes.filter(n => n.status === "ok").length,
		entities: {},
		pollTime: POLL,
		...partial
	}
}

const twoOk = [
	node({ node_id: "a", status: "ok", summary: "VirusTotal: 3/70 malicious", started_at: "2026-11-17T10:00:01", finished_at: "2026-11-17T10:00:02" }),
	node({ node_id: "b", status: "ok", summary: "OpenCTI: 1 indicator", started_at: "2026-11-17T10:00:03", finished_at: "2026-11-17T10:00:04" })
]

describe("diffRun — reconstruct the whole log from one snapshot", () => {
	it("emits run_started first, a started+settled entry per node in run order, then a final SUCCESS line", () => {
		const entries = diffRun(null, snap({ nodes: twoOk }), { pollTime: POLL })
		expect(entries[0].event).toBe("run started")
		expect(entries[0].nodeId).toBe(null)
		// a → started, a → OK, b → started, b → OK, then the final line
		const nodeEvents = entries.filter(e => e.nodeId)
		expect(nodeEvents.map(e => `${e.nodeId}:${e.event}`)).toEqual(["a:block started", "a:OK", "b:block started", "b:OK"])
		const last = entries[entries.length - 1]
		expect(last.nodeId).toBe(null)
		expect(last.text).toBe("SUCCESS · 2 ok · 2 nodes")
	})

	it("orders nodes by their start time, whatever order the snapshot lists them in", () => {
		const reversed = snap({ nodes: [twoOk[1], twoOk[0]] })
		const order = diffRun(null, reversed, { pollTime: POLL })
			.filter(e => e.event === "block started")
			.map(e => e.nodeId)
		expect(order).toEqual(["a", "b"])
	})

	it("an OK entry carries the duration and the full summary", () => {
		const entries = diffRun(null, snap({ nodes: twoOk }), { pollTime: POLL })
		const ok = entries.find(e => e.nodeId === "a" && e.event === "OK")
		// RB-19: whole-second times read "1 s", never "1.0s"
		expect(ok?.text).toBe("1 s · VirusTotal: 3/70 malicious")
	})

	it("an OK entry at millisecond precision keeps its fraction (RB-19)", () => {
		const nodes = [node({ node_id: "a", status: "ok", summary: "done", started_at: "2026-11-17T10:00:01.100Z", finished_at: "2026-11-17T10:00:02.400Z" })]
		const ok = diffRun(null, snap({ nodes }), { pollTime: POLL }).find(e => e.nodeId === "a" && e.event === "OK")
		expect(ok?.text).toBe("1.3 s · done")
	})
})

describe("diffRun — incremental delta", () => {
	it("a running→ok node yields only its OK line in full; identical prev==next emits []", () => {
		const prev = snap({
			status: "running",
			completed_at: null,
			nodes: [node({ node_id: "a", status: "running", summary: "", started_at: "2026-11-17T10:00:01" })]
		})
		const next = snap({
			status: "running",
			completed_at: null,
			nodes: [node({ node_id: "a", status: "ok", summary: "done", started_at: "2026-11-17T10:00:01", finished_at: "2026-11-17T10:00:02" })]
		})
		const delta = diffRun(prev, next, { pollTime: POLL })
		expect(delta.map(e => e.event)).toEqual(["OK"])
		expect(delta[0].text).toBe("1 s · done")
		expect(diffRun(next, next, { pollTime: POLL })).toEqual([])
	})

	it("the final line is emitted only on the transition into a terminal status", () => {
		const running = snap({ status: "running", completed_at: null, nodes: twoOk })
		const done = snap({ status: "completed", nodes: twoOk })
		// running → running: no final line
		expect(diffRun(running, running, { pollTime: POLL }).some(e => e.event === "run")).toBe(false)
		// running → completed: one final line
		const transition = diffRun(running, done, { pollTime: POLL }).filter(e => e.event === "run")
		expect(transition).toHaveLength(1)
		expect(transition[0].text).toBe("SUCCESS · 2 ok · 2 nodes")
	})
})

describe("diffRun — full text is never cut", () => {
	it("a ~5000-char summary and a long error appear in full, with no ellipsis or slice", () => {
		const bigSummary = "S".repeat(5000)
		const bigError = `Traceback: ${"x".repeat(4000)}`
		const nodes = [
			node({ node_id: "a", status: "ok", summary: bigSummary, started_at: "2026-11-17T10:00:01", finished_at: "2026-11-17T10:00:02" }),
			node({ node_id: "b", status: "error", error: bigError, started_at: "2026-11-17T10:00:03", finished_at: "2026-11-17T10:00:03" })
		]
		const entries = diffRun(null, snap({ status: "failed", nodes }), { pollTime: POLL })
		const ok = entries.find(e => e.nodeId === "a" && e.event === "OK")
		const err = entries.find(e => e.nodeId === "b" && e.event === "error")
		expect(ok?.text.includes(bigSummary)).toBe(true)
		expect(err?.text).toBe(bigError)
		expect(err?.text.includes("…")).toBe(false)
		expect(entries[entries.length - 1].text).toBe("FAILED · 1 ok · 2 nodes")
	})
})

describe("diffRun — approvals and prompts", () => {
	it("a run held only by a prompt ends its log waiting for an answer, one held by an approval too for the approval", () => {
		const prompt = node({ node_id: "p", node_type: "prompt", status: "awaiting_prompt", summary: "", finished_at: null })
		const approval = node({ node_id: "c", node_type: "copilot_action", status: "awaiting_approval", summary: "", finished_at: null })
		const opts = { pollTime: POLL }
		const held = (nodes: PlaybookNodeRun[]) => snap({ status: "awaiting_approval", completed_at: null, nodes })
		const last = (entries: LogEntry[]) => entries[entries.length - 1]?.text
		expect(last(diffRun(null, held([prompt]), opts))).toMatch(/^WAITING FOR ANSWER · /)
		expect(last(diffRun(null, held([prompt, approval]), opts))).toMatch(/^WAITING FOR APPROVAL · /)

		// the approval decided while the prompt still waits: the server's status is the same, what it waits for isn't
		const both = held([prompt, approval])
		const answerOnly = held([prompt, node({ ...approval, status: "ok", summary: "ran", decided_by: "alice", finished_at: "2026-11-17T10:00:09" })])
		expect(last(diffRun(both, answerOnly, opts))).toMatch(/^WAITING FOR ANSWER · /)
		expect(diffRun(answerOnly, answerOnly, opts)).toEqual([])
	})

	it("an awaiting_approval node names the approver roles and the untrusted inputs, then decided_by", () => {
		const awaiting = node({
			node_id: "c",
			node_type: "copilot_action",
			status: "awaiting_approval",
			summary: "",
			started_at: "2026-11-17T10:00:01",
			data: { untrusted_sources: { command: { block_id: "a", block_name: "virustotal_1", block_type: "virustotal_ioc" } } }
		})
		const opts = { pollTime: POLL, labels: { a: "virustotal_1" }, scopes: { copilot_action: ["admin", "responder"] } }
		const entries = diffRun(null, snap({ status: "awaiting_approval", completed_at: null, nodes: [awaiting] }), opts)
		const line = entries.find(e => e.event === "awaiting approval")
		expect(line?.text).toContain("admin")
		expect(line?.text).toContain("responder")
		expect(line?.text).toContain("command")
		expect(line?.text).toContain("virustotal_1")
		// the final line while a decision is pending
		expect(entries[entries.length - 1].text).toBe("WAITING FOR APPROVAL · 0 ok · 1 nodes")

		// once approved and run
		const approved = node({ ...awaiting, status: "ok", summary: "ran", decided_by: "alice", finished_at: "2026-11-17T10:00:09" })
		const decided = diffRun(
			snap({ status: "awaiting_approval", completed_at: null, nodes: [awaiting] }),
			snap({ status: "completed", nodes: [approved] }),
			opts
		)
		expect(decided.find(e => e.event === "decided")?.text).toBe("approved by alice")

		// a denial reads "denied by X"
		const denied = node({ ...awaiting, status: "denied", decided_by: "bob" })
		const deniedLog = diffRun(null, snap({ status: "completed", nodes: [denied] }), opts)
		expect(deniedLog.find(e => e.event === "decided")?.text).toBe("denied by bob")
	})

	it("an awaiting_prompt node names its question; blocked is 'not taken', skipped is 'skipped'", () => {
		const prompt = node({ node_id: "p", node_type: "prompt", status: "awaiting_prompt", started_at: "2026-11-17T10:00:01", data: { question: "Isolate the host?" } })
		const log = diffRun(null, snap({ status: "awaiting_approval", completed_at: null, nodes: [prompt] }), { pollTime: POLL })
		expect(log.find(e => e.event === "waiting for answer")?.text).toBe("Isolate the host?")

		const blocked = node({ node_id: "x", status: "blocked", finished_at: "2026-11-17T10:00:02" })
		const skipped = node({ node_id: "y", status: "skipped", finished_at: "2026-11-17T10:00:02" })
		const settle = diffRun(null, snap({ nodes: [blocked, skipped] }), { pollTime: POLL })
		expect(settle.find(e => e.nodeId === "x")?.event).toBe("not taken")
		expect(settle.find(e => e.nodeId === "y")?.event).toBe("skipped")
	})
})

describe("diffRun — timestamps and purity", () => {
	it("stamps from started_at/finished_at and falls back to opts.pollTime when absent", () => {
		const pending = node({ node_id: "a", status: "awaiting_approval" }) // no started_at
		const entries = diffRun(null, snap({ status: "awaiting_approval", completed_at: null, created_at: null, nodes: [pending] }), { pollTime: POLL })
		const runStart = entries.find(e => e.event === "run started")
		const started = entries.find(e => e.event === "block started")
		expect(runStart?.ts).toBe(POLL) // created_at null → pollTime
		expect(started?.ts).toBe(POLL) // started_at absent → pollTime
	})
})

describe("nodeEvents", () => {
	it("a pending node has no events; an ok node has started+settled", () => {
		expect([...nodeEvents(node({ node_id: "a", status: "pending" }))]).toEqual([])
		expect([...nodeEvents(node({ node_id: "a", status: "ok", finished_at: "2026-11-17T10:00:02" }))].sort()).toEqual(["settled", "started"])
	})
})

describe("resolvedInputs", () => {
	it("resolves a literal, an entity, a node path and the for-each marker", () => {
		const run = { entities: { ip: "203.0.113.5" }, resultsById: { a: { data: { reputation: { score: 7 } } } } }
		const rows = resolvedInputs(
			{ bindings: { note: "fixed", target: { entity: "ip" }, score: { node: "a", path: "reputation.score" }, each: { item: "value" } }, result: null },
			run
		)
		expect(rows.find(r => r.name === "note")).toEqual({ name: "note", value: "fixed", kind: "literal" })
		expect(rows.find(r => r.name === "target")).toEqual({ name: "target", value: "203.0.113.5", kind: "entity" })
		expect(rows.find(r => r.name === "score")).toEqual({ name: "score", value: "7", kind: "node" })
		expect(rows.find(r => r.name === "each")).toEqual({ name: "each", value: "(per for-each item)", kind: "item" })
	})

	it("returns pending_inputs verbatim for an awaiting_approval node", () => {
		const rows = resolvedInputs({ bindings: { hostname: { entity: "host" } }, result: { data: { pending_inputs: { hostname: "web-01", command: "whoami" } } } }, {
			entities: { host: "ignored-because-pending" },
			resultsById: {}
		})
		expect(rows).toEqual([
			{ name: "hostname", value: "web-01", kind: "pending" },
			{ name: "command", value: "whoami", kind: "pending" }
		])
	})
})

describe("formatLog", () => {
	it("joins every entry to full text with the resolved block name and no truncation", () => {
		const bigSummary = "Z".repeat(3000)
		const entries = diffRun(null, snap({ nodes: [node({ node_id: "a", status: "ok", summary: bigSummary, started_at: "2026-11-17T10:00:01", finished_at: "2026-11-17T10:00:02" })] }), { pollTime: POLL })
		const text = formatLog(entries, id => (id === "a" ? "virustotal_1" : "run"))
		expect(text).toContain("virustotal_1")
		expect(text.includes(bigSummary)).toBe(true)
		expect(text.includes("…")).toBe(false)
	})
})

// D28: a withdrawn change reads "withdrawn by X" (muted), never "approved".
describe("diffRun — a withdrawn change (D28)", () => {
	it("logs the launcher's withdrawal", () => {
		const withdrawn = node({ node_id: "q", node_type: "velociraptor_quarantine", status: "withdrawn", decided_by: "ana", started_at: "2026-11-17T10:00:01" })
		const entries = diffRun(null, snap({ status: "completed", nodes: [withdrawn] }), { pollTime: POLL })
		const decided = entries.find(e => e.event === "decided")
		expect(decided?.text).toBe("withdrawn by ana")
		expect(decided?.level).toBe("muted")
		expect(entries.some(e => e.text.includes("approved by"))).toBe(false)
	})
})

// R17/R18 rows in the log: a cancel stamps the canceller as decided_by on the awaiting rows it moves to `cancelled`,
// which is no approval; a pending block cancelled before it started never "started"; interrupted, dismissed and
// cancelled blocks get their own outcome line, and a cancelled or interrupted run its final line.
describe("diffRun — cancelled, interrupted and dismissed (D33/D34)", () => {
	const at = "2026-11-17T10:00:01"

	it("a cancelled prompt still reads 'waiting for answer', then 'cancelled · by ana', never approved", () => {
		const p = node({ node_id: "p", node_type: "prompt", status: "cancelled", decided_by: "ana", started_at: at, data: { question: "Continue?" } })
		const log = diffRun(null, snap({ status: "cancelled", nodes: [p] }), { pollTime: POLL })
		const events = log.filter(e => e.nodeId === "p").map(e => `${e.event}|${e.text}`)
		expect(events).toEqual(["block started|", "waiting for answer|Continue?", "cancelled|by ana"])
		expect(log.some(e => e.event === "decided" || e.text.includes("approved") || e.event === "awaiting approval")).toBe(false)
		expect(log.find(e => e.event === "cancelled")?.level).toBe("muted")
	})

	it("a cancelled change awaiting approval reads 'awaiting approval' then 'cancelled · by ana', never 'approved by'", () => {
		const q = node({ node_id: "q", node_type: "velociraptor_quarantine", status: "cancelled", decided_by: "ana" })
		const log = diffRun(null, snap({ status: "cancelled", nodes: [q] }), { pollTime: POLL })
		expect(log.filter(e => e.nodeId === "q").map(e => e.event)).toEqual(["block started", "awaiting approval", "cancelled"])
		expect(log.find(e => e.event === "cancelled")?.text).toBe("by ana")
		expect(log.some(e => e.text.includes("approved by"))).toBe(false)
	})

	it("a pending block cancelled before it started has no 'block started' entry, only 'cancelled'", () => {
		const c = node({ node_id: "c", node_type: "format", status: "cancelled", summary: "Run cancelled" })
		const log = diffRun(null, snap({ status: "cancelled", nodes: [c] }), { pollTime: POLL })
		expect(log.filter(e => e.nodeId === "c").map(e => `${e.event}|${e.text}`)).toEqual(["cancelled|Run cancelled"])
		expect(log[log.length - 1].text).toBe("CANCELLED · 0 ok · 1 nodes")
		expect(log[log.length - 1].level).toBe("muted")
	})

	it("a live poll from awaiting_prompt to cancelled appends only the cancelled line and the run's final line", () => {
		const waiting = node({ node_id: "p", node_type: "prompt", status: "awaiting_prompt", started_at: at, data: { question: "Continue?" } })
		const cancelled = node({ ...waiting, status: "cancelled", decided_by: "ana" })
		const delta = diffRun(snap({ status: "awaiting_approval", completed_at: null, nodes: [waiting] }), snap({ status: "cancelled", nodes: [cancelled] }), { pollTime: POLL })
		expect(delta.map(e => e.event)).toEqual(["cancelled", "run"])
		expect(delta[1].text).toBe("CANCELLED · 0 ok · 1 nodes")
	})

	it("an interrupted block reads 'interrupted — may have run' only when its data says so; a re-run still logs its outcome", () => {
		const may = node({ node_id: "w", node_type: "alert_comment", status: "interrupted", started_at: at, data: { may_have_run: true }, error: "Backend restarted" })
		const log = diffRun(null, snap({ status: "interrupted", completed_at: null, nodes: [may] }), { pollTime: POLL })
		const line = log.find(e => e.nodeId === "w" && e.event.startsWith("interrupted"))
		expect(line?.event).toBe("interrupted — may have run")
		expect(line?.text).toBe("Backend restarted")
		expect(line?.level).toBe("warn")
		expect(log[log.length - 1].text).toBe("INTERRUPTED · 0 ok · 1 nodes")
		const plain = node({ node_id: "r", node_type: "virustotal_ioc", status: "interrupted", started_at: at, data: { may_have_run: false } })
		expect(diffRun(null, snap({ status: "interrupted", nodes: [plain] }), { pollTime: POLL }).some(e => e.event === "interrupted")).toBe(true)
		// re-run after the interruption: the delta carries its OK line
		const rerun = node({ ...may, status: "ok", summary: "Commented", attempt: 1, finished_at: "2026-11-17T10:00:09", data: null, error: null })
		const delta = diffRun(snap({ status: "interrupted", completed_at: null, nodes: [may] }), snap({ status: "completed", nodes: [rerun] }), { pollTime: POLL })
		expect(delta.map(e => e.event)).toEqual(["OK", "run"])
	})

	it("a dismissed block reads 'dismissed (not re-run)'", () => {
		const d = node({ node_id: "w", node_type: "alert_comment", status: "dismissed", summary: "Skipped by ana", started_at: at })
		const log = diffRun(null, snap({ status: "completed", nodes: [d] }), { pollTime: POLL })
		expect(log.find(e => e.nodeId === "w" && e.event === "dismissed (not re-run)")?.text).toBe("Skipped by ana")
		expect(nodeEvents(node({ node_id: "x", status: "dismissed" })).has("started")).toBe(false)
	})

	it("an answered prompt reads 'answered by', an approved change 'approved by'", () => {
		const p = node({ node_id: "p", node_type: "prompt", status: "ok", decided_by: "bo", started_at: at, data: { question: "Go?", answer: "Yes" } })
		expect(diffRun(null, snap({ nodes: [p] }), { pollTime: POLL }).find(e => e.event === "decided")?.text).toBe("answered by bo")
	})
})

// --- CF-7: the run log on failure paths -------------------------------------------------------------------
describe("runLog: failure paths (CF-7)", () => {
	const at = "2026-11-17T10:00:01"

	it("a failure-path skip logs the backend's text verbatim, the would-refuse reason included", () => {
		for (const summary of [
			"Skipped: an upstream block failed, so its failure path was taken instead of this one",
			"Skipped: on a failure path, and the upstream block did not fail",
			"Skipped: an upstream block may have run but did not confirm it, so neither of its paths ran",
			"Dry run — would run only if an upstream block fails; would be refused: <script>x</script>"
		]) {
			const log = diffRun(null, snap({ nodes: [node({ node_id: "h", node_type: "format", status: "skipped", summary, data: { dry_run: true, failure_path: true } })] }), { pollTime: POLL })
			expect(log.find(e => e.nodeId === "h" && e.event === "skipped")?.text).toBe(summary)
		}
	})

	it("an error after which the block may have run reads 'error — may have run'; a plain error is unchanged", () => {
		const may = node({ node_id: "q", node_type: "velociraptor_quarantine", status: "error", started_at: at, finished_at: at, data: { may_have_run: true }, error: "no answer" })
		const plain = node({ node_id: "v", status: "error", started_at: at, finished_at: at, error: "bad key" })
		const log = diffRun(null, snap({ status: "failed", nodes: [may, plain] }), { pollTime: POLL })
		expect(log.find(e => e.nodeId === "q" && e.level === "error")).toMatchObject({ event: "error — may have run", text: "no answer" })
		expect(log.find(e => e.nodeId === "v" && e.level === "error")).toMatchObject({ event: "error", text: "bad key" })
	})
})

// DE-3: a dry run's log never says OK or SUCCESS: its blocks "would run" and the run "finished", in the info level
// (warn when it found a block the real run would refuse).
describe("diffRun: a dry run (DE-3)", () => {
	it("logs 'would run' blocks and a DRY RUN FINISHED line, all info, never OK or SUCCESS", () => {
		const nodes = [
			node({ node_id: "a", status: "ok", summary: "Dry run — would execute", finished_at: "2026-11-17T10:00:02", data: { dry_run: true } }),
			node({ node_id: "b", status: "ok", summary: "Dry run — would be refused: untrusted", finished_at: "2026-11-17T10:00:03", data: { dry_run: true, would_refuse: "untrusted" } }),
			node({ node_id: "c", node_type: "format", status: "skipped", summary: "Dry run — would run only if an upstream block fails", data: { dry_run: true, failure_path: true } })
		]
		const log = diffRun(null, snap({ dry_run: true, nodes }), { pollTime: POLL })
		expect(log.find(e => e.nodeId === "a" && e.event !== "block started")).toMatchObject({ level: "info", event: "would run", text: "Dry run — would execute" })
		expect(log.find(e => e.nodeId === "b" && e.event !== "block started")).toMatchObject({ level: "warn", event: "would be refused" })
		const final = log[log.length - 1]
		// a refusal found: the warn level, never the green one
		expect(final).toMatchObject({ level: "warn", nodeId: null, event: "run", text: "DRY RUN FINISHED · 1 would run · 1 would be refused · 1 skipped (failure path) · 3 nodes" })
		expect(log.some(e => e.event === "OK" || e.level === "ok" || e.text.includes("SUCCESS"))).toBe(false)
	})

	it("a live run's log is unchanged", () => {
		const log = diffRun(null, snap({ nodes: twoOk }), { pollTime: POLL })
		expect(log.filter(e => e.event === "OK")).toHaveLength(2)
		expect(log[log.length - 1]).toMatchObject({ level: "ok", text: "SUCCESS · 2 ok · 2 nodes" })
	})
})

// DE-3 review: a dry run's final line counts what would run, whatever it ended on, and is info when nothing was refused.
describe("diffRun: a dry run's final line (DE-3)", () => {
	const dryOk = (id: string) => node({ node_id: id, status: "ok", summary: "Dry run — would execute", finished_at: "2026-11-17T10:00:02", data: { dry_run: true } })

	it("a finished dry run with nothing refused is logged at the info level", () => {
		const log = diffRun(null, snap({ dry_run: true, nodes: [dryOk("a"), dryOk("b")] }), { pollTime: POLL })
		expect(log[log.length - 1]).toMatchObject({ level: "info", text: "DRY RUN FINISHED · 2 would run · 2 nodes" })
	})

	it("a dry run that failed, was cancelled or was interrupted keeps its word and level, and never counts blocks as 'ok'", () => {
		for (const [status, word, level] of [
			["failed", "FAILED", "error"],
			["cancelled", "CANCELLED", "muted"],
			["interrupted", "INTERRUPTED", "warn"]
		] as const) {
			const log = diffRun(null, snap({ status, dry_run: true, nodes: [dryOk("a"), dryOk("b"), node({ node_id: "c", status: "error", error: "bad" })] }), { pollTime: POLL })
			const final = log[log.length - 1]
			expect(final).toMatchObject({ level, nodeId: null, event: "run" })
			expect(final.text).toMatch(new RegExp(`^${word} · 2 would run · \\d+ nodes$`))
			expect(final.text).not.toMatch(/\bok\b/)
		}
	})
})

// PB-10: the viewed run's own entity values, and a stable key per log entry
describe("viewedRunEntities (PB-10)", () => {
	it("reads the run's status once it has one, the builder's only before", () => {
		const builder = { host: "db-02" }
		expect(viewedRunEntities({ entities: { host: "web-01" } }, builder)).toEqual({ host: "web-01" })
		expect(viewedRunEntities({}, builder)).toEqual({})
		expect(viewedRunEntities({ entities: null }, builder)).toEqual({})
		expect(viewedRunEntities(null, builder)).toEqual({ host: "db-02" })
		expect(viewedRunEntities(undefined, undefined)).toEqual({})
	})

	it("returns a copy", () => {
		const status = { entities: { host: "web-01" } }
		const out = viewedRunEntities(status, null)
		out.host = "changed"
		expect(status.entities.host).toBe("web-01")
		const builder = { host: "db-02" }
		const own = viewedRunEntities(null, builder)
		own.host = "changed"
		expect(builder.host).toBe("db-02")
	})
})

describe("logEntryKeys (PB-10)", () => {
	it("keys by block and event, 'run' for a run line, a repeat numbered", () => {
		expect(
			logEntryKeys([
				{ nodeId: "n1", event: "Started" },
				{ nodeId: "n1", event: "OK" },
				{ nodeId: null, event: "Run" },
				{ nodeId: "n1", event: "OK" },
				{ nodeId: "n1", event: "OK" }
			])
		).toEqual(["n1:Started", "n1:OK", "run:Run", "n1:OK:2", "n1:OK:3"])
	})

	it("an entry keeps its key when an earlier one is added", () => {
		const before = logEntryKeys([{ nodeId: "a", event: "OK" }, { nodeId: "c", event: "OK" }])
		const after = logEntryKeys([{ nodeId: "a", event: "Started" }, { nodeId: "a", event: "OK" }, { nodeId: "c", event: "OK" }])
		expect(after).toContain(before[1])
		expect(after[2]).toBe(before[1])
	})
})
