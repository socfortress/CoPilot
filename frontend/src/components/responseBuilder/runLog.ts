// The Response Builder's run log (D17), as pure functions (no Vue, no I/O): a run's per-block transitions
// as timestamped, levelled log entries, derived from two run snapshots. diffRun(prev, next) emits only the
// transitions in `next` not already in `prev`, so a live poll appends the delta — and diffRun(null, next)
// reconstructs the WHOLE log from a single final snapshot, which is exactly what a reopened run needs. Every
// summary and error text appears IN FULL: nothing here cuts, clamps or ellipsises (the no-truncation guard
// scans this file). Pure: imports only the engine-port and the shared formatters, never Vue or the DOM.
import type { PlaybookBinding, PlaybookNodeRun } from "@/types/playbooks.d"
import { untrustedSourceRows } from "./blockNames"
import { clockText, dryRunExtras, dryRunHasRefusals, dryRunTally, durationText, isDryRunOk, isoMs, nodeDurationPrecision, onlyWaitsForAnswer, statusView } from "./blockView"
import { decisionReasonOf, REASON_LABEL } from "./decisionReason"
import { inputRowsOf, resolvedInputsOf } from "./nodeIo"
import { asText, scalarStr } from "./resolvePath"
import { isShuffleStoppedAtInput, isShuffleWaiting, onlyWaitsForShuffleInput, WAITING_FINAL_WORD } from "./shuffleWaiting"

/** One snapshot of a run, the shape diffRun reads (the builder maps its live state onto it). */
export interface RunSnapshot {
	run_id: string
	/** running | completed | failed | awaiting_approval | cancelled | interrupted */
	status: string
	dry_run: boolean
	created_at: string | null
	completed_at: string | null
	node_count: number
	ok_count: number
	/** The per-block run records (status + timing), in whatever order the run reports them. */
	nodes: PlaybookNodeRun[]
	/** The entity values the run resolved from, for resolving a node-bound input's value. */
	entities: Record<string, string>
	/** The time the snapshot was read, used for any entry whose own timing is absent. */
	pollTime: number
}

/** The level colours an entry's dot; every entry carries the backlog-mandated {ts, level, nodeId, event, text}. */
export type LogLevel = "info" | "ok" | "warn" | "error" | "muted"

export interface LogEntry {
	/** Epoch milliseconds; from started_at/finished_at, falling back to the snapshot's poll time. */
	ts: number
	level: LogLevel
	/** The block this entry is about, or null for a run-level line (run started / the final line). */
	nodeId: string | null
	/** A short event name (block started, OK, error, awaiting approval, …). */
	event: string
	/** The full detail (duration + summary, the whole error, the question, the counts); never cut. */
	text: string
}

/** One resolved input row under an expanded entry: what value the node's input actually received. */
export interface ResolvedInput {
	name: string
	value: string
	kind: "literal" | "entity" | "node" | "item" | "pending" | "recorded"
}

function isObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

// A block never started: it was pending, skipped (an unreached branch kept out of the wave) or not taken. A cancelled or
// dismissed block (R17, R18) started only if its row says so (a start time, or it waited on a person: see nodeEvents).
const NOT_STARTED = new Set(["pending", "skipped", "blocked", "cancelled", "dismissed"])
// A block's terminal outcome line (denied is covered by its "decided" entry, so it is left out here).
const SETTLED = new Set(["ok", "empty", "error", "blocked", "skipped", "expired", "cancelled", "dismissed"])
// The statuses a person decided (approve, deny, withdraw, answer). A cancel stamps the canceller as `decided_by` on the
// awaiting rows it moves to `cancelled` (R17): that is no decision, so a cancelled row never gets a "decided" line.
const NOT_DECIDED = new Set(["cancelled", "awaiting_approval", "awaiting_prompt"])
// The order events are emitted within one block: it started, then waited, then was decided, then it was interrupted
// (R18; its own key, so a block re-run after an interruption still gets its outcome line), then it settled.
const EVENT_ORDER = ["started", "awaiting", "decided", "interrupted", "settled"] as const

/**
 * The event keys a block's durable fields imply — a monotonic set (never shrinks as the run advances), so
 * diffRun emits a key once (its first appearance) whether it reconstructs from one snapshot or appends a
 * delta. Read from started_at/status/decided_by only; nothing here is time-dependent.
 */
export function nodeEvents(n: PlaybookNodeRun): Set<string> {
	const ev = new Set<string>()
	// A cancelled row that waited on a person (the cancel stamped its decided_by) had started like any awaiting row.
	const waited = n.status === "cancelled" && !!n.decided_by
	if (Number.isFinite(isoMs(n.started_at)) || !NOT_STARTED.has(n.status) || waited) ev.add("started")
	if (n.status === "awaiting_approval" || n.status === "awaiting_prompt" || n.decided_by) ev.add("awaiting")
	if (n.decided_by && !NOT_DECIDED.has(n.status)) ev.add("decided")
	if (n.status === "interrupted") ev.add("interrupted")
	if (SETTLED.has(n.status)) ev.add("settled")
	return ev
}

/** The run-level status words that end a run (the final line is emitted on the transition into one). */
const FINAL_STATUS = new Set(["completed", "failed", "awaiting_approval", "cancelled", "interrupted"])

/** A block's ISO start time as ms, else its finish time, else the snapshot's poll time (keeps diffRun pure). */
function tsOf(n: PlaybookNodeRun, pollTime: number): number {
	const s = isoMs(n.started_at)
	if (Number.isFinite(s)) return s
	const f = isoMs(n.finished_at)
	if (Number.isFinite(f)) return f
	return pollTime
}

/** A block's ISO finish time as ms, else its start time, else the snapshot's poll time. */
function endTsOf(n: PlaybookNodeRun, pollTime: number): number {
	const f = isoMs(n.finished_at)
	if (Number.isFinite(f)) return f
	const s = isoMs(n.started_at)
	if (Number.isFinite(s)) return s
	return pollTime
}

/** The run timeline's own ordering: by start, else finish, else the record's position; stable. */
function orderedNodes(nodes: readonly PlaybookNodeRun[]): PlaybookNodeRun[] {
	return nodes
		.map((n, i) => ({ n, i, key: sortKey(n) }))
		.sort((a, b) => a.key - b.key || a.i - b.i)
		.map(x => x.n)
}
function sortKey(n: PlaybookNodeRun): number {
	const s = isoMs(n.started_at)
	if (Number.isFinite(s)) return s
	const f = isoMs(n.finished_at)
	if (Number.isFinite(f)) return f
	return Number.POSITIVE_INFINITY
}

/** The "OK" / "No data" entry text: its duration (when both ends are known) then its full summary. */
function settledText(n: PlaybookNodeRun): string {
	const s = isoMs(n.started_at)
	const f = isoMs(n.finished_at)
	const dur = Number.isFinite(s) && Number.isFinite(f) ? durationText(f - s, nodeDurationPrecision(n)) : ""
	const summary = n.summary || ""
	return [dur, summary].filter(Boolean).join(" · ")
}

/** The approver roles that may decide a block, from the node type's required scopes (when the builder has them). */
function approverRoles(n: PlaybookNodeRun, scopes?: Record<string, string[]>): string[] {
	const list = scopes?.[n.node_type]
	return Array.isArray(list) ? list.filter(r => typeof r === "string" && r) : []
}

/** The "awaiting approval" text: the roles that may approve and the untrusted inputs by name. */
function awaitingApprovalText(n: PlaybookNodeRun, opts: DiffOpts): string {
	const roles = approverRoles(n, opts.scopes)
	const sources = untrustedSourceRows(isObject(n.data) ? n.data : null, opts.labels ?? {})
	const parts: string[] = []
	if (roles.length) parts.push(`may be approved by: ${roles.join(", ")}`)
	if (sources.length) parts.push(`untrusted inputs: ${sources.map(s => `${s.input} ← ${s.source}`).join(", ")}`)
	return parts.join(" · ")
}

/** The question an awaiting-prompt block is asking (the engine stores it on the node's data). */
function promptQuestion(n: PlaybookNodeRun): string {
	const q = isObject(n.data) ? n.data.question : null
	return typeof q === "string" ? q : ""
}

/** Whether a block is a Prompt, whatever its status now (a cancelled or answered prompt still asked a question). */
function isPromptBlock(n: PlaybookNodeRun): boolean {
	return n.status === "awaiting_prompt" || n.node_type === "prompt" || (isObject(n.data) && typeof n.data.question === "string")
}

/** The entry for one event key of one block, its level, timestamp, event name and full text all decided here. */
function nodeEntry(key: string, n: PlaybookNodeRun, opts: DiffOpts): LogEntry {
	const pollTime = opts.pollTime
	if (key === "started") {
		return { ts: tsOf(n, pollTime), level: "info", nodeId: n.node_id, event: "block started", text: "" }
	}
	if (key === "awaiting") {
		if (isPromptBlock(n)) {
			return { ts: tsOf(n, pollTime), level: "warn", nodeId: n.node_id, event: "waiting for answer", text: promptQuestion(n) }
		}
		return { ts: tsOf(n, pollTime), level: "warn", nodeId: n.node_id, event: "awaiting approval", text: awaitingApprovalText(n, opts) }
	}
	if (key === "decided") {
		const word = n.status === "denied" ? "denied" : n.status === "withdrawn" ? "withdrawn" : isPromptBlock(n) ? "answered" : "approved"
		const muted = n.status === "denied" || n.status === "withdrawn"
		// RB-10D: a denied or withdrawn block's reason, the decider's own words (shown as text by the panel)
		const reason = decisionReasonOf(n)
		const text = `${word} by ${n.decided_by}${reason ? ` · ${REASON_LABEL}: ${reason}` : ""}`
		return { ts: endTsOf(n, pollTime), level: muted ? "muted" : "info", nodeId: n.node_id, event: "decided", text }
	}
	const ts = endTsOf(n, pollTime)
	if (key === "interrupted") {
		// SB-15: parked at a User Input step in Shuffle: it waits for a person there (never "may have run" or a timeout)
		if (isShuffleWaiting(n.status, n.data)) {
			return { ts, level: "warn", nodeId: n.node_id, event: "waiting for User Input in Shuffle", text: n.error || n.summary || "" }
		}
		const mayHaveRun = isObject(n.data) && n.data.may_have_run === true
		return { ts, level: "warn", nodeId: n.node_id, event: mayHaveRun ? "interrupted — may have run" : "interrupted", text: n.error || n.summary || "" }
	}
	// settled
	if (isShuffleStoppedAtInput(n.status, n.data)) {
		// SB-15: a read stopped at a User Input step (CoPilot asked Shuffle to stop it): said as such, in the warn hue
		return { ts, level: "warn", nodeId: n.node_id, event: "stopped at User Input", text: n.error || n.summary || "" }
	}
	if (n.status === "error") {
		// CF-7: an error after which the block may have run: its outcome is unknown, so neither of its paths ran
		const mayHaveRun = isObject(n.data) && n.data.may_have_run === true
		return { ts, level: "error", nodeId: n.node_id, event: mayHaveRun ? "error — may have run" : "error", text: n.error || n.summary || "" }
	}
	if (isDryRunOk(n.status, n.data)) {
		// DE-3: a dry run executed nothing: the block "would run" (or "would be refused"), logged in the info/warn hue
		const view = statusView(n.status, n.data)
		const level: LogLevel = view.tone === "warning" ? "warn" : "info"
		return { ts, level, nodeId: n.node_id, event: view.word.toLowerCase(), text: settledText(n) }
	}
	if (n.status === "ok") return { ts, level: "ok", nodeId: n.node_id, event: "OK", text: settledText(n) }
	if (n.status === "empty") return { ts, level: "muted", nodeId: n.node_id, event: "no data", text: settledText(n) }
	if (n.status === "blocked") return { ts, level: "muted", nodeId: n.node_id, event: "not taken", text: n.summary || "" }
	if (n.status === "skipped") return { ts, level: "muted", nodeId: n.node_id, event: "skipped", text: n.summary || "" }
	if (n.status === "expired") {
		// PB-5: a prompt nobody answered in time expires too; its summary says within how long
		return { ts, level: "muted", nodeId: n.node_id, event: isPromptBlock(n) ? "prompt expired" : "approval expired", text: n.summary || "" }
	}
	if (n.status === "cancelled") {
		// R17: a cancel stamps the canceller on the awaiting rows it moved; a pending block carries no name.
		const text = [n.decided_by ? `by ${n.decided_by}` : "", n.summary || ""].filter(Boolean).join(" · ")
		return { ts, level: "muted", nodeId: n.node_id, event: "cancelled", text }
	}
	if (n.status === "dismissed") return { ts, level: "muted", nodeId: n.node_id, event: "dismissed (not re-run)", text: n.summary || "" }
	return { ts, level: "muted", nodeId: n.node_id, event: n.status, text: n.summary || "" }
}

const FINAL_WORD: Record<string, string> = {
	completed: "SUCCESS",
	failed: "FAILED",
	awaiting_approval: "WAITING FOR APPROVAL",
	cancelled: "CANCELLED",
	interrupted: "INTERRUPTED"
}

/** The run waits for a person, and only for answers to prompts (never an approval beside them). */
function waitsForAnswer(run: RunSnapshot): boolean {
	return run.status === "awaiting_approval" && onlyWaitsForAnswer(run.nodes)
}

function runStartedText(next: RunSnapshot): string {
	const count = next.node_count || next.nodes.length
	return `${next.dry_run ? "Dry run" : "Run"} ${next.run_id} started · ${count} ${count === 1 ? "block" : "blocks"}`
}

function finalEntry(next: RunSnapshot): LogEntry {
	// SB-15: an interrupted run whose interrupted blocks all wait for a User Input answer in Shuffle says so
	const waiting = next.status === "interrupted" && !next.dry_run && onlyWaitsForShuffleInput(next.nodes)
	const word = waiting ? WAITING_FINAL_WORD : waitsForAnswer(next) ? "WAITING FOR ANSWER" : (FINAL_WORD[next.status] ?? next.status.toUpperCase())
	const ts = Number.isFinite(isoMs(next.completed_at)) ? isoMs(next.completed_at) : next.pollTime
	if (next.dry_run && next.status === "completed") {
		// DE-3: a finished dry run executed nothing: never "SUCCESS", never the green level (warn when it found a refusal)
		const t = dryRunTally(next.nodes, next.ok_count)
		const text = ["DRY RUN FINISHED", `${t.wouldRun} would run`, ...dryRunExtras(t), `${next.node_count} nodes`].join(" · ")
		return { ts, level: dryRunHasRefusals(t) ? "warn" : "info", nodeId: null, event: "run", text }
	}
	const level: LogLevel = next.status === "failed" ? "error" : next.status === "completed" ? "ok" : next.status === "cancelled" ? "muted" : "warn"
	if (next.dry_run) {
		// DE-3: any other dry run (failed, cancelled, interrupted…) keeps its word and level, but its blocks would run: never "ok"
		const t = dryRunTally(next.nodes, next.ok_count)
		return { ts, level, nodeId: null, event: "run", text: `${word} · ${t.wouldRun} would run · ${next.node_count} nodes` }
	}
	return { ts, level, nodeId: null, event: "run", text: `${word} · ${next.ok_count} ok · ${next.node_count} nodes` }
}

export interface DiffOpts {
	/** The time to stamp an entry whose own timing is unknown (never read from a clock inside diffRun). */
	pollTime: number
	/** Block names by id, for the untrusted-input source names on an approval entry. */
	labels?: Record<string, string>
	/** Approver roles by node type (the node type's required scopes), for the approval entry. */
	scopes?: Record<string, string[]>
}

/**
 * The log entries `next` has that `prev` did not: run_started when prev is null, each block's new event keys
 * in run-timeline order, and a final SUCCESS/FAILED/WAITING FOR APPROVAL/WAITING FOR ANSWER/CANCELLED/INTERRUPTED
 * line on each transition into such a status, or from waiting for an approval to waiting only for an answer (or back). prev === null reconstructs the whole log from one snapshot; an identical prev emits [].
 */
export function diffRun(prev: RunSnapshot | null, next: RunSnapshot, opts: DiffOpts): LogEntry[] {
	const entries: LogEntry[] = []
	if (prev === null) {
		const ts = Number.isFinite(isoMs(next.created_at)) ? isoMs(next.created_at) : next.pollTime
		entries.push({ ts, level: "info", nodeId: null, event: "run started", text: runStartedText(next) })
	}
	const before = new Map<string, Set<string>>()
	if (prev) {
		for (const n of prev.nodes) before.set(n.node_id, nodeEvents(n))
	}
	for (const n of orderedNodes(next.nodes)) {
		const had = before.get(n.node_id) ?? new Set<string>()
		const now = nodeEvents(n)
		for (const key of EVENT_ORDER) {
			if (now.has(key) && !had.has(key)) entries.push(nodeEntry(key, n, opts))
		}
	}
	// A final line on every move into a status that ends the run (or holds it on a person), including from one such
	// status to another: a run waiting for approval that is then cancelled, an interrupted run resumed to completion.
	// The server has one status for both waits, so a run that went from one to the other between two polls says so too.
	if (FINAL_STATUS.has(next.status) && (prev === null || prev.status !== next.status || waitsForAnswer(prev) !== waitsForAnswer(next))) entries.push(finalEntry(next))
	return entries
}

/** The run shape resolvedInputs reads: the entity values and each block's result data by id. */
export interface ResolveRun {
	entities: Record<string, string>
	resultsById: Record<string, { data?: unknown } | null | undefined>
}

/**
 * The values a block's inputs actually received, mirroring the executor: a literal is itself, an entity ref
 * reads the run's entities, a node ref resolves a datapath into the source block's output (resolvePath, D16),
 * a for-each item is a per-item marker. A block awaiting approval returns its recorded `pending_inputs`
 * verbatim — the exact values "Approve & run" would run.
 */
export function resolvedInputs(node: { bindings?: Record<string, PlaybookBinding | unknown> | null; result?: { data?: unknown } | null }, run: ResolveRun): ResolvedInput[] {
	const d = node.result?.data
	if (isObject(d) && isObject(d.pending_inputs)) {
		return Object.entries(d.pending_inputs).map(([name, v]) => ({ name, value: scalarStr(v), kind: "pending" as const }))
	}
	const out: ResolvedInput[] = []
	for (const [name, b] of Object.entries(node.bindings || {})) {
		if (typeof b === "string") {
			out.push({ name, value: b, kind: "literal" })
		} else if (isObject(b) && "entity" in b) {
			const e = String((b as { entity: unknown }).entity)
			out.push({ name, value: run.entities?.[e] ?? "", kind: "entity" })
		} else if (isObject(b) && "node" in b) {
			const ref = b as { node: unknown; path?: unknown }
			const data = run.resultsById?.[String(ref.node)]?.data
			out.push({ name, value: asText(data, String(ref.path ?? "")), kind: "node" })
		} else if (isObject(b) && "item" in b) {
			out.push({ name, value: "(per for-each item)", kind: "item" })
		} else {
			out.push({ name, value: scalarStr(b), kind: "literal" })
		}
	}
	return out
}

function pendingInputsOf(result: unknown): ResolvedInput[] | null {
	const d = isObject(result) ? result.data : undefined
	if (isObject(d) && isObject(d.pending_inputs)) {
		return Object.entries(d.pending_inputs).map(([name, v]) => ({ name, value: scalarStr(v), kind: "pending" as const }))
	}
	return null
}

/**
 * PB-12: the "Inputs received" of one log entry. `row` is the run's own row for the block (the server's, with its
 * recorded `resolved_inputs` and `input_sources`), else the block's result; `node` the canvas block, or null for a
 * block with none (an inner sub-playbook block). In order: a change's recorded `pending_inputs` (what "Approve & run"
 * would run); the values the run recorded (each with its source's kind, "recorded" when unrecorded; a capped value
 * with its cut note); and only for a row without them (an older run), the canvas bindings resolved as the engine would
 * (resolvedInputs), which an edit after the run would change.
 */
export function entryInputs(
	row: unknown,
	node: { bindings?: Record<string, PlaybookBinding | unknown> | null; result?: { data?: unknown } | null } | null,
	run: ResolveRun
): ResolvedInput[] {
	const pending = pendingInputsOf(row) ?? pendingInputsOf(node?.result)
	if (pending) return pending
	if (resolvedInputsOf(row) !== null) {
		return inputRowsOf(row).map(r => ({ name: r.name, value: r.cut ? `${r.value} ${r.cut}` : r.value, kind: r.kind ?? "recorded" }))
	}
	return node ? resolvedInputs(node, run) : []
}

/** One entry's local time as "YYYY-MM-DD HH:MM:SS.mmm", or "" when its timestamp is not finite. */
export function entryTime(ts: number): string {
	if (!Number.isFinite(ts)) return ""
	return clockText(new Date(ts).toISOString(), { ms: true })?.local ?? ""
}

/**
 * The whole log as plain text, one line per entry, nothing cut: the local time, the level, the block's
 * resolved name (via `resolveLabel`), the event and its full text. For "Copy log" and the .log download.
 */
export function formatLog(entries: readonly LogEntry[], resolveLabel: (nodeId: string | null) => string): string {
	return entries
		.map(e => {
			const time = entryTime(e.ts)
			const who = e.nodeId ? resolveLabel(e.nodeId) : "run"
			const detail = e.text ? ` ${e.text}` : ""
			return `${time} [${e.level}] ${who} — ${e.event}${detail}`
		})
		.join("\n")
}

/**
 * PB-10: the entity values of the run on screen: the server's record of the run (`entities` of its status) once a
 * status has answered, so an expanded entry or a run download never shows a Run input edited since (or another
 * alert's); the builder's own values only before the first status. Always a copy.
 */
export function viewedRunEntities(
	status: { entities?: Record<string, string> | null } | null | undefined,
	builder: Record<string, string> | null | undefined
): Record<string, string> {
	return status ? { ...(status.entities ?? {}) } : { ...(builder ?? {}) }
}

/**
 * PB-10: a stable key per log entry, `${nodeId ?? "run"}:${event}`, so an expanded entry stays the same entry when an
 * earlier one is added (an index shifts). A repeat of the same key gets `:2`, `:3`… in order.
 */
export function logEntryKeys(entries: readonly Pick<LogEntry, "nodeId" | "event">[]): string[] {
	const counts = new Map<string, number>()
	return entries.map(e => {
		const base = `${e.nodeId ?? "run"}:${e.event}`
		const n = (counts.get(base) ?? 0) + 1
		counts.set(base, n)
		return n === 1 ? base : `${base}:${n}`
	})
}
