// D24: a sub-playbook's inner run state, gathered onto its block. Pure (no Vue, no I/O, no clock): useBuilder.ts
// wires it, RunTimeline and SubplaybookInner read it, and the specs pin it without mounting anything.
//
// The backend inlines a sub-playbook at launch (expand.py): every inner block runs as `<block>/<inner id>`
// (nested ones as `a/b/c`), and a sub-graph that branches into a downstream gains one synthetic, unnamed `join`
// `<block>/__exit` (`__exit2`… when that id is taken). The server never sends a row for the sub-playbook block
// itself, so its card is a rollup of its inner rows: the most urgent status, and `k/n inner` settled.
import type { UntrustedSourceRow } from "./blockNames"
import type { PlaybookGraph, PlaybookNodeRun } from "@/types/playbooks.d"
import { untrustedSourceRows } from "./blockNames"
import { compactValue, EXECUTED_IDENTIFIER, IDENTIFIER_INPUT, isShuffleUnchecked, own, wouldRefuse } from "./blockView"
import { FAILURE_BRANCH } from "./edgeRouting"
import { DEFER_STATUSES, edgeTakenBy, isMetaPath, mayHaveRun as mayHaveRunOf } from "./failurePaths"
import { dependencyIds } from "./graphView"
import { isRecord } from "./resultShape"
import { isLoopedLogic } from "./shuffleForeach"

type Status = PlaybookNodeRun["status"]

/** The separator between a sub-playbook block's id and its inner ids (the backend's namespace prefix). */
export const NS_SEP = "/"
/** The last segment of a synthetic exit join: `__exit`, `__exit2`, … */
export const EXIT_SEGMENT_RE = /^__exit\d*$/

/** The node states that are not settled yet (mirrors the backend's runs._OPEN_NODE_STATUSES). */
export const OPEN_STATUSES: ReadonlySet<string> = new Set(["pending", "running", "awaiting_approval", "awaiting_prompt", "interrupted"])

/**
 * The rollup's precedence, most urgent first: a decision a person must take, then work in flight, then a failure,
 * then what is still to come, then the outcomes. An unknown status ranks right after `error` (it fails visible);
 * `pending` (a deferred skip included) ranks above `ok`, so a block never reads OK before it is done. A change that
 * did not run because of a decision or a timeout (`denied`, `expired`, which the spec does not order) ranks just
 * above `ok`, so a containment whose quarantine was denied never reads OK; `withdrawn` (the launcher's own choice)
 * stays in the last tier. The rollup's summary counts all three as "not run" (rollupResult).
 */
export const ROLLUP_ORDER: readonly Status[] = [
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
]
const ERROR_RANK = ROLLUP_ORDER.indexOf("error")

/** A status's place in ROLLUP_ORDER (lower is more urgent); an unknown status ranks right after `error`. */
export function rollupRank(status: string): number {
	const i = ROLLUP_ORDER.indexOf(status as Status)
	return i >= 0 ? i : ERROR_RANK + 0.5
}

/** The sub-playbook block an inner id belongs to (its first segment), or null for a top-level id. */
export function outerBlockId(id: string): string | null {
	if (typeof id !== "string" || !id.includes(NS_SEP)) return null
	const first = id.split(NS_SEP)[0]
	return first || null
}

/** The segments between the outer block and the leaf: `a/b/c` → ['b'], `sp/x` → []. */
export function innerPath(id: string): string[] {
	if (!outerBlockId(id)) return []
	const parts = id.split(NS_SEP)
	return parts.filter((_, i) => i > 0 && i < parts.length - 1)
}

/** The leaf segment of an id (the id itself when it is top-level). */
function leafOf(id: string): string {
	const parts = id.split(NS_SEP)
	return parts[parts.length - 1] ?? id
}

/** The synthetic exit join the backend adds (unnamed `join` at `<block>/__exit[N]`); a named join is never hidden. */
export function isExitJoin(run: Pick<PlaybookNodeRun, "node_id" | "node_type" | "name">): boolean {
	if (run.node_type !== "join" || !outerBlockId(run.node_id)) return false
	if (!EXIT_SEGMENT_RE.test(leafOf(run.node_id))) return false
	return !(typeof run.name === "string" && run.name.trim())
}

/** Each node's dependencies in the run's expanded graph: its node bindings, its for-each source and its edges. */
export function runDependencies(graph: PlaybookGraph): Map<string, Set<string>> {
	const deps = new Map<string, Set<string>>()
	for (const n of graph.nodes || []) {
		const ups = new Set(dependencyIds({ id: n.id, data: { bindings: n.inputs ?? null, foreach: n.foreach ?? null } }))
		ups.delete(n.id)
		deps.set(n.id, ups)
	}
	for (const e of graph.edges || []) {
		if (e.source === e.target) continue
		const set = deps.get(e.target) ?? new Set<string>()
		set.add(e.source)
		deps.set(e.target, set)
	}
	return deps
}

// The executor's NodeRef rules (executor.py `_branch_skipped`), for the deferred-skip port; its edge rule is
// failurePaths.edgeTakenBy.
const NODEREF_DEFER: ReadonlySet<string> = new Set(["skipped", "awaiting_prompt", "awaiting_approval", "running"])
const CHANGE_DECIDED: ReadonlySet<string> = new Set(["denied", "expired", "withdrawn"])

/** executor.py `_change_block_reason(...) is not None`: an upstream outcome that closes its reader for good. */
function closesReader(status: string, isChange: boolean): boolean {
	if (status === "cancelled" || status === "interrupted" || status === "dismissed") return true
	if (CHANGE_DECIDED.has(status)) return true
	return isChange && status === "error"
}

function nodeRefPath(binding: unknown): string | null {
	if (!binding || typeof binding !== "object" || !("path" in binding)) return null
	const path = (binding as { path?: unknown }).path
	return typeof path === "string" ? path : null
}

function nodeRefSource(binding: unknown): string | null {
	if (!binding || typeof binding !== "object" || !("node" in binding)) return null
	const id = (binding as { node?: unknown }).node
	return typeof id === "string" && id ? id : null
}

/**
 * The `skipped` ids only deferred behind an open node, directly or through other such skips, over `statuses` (a port
 * of the backend's runs.deferred_skipped_ids, which the executor's `_branch_skipped` reads as `memo.deferred`). Pure.
 */
export function skipsBehindOpen(graph: PlaybookGraph, statuses: ReadonlyMap<string, string>): Set<string> {
	const deps = runDependencies(graph)
	const open = new Set([...statuses].filter(([, st]) => OPEN_STATUSES.has(st)).map(([id]) => id))
	const behind = new Set<string>()
	let changed = true
	while (changed) {
		changed = false
		for (const [id, st] of statuses) {
			if (st !== "skipped" || behind.has(id)) continue
			const up = deps.get(id)
			if (up && [...up].some(u => open.has(u) || behind.has(u))) {
				behind.add(id)
				changed = true
			}
		}
	}
	return behind
}

/**
 * executor.py `_branch_skipped(...) is None`: would this node run over the statuses as they are now? A NodeRef or
 * for-each source that closed it or has no usable data yet, or an incoming edge not taken (every edge for a normal
 * node, at least one for a `join`), says no. A source with no status is ignored, as the executor does.
 *
 * RB-2: a source that is a logic block given a for-each (`isLoopedLogic`: refused at run time) closes every reader
 * (a NodeRef or its for-each list) and every plain edge target for good, and a Join never counts it as a branch taken.
 * RB-1: a Join waits (says no) while any incoming source is open (OPEN_STATUSES) or is a skip only deferred behind one
 * (`skipsBehindOpen`), then OR-merges. A graph with neither is judged exactly as before.
 */
export function wouldRun(
	node: PlaybookGraph["nodes"][number],
	graph: PlaybookGraph,
	statuses: ReadonlyMap<string, string>,
	isChange: (id: string) => boolean,
	mayHaveRun: ReadonlySet<string> = new Set()
): boolean {
	// CF-7 (executor.py `_branch_skipped`): only a source with a failure edge changes anything below.
	const edges = graph.edges || []
	const failureSources = new Set(edges.filter(e => e.branch === FAILURE_BRANCH).map(e => e.source))
	const onFailureEdge = (src: string) => edges.some(e => e.branch === FAILURE_BRANCH && e.source === src && e.target === node.id)
	const unknownOutcome = (src: string, st: string) => st === "error" && failureSources.has(src) && mayHaveRun.has(src)
	const failureRead = (src: string, st: string, path: string | null) => st === "error" && (isMetaPath(path) || onFailureEdge(src))
	const routedAway = (src: string, st: string) => st === "error" && failureSources.has(src)
	// RB-2 (executor.py `_looped_logic`): a logic block given a for-each
	const byId = new Map((graph.nodes || []).map(n => [n.id, n]))
	const looped = (id: string) => isLoopedLogic(byId.get(id))
	for (const binding of Object.values(node.inputs || {})) {
		const src = nodeRefSource(binding)
		if (!src || src === node.id) continue
		const st = statuses.get(src)
		if (st === undefined) continue
		if (looped(src)) return false
		const path = nodeRefPath(binding)
		if (isMetaPath(path) && failureRead(src, st, path)) continue
		if (unknownOutcome(src, st)) return false
		if (failureRead(src, st, path)) continue
		if (closesReader(st, isChange(src)) || NODEREF_DEFER.has(st)) return false
		if (routedAway(src, st)) return false
	}
	const fe = node.foreach
	if (fe && typeof fe.node === "string" && fe.node !== node.id) {
		const st = statuses.get(fe.node)
		if (st !== undefined && looped(fe.node)) return false
		if (st !== undefined && unknownOutcome(fe.node, st)) return false
		if (st !== undefined && !failureRead(fe.node, st, fe.path ?? null)) {
			if (closesReader(st, isChange(fe.node)) || DEFER_STATUSES.has(st)) return false
			if (routedAway(fe.node, st)) return false
		}
	}
	const taken = (e: { source: string; branch?: string | null }, st: string) =>
		edgeTakenBy(e.branch, st, { change: isChange(e.source), failureRouted: failureSources.has(e.source), unknown: unknownOutcome(e.source, st) })
	const incoming = edges.filter(e => e.target === node.id && e.source !== node.id)
	if (node.type === "join") {
		// RB-1: wait while any incoming branch is open, or a skip only deferred behind one
		let behind: Set<string> | null = null
		for (const e of incoming) {
			const st = statuses.get(e.source)
			if (st === undefined) continue
			if (OPEN_STATUSES.has(st)) return false
			if (st === "skipped") {
				behind ??= skipsBehindOpen(graph, statuses)
				if (behind.has(e.source)) return false
			}
		}
		if (!incoming.length) return true
		return incoming.some(e => {
			const st = statuses.get(e.source)
			return st !== undefined && !looped(e.source) && taken(e, st)
		})
	}
	for (const e of incoming) {
		const st = statuses.get(e.source)
		if (st === undefined) continue
		if (looped(e.source)) return false
		if (!taken(e, st)) return false
	}
	return true
}

/**
 * A run's rows as the page shows them: while the run is open, a block the engine passed over because what it waits for
 * is still open (`deferredSkipIds`) has not started. The server records it `skipped` until the run gets there, which
 * would read as decided and count as done. Rows of a run that is over are returned as they are.
 */
export function rowsAsShown<T extends PlaybookNodeRun>(
	rows: readonly T[],
	graph: PlaybookGraph | null | undefined,
	opts: { runOpen: boolean; isChange?: (id: string) => boolean }
): T[] {
	const deferred = opts.runOpen ? deferredSkipIds(graph, rows, opts) : null
	if (!deferred?.size) return [...rows]
	return rows.map(r => (deferred.has(r.node_id) ? { ...r, status: "pending", summary: "", started_at: null, finished_at: null } : r))
}

/**
 * The `skipped` rows that are only deferred: behind a node still open (pending, running, awaiting a human or
 * interrupted), directly or through other deferred skips (a port of the backend's runs.deferred_skipped_ids). While
 * the run is not over (`runOpen`: running or awaiting approval), also a skip whose upstream has settled since in its
 * favour, so the resume is about to run it: a prompt just answered, or an approved change saved 'ok', before the
 * resume claims its downstream (the second rule of the executor's `deferred_skips`; `isChange` tells a change block
 * by its id). A skip behind a settled upstream (a false Decision, a denied change) is final. Without a graph, every
 * skip is deferred while any node is open.
 */
export function deferredSkipIds(
	graph: PlaybookGraph | null | undefined,
	runs: readonly (Pick<PlaybookNodeRun, "node_id" | "status"> & { data?: unknown })[],
	opts: { runOpen?: boolean; isChange?: (id: string) => boolean } = {}
): Set<string> {
	const anyOpen = runs.some(r => OPEN_STATUSES.has(r.status))
	if (!graph || !Array.isArray(graph.nodes)) {
		return anyOpen ? new Set(runs.filter(r => r.status === "skipped").map(r => r.node_id)) : new Set()
	}
	const deps = runDependencies(graph)
	const byId = new Map(graph.nodes.map(n => [n.id, n]))
	const isChange = opts.isChange ?? (() => false)
	const open = new Set(runs.filter(r => OPEN_STATUSES.has(r.status)).map(r => r.node_id))
	// CF-7: the blocks that errored after they may have run (neither of their paths runs). A deliberate difference
	// from the backend: executor.py `deferred_skips` builds its view from statuses alone, so it never sees
	// `may_have_run`, reads such a block's failure edge as taken and counts the skip behind it (OUTCOME_UNKNOWN_SKIP)
	// as deferred (a cancel then settles it `cancelled`). Here the rows' data says the outcome is unknown, so that
	// skip is final while the run is open, as a resume would keep it (pinned by subplaybookRuns.spec.ts).
	const mayHaveRunIds = new Set(runs.filter(r => mayHaveRunOf(r.status, r.data)).map(r => r.node_id))
	const deferred = new Set<string>()
	let changed = true
	while (changed) {
		changed = false
		for (const r of runs) {
			if (r.status !== "skipped" || deferred.has(r.node_id)) continue
			const up = deps.get(r.node_id)
			if (up && [...up].some(id => open.has(id) || deferred.has(id))) {
				deferred.add(r.node_id)
				changed = true
			}
		}
		if (changed || !opts.runOpen) continue
		// The second rule, over a view where every open or deferred node reads 'pending' (the executor's `view`).
		const view = new Map(runs.map(r => [r.node_id, deferred.has(r.node_id) || OPEN_STATUSES.has(r.status) ? "pending" : r.status]))
		for (const r of runs) {
			if (r.status !== "skipped" || deferred.has(r.node_id)) continue
			const node = byId.get(r.node_id)
			if (node && wouldRun(node, graph, view, isChange, mayHaveRunIds)) {
				deferred.add(r.node_id)
				changed = true
			}
		}
	}
	return deferred
}

/** One inner run, gathered onto its sub-playbook block. */
export interface InnerRun {
	run: PlaybookNodeRun
	/** The outermost sub-playbook block on the canvas. */
	blockId: string
	/** The ids between that block and the leaf (a nested sub-playbook's own ids). */
	path: string[]
	/** The synthetic exit join: counted toward settled, never shown as a block. */
	synthetic: boolean
	/** A skip only deferred behind an open gate: not settled yet. */
	deferred: boolean
}

/**
 * Every run row gathered under its sub-playbook block, in the server's order. A row whose id is a block on the
 * canvas is that block's own (never gathered); only `subplaybook` blocks gather, by their first id segment, so a
 * nested `a/b/c` rolls up to `a`. `runOpen` (the run is running or awaiting approval) and `riskOf` (a node type's
 * risk) feed the deferred-skip rule, so a skip the resume is about to run never counts as settled.
 */
export function gatherInnerRuns(
	blocks: readonly { id: string; type: string }[],
	runs: readonly PlaybookNodeRun[],
	opts: { graph?: PlaybookGraph | null; runOpen?: boolean; riskOf?: (type: string) => string | null } = {}
): Map<string, InnerRun[]> {
	const out = new Map<string, InnerRun[]>()
	const canvas = new Set(blocks.map(b => b.id))
	const subs = new Set(blocks.filter(b => b.type === "subplaybook").map(b => b.id))
	if (!subs.size) return out
	const graph = opts.graph ?? null
	const typeOf = new Map((graph?.nodes || []).map(n => [n.id, n.type]))
	const riskOf = opts.riskOf
	const isChange = (id: string): boolean => {
		const t = typeOf.get(id)
		return !!t && !!riskOf && riskOf(t) === "change"
	}
	const deferred = deferredSkipIds(graph, runs, { runOpen: opts.runOpen, isChange })
	for (const run of runs) {
		if (canvas.has(run.node_id)) continue
		const outer = outerBlockId(run.node_id)
		if (!outer || !subs.has(outer)) continue
		const list = out.get(outer) ?? []
		list.push({ run, blockId: outer, path: innerPath(run.node_id), synthetic: isExitJoin(run), deferred: deferred.has(run.node_id) })
		out.set(outer, list)
	}
	return out
}

/** Whether an inner run has settled (not open, and not a skip deferred behind an open gate). */
export function isSettled(ir: Pick<InnerRun, "run" | "deferred">): boolean {
	return !OPEN_STATUSES.has(ir.run.status) && !ir.deferred
}

/**
 * The block's rolled-up status: the most urgent inner status (a deferred skip counts as `pending`). A block that
 * would read `pending` reads `running` while the run is live and some inner block has already settled (the
 * sub-playbook is under way, though none of its blocks is running this instant). Null with no inner runs.
 */
export function rollupStatus(inner: readonly InnerRun[], opts: { live: boolean }): Status | null {
	if (!inner.length) return null
	let best: Status | null = null
	for (const ir of inner) {
		const s: Status = ir.deferred ? "pending" : ir.run.status
		if (best === null || rollupRank(s) < rollupRank(best)) best = s
	}
	if (best === "pending" && opts.live && inner.some(isSettled)) return "running"
	return best
}

/** How many inner runs have settled, of how many (the synthetic exit join included: it counts toward settled). */
export function innerProgress(inner: readonly InnerRun[]): { settled: number; total: number } {
	return { settled: inner.filter(isSettled).length, total: inner.length }
}

export function innerProgressText(p: { settled: number; total: number }): string {
	return `${p.settled}/${p.total} inner`
}

function isoMin(values: (string | null | undefined)[]): string | null {
	let best: string | null = null
	let bestMs = Number.POSITIVE_INFINITY
	for (const v of values) {
		const ms = v ? Date.parse(v) : Number.NaN
		if (Number.isFinite(ms) && ms < bestMs) {
			bestMs = ms
			best = v ?? null
		}
	}
	return best
}
function isoMax(values: (string | null | undefined)[]): string | null {
	let best: string | null = null
	let bestMs = Number.NEGATIVE_INFINITY
	for (const v of values) {
		const ms = v ? Date.parse(v) : Number.NaN
		if (Number.isFinite(ms) && ms > bestMs) {
			bestMs = ms
			best = v ?? null
		}
	}
	return best
}

/** The inner change outcomes the rollup's summary counts as "not run": a decision, a timeout or a withdrawal. */
export const NOT_RUN_STATUSES: ReadonlySet<string> = new Set(["denied", "expired", "withdrawn"])

/** What the rollup says beside `k/n inner`: how many inner changes did not run (`· 1 not run`), '' when none. */
export function notRunNote(inner: readonly InnerRun[]): string {
	const n = inner.filter(ir => !ir.deferred && NOT_RUN_STATUSES.has(ir.run.status)).length
	return n ? `${n} not run` : ""
}

/** Which inner blocks failed, by label (`1 inner block failed: Format`), or null when none did. Nothing cut. */
export function failedInnerText(inner: readonly InnerRun[], label: (ir: InnerRun) => string): string | null {
	const failed = inner.filter(ir => ir.run.status === "error")
	if (!failed.length) return null
	const names = failed.map(label).join(", ")
	return failed.length === 1 ? `1 inner block failed: ${names}` : `${failed.length} inner blocks failed: ${names}`
}

/**
 * The sub-playbook block's own result, made by the client from its inner runs: the rolled-up status, `k/n inner`
 * (plus how many inner changes did not run), the earliest inner start and (once every inner run is settled) the
 * latest inner finish, and an `error` naming the inner blocks that failed (`label` names one; its type by default).
 * It carries no data (a binding to the block reads the sub-graph's real output, never this) and no decision of its
 * own: the decisions are on its inner rows. `inner_rollup` marks it as made here, never sent by the server.
 * DE-3: in a dry run (`opts.dryRun`) it also carries `dry_run_rollup` (how many inner blocks the real run would refuse,
 * and SBD-11: how many inner Shuffle blocks the dry run didn't check against Shuffle),
 * so the block reads "Would run" like its inner rows, never a green "OK".
 */
export function rollupResult(
	blockId: string,
	inner: readonly InnerRun[],
	opts: { live: boolean; receivedAt?: number; label?: (ir: InnerRun) => string; dryRun?: boolean }
): PlaybookNodeRun {
	const progress = innerProgress(inner)
	const done = progress.settled === progress.total
	const label = opts.label ?? ((ir: InnerRun) => ir.run.node_type)
	const out: PlaybookNodeRun = {
		node_id: blockId,
		node_type: "subplaybook",
		status: rollupStatus(inner, { live: opts.live }) ?? "pending",
		summary: [innerProgressText(progress), notRunNote(inner)].filter(Boolean).join(" · "),
		data: null,
		error: failedInnerText(inner, label),
		can_decide: false,
		can_withdraw: false,
		started_at: isoMin(inner.map(ir => ir.run.started_at)),
		finished_at: done ? isoMax(inner.map(ir => ir.run.finished_at)) : null,
		inner_rollup: progress
	}
	if (opts.dryRun === true) {
		const ran = inner.filter(ir => !ir.deferred && ir.run.status === "ok")
		out.dry_run_rollup = {
			refused: ran.filter(ir => wouldRefuse(ir.run.data)).length,
			// SBD-11: inner Shuffle blocks the dry run didn't check against Shuffle (the rollup then never reads plain "Would run")
			unchecked: ran.filter(ir => isShuffleUnchecked(ir.run.data)).length
		}
	}
	if (typeof opts.receivedAt === "number") out.received_at = opts.receivedAt
	return out
}

/** A sub-playbook that expanded to nothing (no inner rows at all): it settles empty instead of pending forever. */
export function emptySubResult(blockId: string, receivedAt?: number): PlaybookNodeRun {
	const out: PlaybookNodeRun = {
		node_id: blockId,
		node_type: "subplaybook",
		status: "empty",
		summary: innerProgressText({ settled: 0, total: 0 }),
		data: null,
		error: null,
		can_decide: false,
		can_withdraw: false,
		started_at: null,
		finished_at: null,
		inner_rollup: { settled: 0, total: 0 }
	}
	if (typeof receivedAt === "number") out.received_at = receivedAt
	return out
}

/** A result this module made for a sub-playbook block (never one the server sent). */
export function isRollup(r: Pick<PlaybookNodeRun, "inner_rollup"> | null | undefined): boolean {
	return !!r?.inner_rollup
}

/** The run's progress: blocks no longer pending or running, of every block that ran (synthetic exit joins left out). */
export function runProgressOf(runs: readonly PlaybookNodeRun[]): { done: number; total: number } {
	const real = runs.filter(r => !isExitJoin(r))
	return { done: real.filter(r => r.status !== "pending" && r.status !== "running").length, total: real.length }
}

/** The separator the backend puts between an inlined block's outer prefix and its own name (block_names.py). */
export const INLINED_SEP = "__"

/**
 * An inlined name without its outer prefix: the backend names an inner block `<outer name>__<inner name>`, the outer
 * part possibly shortened (block_names.inlined_block_name), and the badge already names the outer block. The prefix
 * is dropped only when it is (the start of) one of `outerNames`; anything else is kept whole. Never cuts the inner
 * name itself.
 */
export function stripOuterPrefix(name: string, outerNames: readonly string[]): string {
	const outers = outerNames.filter(n => typeof n === "string" && n)
	if (!outers.length) return name
	for (let p = name.lastIndexOf(INLINED_SEP); p > 0; p = name.lastIndexOf(INLINED_SEP, p - 1)) {
		const head = name.slice(0, p) // rb-allow-slice: the outer prefix compared, never display truncation
		const rest = name.slice(p + INLINED_SEP.length)
		if (rest.trim() && outers.some(o => o.startsWith(head))) return rest
	}
	return name
}

/**
 * An inner block's label: its own name in full (its outer prefix dropped when it matches `outerNames`, the outer
 * block's name and id), else its type's label, else its type.
 */
export function innerLabel(run: Pick<PlaybookNodeRun, "name" | "node_type">, typeLabels: Record<string, string>, outerNames: readonly string[] = []): string {
	if (typeof run.name === "string" && run.name.trim()) return stripOuterPrefix(run.name, outerNames)
	return own(typeLabels, run.node_type) ?? run.node_type
}

/** The names an inner id's outer prefix can carry: its outer block's label and its id. */
export function outerNamesOf(id: string, labels: Record<string, string>): string[] {
	const outer = outerBlockId(id)
	if (!outer) return []
	const label = own(labels, outer)
	return label ? [label, outer] : [outer]
}

/** Where an inner block sits: the outer block's name (else its id), then any nested ids; '' for a top-level id. */
export function namespaceText(id: string, labels: Record<string, string>): string {
	const outer = outerBlockId(id)
	if (!outer) return ""
	return [own(labels, outer) ?? outer, ...innerPath(id)].join(" › ")
}

/** A timeline row's label: the block's own label, an inner block's own name or type, else the type. */
export function runRowLabel(run: Pick<PlaybookNodeRun, "node_id" | "node_type" | "name">, labels: Record<string, string>, typeLabels: Record<string, string>): string {
	const mine = own(labels, run.node_id)
	if (mine) return mine
	if (outerBlockId(run.node_id)) return innerLabel(run, typeLabels, outerNamesOf(run.node_id, labels))
	return own(typeLabels, run.node_type) ?? run.node_type
}

/**
 * A log entry's label: a canvas block's own label; an inner block as `<outer block › nested path> › <its own name or
 * type>`, the same name the timeline shows, so two inner blocks of one type read apart.
 */
export function logRowLabel(run: Pick<PlaybookNodeRun, "node_id" | "node_type" | "name">, labels: Record<string, string>, typeLabels: Record<string, string>): string {
	const mine = own(labels, run.node_id)
	if (mine) return mine
	if (!outerBlockId(run.node_id)) return own(typeLabels, run.node_type) ?? run.node_type
	return `${namespaceText(run.node_id, labels)} › ${runRowLabel(run, labels, typeLabels)}`
}

/** The canvas block a run id is shown on: itself when it is a block, else its outer block when that is one. */
export function canvasBlockFor(id: string, canvasIds: ReadonlySet<string>): string | null {
	if (canvasIds.has(id)) return id
	const outer = outerBlockId(id)
	return outer && canvasIds.has(outer) ? outer : null
}

/** A prompt's question from its result's data, else a neutral fallback. */
export function promptQuestionOf(result: Pick<PlaybookNodeRun, "data"> | null | undefined): string {
	const d = result?.data
	const q = isRecord(d) ? d.question : undefined
	return typeof q === "string" && q.trim() ? q : "Choose an option"
}

/** A prompt's options from its result's data (only the string entries of an array). */
export function promptOptionsOf(result: Pick<PlaybookNodeRun, "data"> | null | undefined): string[] {
	const d = result?.data
	const o = isRecord(d) ? d.options : undefined
	return Array.isArray(o) ? o.filter((x): x is string => typeof x === "string") : []
}

/** One row of a sub-playbook block's inner list. */
export interface InnerRow {
	nodeId: string
	run: PlaybookNodeRun
	label: string
	/**
	 * What kind of block it is, always shown beside the name (the type's label, else its type), so a free-text name
	 * never hides that a row is a quarantine or a command.
	 */
	typeLabel: string
	/** The action, artifact or shell it runs, read from what the run recorded (its pending inputs, else its result). */
	identifier: string | null
	/** The nested ids between the outer block and this one, joined with ' › '; null when not nested. */
	path: string | null
	/** Whether it carries a card (a decision to take, an approved change running, or an interrupted block to settle). */
	hasCard: boolean
	/** A failure or a change that did not run (error, denied, expired, interrupted): never folded away. */
	attention: boolean
	/** A skip only deferred behind an open block: it reads as waiting, the way the rollup counts it. */
	deferred: boolean
	risk: string | null
	untrusted: UntrustedSourceRow[]
	prompt: { question: string; options: string[] } | null
}

/** The statuses an inner row lifts above the fold: a failure, or a change that did not run. */
export const ATTENTION_STATUSES: ReadonlySet<string> = new Set(["error", "denied", "expired", "interrupted"])

/** The action / artifact / shell an inner change runs, from its recorded pending inputs, else what it reports it ran. */
export function innerIdentifier(run: Pick<PlaybookNodeRun, "node_type" | "data">): string | null {
	const d = run.data
	if (!isRecord(d)) return null
	const input = own(IDENTIFIER_INPUT, run.node_type)?.input
	const pending = d.pending_inputs
	if (input && isRecord(pending)) {
		const v = compactValue(own(pending, input))
		if (v) return v
	}
	const field = own(EXECUTED_IDENTIFIER, run.node_type)
	const ran = field ? compactValue(own(d, field)) : ""
	return ran || null
}

/**
 * The inner list a sub-playbook block shows: the synthetic exit dropped, the rows with a card first (in the server's
 * order), then the rows that need attention (a failure, a change that did not run), then the rest. A row names its
 * untrusted inputs' source blocks through `names` (inner ones included); `outerNames` (the outer block's name and
 * id) drops the inlined prefix from an inner name, since the badge says where it runs.
 */
export function innerRows(
	inner: readonly InnerRun[],
	opts: {
		typeLabels: Record<string, string>
		riskOf: (type: string) => string | null
		names: Record<string, string>
		outerNames?: readonly string[]
		/** SB-3: whether a check in Shuffle left its answer on this inner block (it keeps the card, as at the top level). */
		hasCheckNote?: (nodeId: string) => boolean
	}
): InnerRow[] {
	const rows: InnerRow[] = inner
		.filter(ir => !ir.synthetic)
		.map(ir => {
			const run = ir.run
			const risk = opts.riskOf(run.node_type)
			const awaiting = run.status === "awaiting_approval" || run.status === "awaiting_prompt"
			const runningApproved = run.status === "running" && risk === "change" && !!run.decided_by
			// D34: an interrupted inner block carries the recovery card (Re-run / Skip), settled through its own `sp/x` id.
			// SB-3: so does an inner error the server offers to check in Shuffle, or that a check left its answer on.
			const checkCard = run.status === "error" && (run.can_check_shuffle === true || opts.hasCheckNote?.(run.node_id) === true)
			const hasCard = awaiting || runningApproved || run.status === "interrupted" || checkCard
			return {
				nodeId: run.node_id,
				run,
				label: innerLabel(run, opts.typeLabels, opts.outerNames ?? []),
				typeLabel: own(opts.typeLabels, run.node_type) ?? run.node_type,
				identifier: innerIdentifier(run),
				path: ir.path.length ? ir.path.join(" › ") : null,
				hasCard,
				attention: !hasCard && !ir.deferred && ATTENTION_STATUSES.has(run.status),
				deferred: ir.deferred,
				risk,
				untrusted: untrustedSourceRows(isRecord(run.data) ? run.data : null, opts.names),
				prompt: run.status === "awaiting_prompt" ? { question: promptQuestionOf(run), options: promptOptionsOf(run) } : null
			}
		})
	return [...rows.filter(r => r.hasCard), ...rows.filter(r => r.attention), ...rows.filter(r => !r.hasCard && !r.attention)]
}
