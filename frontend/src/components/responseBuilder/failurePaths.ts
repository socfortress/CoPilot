// CF-7: "on failure" edges and every block's own result (`block_status` / `block_error`), as pure functions (no Vue,
// no I/O). One module for the client copies of the backend's rules, so the editor (which handles and menu options a
// block offers), the issues list, the datapath picker and the run view can never disagree:
//
// - validate.py: `failure_branch_not_allowed`, `failure_branch_conflict` (`_failure_conflicts`, a forward walk that
//   stops at Joins), `invalid_block_meta_path` and `block_meta_of_subplaybook`, with their fixed texts verbatim;
// - outputs.py: `block_status_of` (how a block's result reads as `block_status`);
// - executor.py `_edge_taken`: which edges a run took, for the run canvas (DE-4: its whole path, `edgeOutcomes`).
//
// Nothing here cuts or rewrites a value: the texts are fixed strings, and the run labels are whole phrases.
import type { PlaybookBinding } from "@/types/playbooks.d"
import { FAILURE_BRANCH } from "./edgeRouting"

/** The block-result datapath that says how a block ended (outputs.py BLOCK_STATUS_PATH). */
export const BLOCK_STATUS = "block_status"
/** The block-result datapath that carries a failed block's error text (outputs.py BLOCK_ERROR_PATH). */
export const BLOCK_ERROR = "block_error"
/** Both block-result datapaths (outputs.py BLOCK_META_PATHS). */
export const BLOCK_META_PATHS: readonly string[] = [BLOCK_STATUS, BLOCK_ERROR]

/** The backend's fixed texts for the four CF-7 checks (validate.py FIXED_MESSAGES), verbatim. */
export const FAILURE_TEXTS = {
	failure_branch_not_allowed:
		"A failure branch may only leave a block that can fail: not a Join, a Prompt or a Sub-playbook block " +
		"(draw the failure path inside the sub-playbook).",
	failure_branch_conflict:
		"A block can't follow both a block's failure path and its normal path, directly or further on: that block " +
		"could never run. Join them with a Join to run after either.",
	invalid_block_meta_path: "A block result is read as block_status or block_error, and is never a for-each list.",
	block_meta_of_subplaybook: "A sub-playbook has no single result; read block_status or block_error of a block inside it."
} as const

/** The block shape these checks read (a canvas block satisfies it). */
export interface FailureNode {
	id: string
	data: {
		def: { type: string; can_fail?: boolean }
		bindings: Record<string, PlaybookBinding | unknown>
		foreach?: { node: string; path?: string | null } | null
	}
}

/** The edge shape these checks read. */
export interface FailureEdge {
	source: string
	target: string
	branch?: string | null
}

/** Whether `path` is one of the two block-result datapaths, read whole. */
export function isMetaPath(path: string | null | undefined): boolean {
	return typeof path === "string" && BLOCK_META_PATHS.includes(path)
}

/** Whether `path` walks into a block-result datapath (`block_status.x`): they are text, never read deeper. */
export function isDeepMetaPath(path: string | null | undefined): boolean {
	return typeof path === "string" && BLOCK_META_PATHS.some(meta => path.startsWith(`${meta}.`))
}

function isFailureEdge(e: FailureEdge): boolean {
	return e.branch === FAILURE_BRANCH
}

/**
 * validate.py `failure_branch_not_allowed`: the sources of a failure edge that can't fail (a Join, a Prompt, a
 * Sub-playbook block: `can_fail` false), sorted and once each. A block whose `can_fail` is unknown (an older backend)
 * is not flagged: the server's answer decides.
 */
export function failureNotAllowedSources(nodes: readonly FailureNode[], edges: readonly FailureEdge[]): string[] {
	const byId = new Map(nodes.map(n => [n.id, n]))
	const out = new Set<string>()
	for (const e of edges) {
		if (!isFailureEdge(e)) continue
		const src = byId.get(e.source)
		if (src && src.data.def.can_fail === false) out.add(e.source)
	}
	return [...out].sort()
}

type Successors = Map<string, { target: string; branch: string | null | undefined }[]>

/** Each block's outgoing edges, as validate.py's walk reads them: no dangling edge, no self-edge, no unknown label. */
function successorsOf(byId: ReadonlyMap<string, FailureNode>, edges: readonly FailureEdge[]): Successors {
	const succ: Successors = new Map()
	for (const e of edges) {
		if (!byId.has(e.source) || !byId.has(e.target) || e.source === e.target) continue
		if (e.branch != null && e.branch !== "true" && e.branch !== "false" && e.branch !== FAILURE_BRANCH) continue
		const list = succ.get(e.source) ?? []
		list.push({ target: e.target, branch: e.branch })
		succ.set(e.source, list)
	}
	return succ
}

/** Every block reached forward from `starts` over every edge, stopping at Joins (which run either way); loops once. */
function forwardReach(byId: ReadonlyMap<string, FailureNode>, succ: Successors, starts: Iterable<string>): Set<string> {
	const isJoin = (id: string) => byId.get(id)?.data.def.type === "join"
	const seen = new Set<string>()
	const stack = [...starts].filter(t => !isJoin(t))
	while (stack.length) {
		const id = stack.pop() as string
		if (seen.has(id)) continue
		seen.add(id)
		for (const o of succ.get(id) ?? []) {
			if (!seen.has(o.target) && !isJoin(o.target)) stack.push(o.target)
		}
	}
	return seen
}

/**
 * validate.py `_failure_conflicts`, exactly: every source whose failure path and normal path (any other edge of it:
 * plain, true or false) meet at a block other than a Join, directly or further on. Each side is walked forward over
 * every edge and stops at a Join (which runs either way); an edge to a block not on the canvas and a self-edge are
 * left out; a loop is walked once. Sorted, once each.
 */
export function failureConflictSources(nodes: readonly FailureNode[], edges: readonly FailureEdge[]): string[] {
	const byId = new Map(nodes.map(n => [n.id, n]))
	const succ = successorsOf(byId, edges)
	const out: string[] = []
	for (const source of [...succ.keys()].sort()) {
		const list = succ.get(source) ?? []
		const failureSide = new Set(list.filter(o => o.branch === FAILURE_BRANCH).map(o => o.target))
		const normalSide = new Set(list.filter(o => o.branch !== FAILURE_BRANCH).map(o => o.target))
		if (!failureSide.size || !normalSide.size) continue
		const a = forwardReach(byId, succ, failureSide)
		const b = forwardReach(byId, succ, normalSide)
		if ([...a].some(id => b.has(id))) out.push(source)
	}
	return out
}

/** One block-result reading problem on a block: a deep or for-each path, or a sub-playbook's result. */
export interface MetaPathIssue {
	kind: "meta-path" | "meta-subplaybook"
	/** The input it is on; absent for the block's for-each list. */
	input?: string
}

function nodeRefOf(binding: unknown): { node: string; path: string | null } | null {
	if (!binding || typeof binding !== "object" || Array.isArray(binding) || !("node" in binding)) return null
	const node = (binding as { node?: unknown }).node
	if (typeof node !== "string") return null
	const path = (binding as { path?: unknown }).path
	return { node, path: typeof path === "string" ? path : null }
}

/**
 * validate.py's block-result checks on one block (its lines for NodeRef inputs and the for-each list): a NodeRef
 * path deeper than `block_status` / `block_error` is `meta-path`; else one of them read of a Sub-playbook block is
 * `meta-subplaybook`; a for-each list path that is one of them, or deeper, is `meta-path` (no input). A reference to
 * the block itself is left to the server's own check.
 */
export function metaPathIssues(node: FailureNode, byId: ReadonlyMap<string, FailureNode>): MetaPathIssue[] {
	const out: MetaPathIssue[] = []
	for (const [input, binding] of Object.entries(node.data.bindings || {})) {
		const ref = nodeRefOf(binding)
		if (!ref || ref.node === node.id) continue
		if (isDeepMetaPath(ref.path)) out.push({ kind: "meta-path", input })
		else if (isMetaPath(ref.path) && byId.get(ref.node)?.data.def.type === "subplaybook") out.push({ kind: "meta-subplaybook", input })
	}
	const fePath = node.data.foreach?.path ?? null
	if (node.data.foreach && (isMetaPath(fePath) || isDeepMetaPath(fePath))) out.push({ kind: "meta-path" })
	return out
}

function dataFlag(data: unknown, key: string): boolean {
	return !!data && typeof data === "object" && !Array.isArray(data) && Object.hasOwn(data, key) && (data as Record<string, unknown>)[key] === true
}

/** outputs.py `result_may_have_run`: an error after which the block may still have had its side effect. */
export function mayHaveRun(status: string | null | undefined, data: unknown): boolean {
	return status === "error" && dataFlag(data, "may_have_run")
}

/**
 * outputs.py `block_status_of`: a result's status as `block_status` reads it. ok, empty and blocked (it ran; a
 * Decision that did not match still ran) are `success`; an error is `failed`, or `unknown` when it may have run;
 * anything else has not ended (`skipped`), which no running block ever reads.
 */
export function blockStatusOf(status: string | null | undefined, data?: unknown): string {
	if (status === "ok" || status === "empty" || status === "blocked") return "success"
	if (status === "error") return mayHaveRun(status, data) ? "unknown" : "failed"
	return "skipped"
}

/**
 * Whether a result is a real ending `block_status` reads: ok, empty, blocked or error, and not a dry run's preview (a
 * dry run never fails, so its `ok` is no success). A block still pending, running, awaiting a decision or skipped has
 * not ended: a running reader never sees it, so the picker shows no value for it.
 */
export function hasEnded(status: string | null | undefined, data?: unknown): boolean {
	if (status !== "ok" && status !== "empty" && status !== "blocked" && status !== "error") return false
	return !dataFlag(data, "dry_run")
}

/**
 * How an edge fared in the run on the canvas (DE-4 adds the run's path to CF-7's failure outcomes):
 * - `taken`: the run went through it (its source took it and its target ran; a failure edge whose source errored);
 * - `active`: the run is going through it now (its source took it and its target is running or awaiting a human);
 * - `not-taken`: its own source ran and chose another of its paths (a Decision branch that didn't match, CF-7's
 *   failure edge out of a block that ran, or CF-7's plain edge a failure routed away);
 * - `held`: its source took it, but its target was skipped anyway (another way into it was not taken), so the run
 *   stopped there. Said as "Next block skipped", never "Not taken": this edge was the source's choice;
 * - `closed`: the run never passed through it (its source never ended so as to take it, or a Join ran through
 *   another edge). Drawn like `not-taken`, in plainer words;
 * - `unknown`: CF-7, an error after which the block may have run (neither path ran).
 */
export type EdgeRunState = "taken" | "active" | "not-taken" | "held" | "closed" | "unknown"

const RAN: ReadonlySet<string> = new Set(["ok", "empty", "blocked"])

// The executor's edge rules (executor.py `_edge_taken`), shared with subplaybookRuns' deferred-skip port.
const TRUE_STATUSES: ReadonlySet<string> = new Set(["ok", "empty"])
const BLOCKING_STATUSES = ["blocked", "skipped", "denied", "expired", "withdrawn", "cancelled", "dismissed"]
/** The statuses after which a plain edge is not (or not yet) taken (executor.py `_edge_taken`'s last rule). */
export const DEFER_STATUSES: ReadonlySet<string> = new Set([...BLOCKING_STATUSES, "awaiting_approval", "awaiting_prompt", "running", "interrupted"])

/**
 * executor.py `_edge_taken`: is the edge from a source with `status` taken, given its branch label? CF-7: a failure
 * edge only when the source ended in an error whose outcome is known (`unknown`: it may have run, so neither path
 * runs); a plain edge out of a block with a failure path (`failureRouted`) is not taken when that block errored; a
 * plain edge out of a change action (`change`) only when it ran.
 */
export function edgeTakenBy(
	branch: string | null | undefined,
	status: string,
	opts: { change?: boolean; failureRouted?: boolean; unknown?: boolean } = {}
): boolean {
	if (branch === FAILURE_BRANCH) return status === "error" && !opts.unknown
	if (branch === "true") return TRUE_STATUSES.has(status)
	if (branch === "false") return status === "blocked"
	if (opts.failureRouted && status === "error") return false
	if (opts.change) return TRUE_STATUSES.has(status)
	return !DEFER_STATUSES.has(status)
}

/** What the canvas knows beyond each block's result, to read the run's path (DE-4). */
export interface EdgeOutcomeOptions {
	/** The run on the canvas is a dry run: nothing was decided, so every edge stays idle. */
	dryRun?: boolean
	/** A change action (approval-gated): its plain edges are taken only when it ran. */
	isChange?: (id: string) => boolean
	/**
	 * A Join: once every incoming branch has settled it runs if any one incoming edge was taken, so an edge into one
	 * that ran may not have been.
	 */
	isJoin?: (id: string) => boolean
	/**
	 * RB-2: a source that takes none of its edges, whatever it ended with: a Decision, Prompt, Join or Sub-playbook
	 * block given a for-each (executor.py `_looped_logic`). The run refuses it, skips every block after it with
	 * `LOGIC_LOOP_SKIP`, and a Join never counts it as a branch taken.
	 */
	closes?: (id: string) => boolean
	/** A skip only deferred behind an open block (subplaybookRuns.deferredSkipIds): nothing is decided yet. */
	isDeferred?: (id: string) => boolean
	/** Whether the run on the canvas had this edge (an edge drawn since says nothing about that run). */
	ranEdge?: (e: FailureEdge & { id: string }) => boolean
	/**
	 * The run's own answer for an edge whose source's canvas result can't say (an edge out of a sub-playbook block:
	 * the run took it from a block inside, and the block's rollup is no edge rule's input): true or false once that
	 * block settled, null while it hasn't, undefined to judge the edge from its source's result as usual.
	 */
	takesOf?: (e: FailureEdge & { id: string }) => boolean | null | undefined
}

interface EdgeResult {
	status: string
	data?: unknown
}

/** The target is running or waiting on a human. */
const ACTIVE: ReadonlySet<string> = new Set(["running", "awaiting_approval", "awaiting_prompt"])
/** The target was reached: it ran (or started to), whatever it ended with. */
const REACHED: ReadonlySet<string> = new Set(["ok", "empty", "blocked", "error", "denied", "expired", "withdrawn", "interrupted"])
/**
 * A source whose outcome decides its edges for good. A dismissed block is never re-run and a cancelled one never
 * runs on, so their edges are closed like those of a skipped block (an edge into a block cancelled with them stays
 * neutral: its target has no outcome). A block still open, or interrupted (it may be re-run), decides nothing yet.
 */
const SETTLED_SOURCE: ReadonlySet<string> = new Set(["ok", "empty", "blocked", "error", "skipped", "denied", "expired", "withdrawn", "dismissed", "cancelled"])

/**
 * executor.py `_edge_taken` for one edge of the run's own graph, from its source's run row: null while that row is
 * missing, not settled, or a dry run's (nothing is decided yet).
 */
export function edgeTakenInRun(
	branch: string | null | undefined,
	row: EdgeResult | null | undefined,
	opts: { change?: boolean; failureRouted?: boolean } = {}
): boolean | null {
	if (!row || !SETTLED_SOURCE.has(row.status) || dataFlag(row.data, "dry_run")) return null
	return edgeTakenBy(branch, row.status, { ...opts, unknown: mayHaveRun(row.status, row.data) })
}

/** CF-7's rules, from the source alone: a failure edge, and a plain edge out of a block with a failure path. */
function cf7Outcome(e: FailureEdge, src: EdgeResult, failureSources: ReadonlySet<string>): EdgeRunState | null {
	if (src.status !== "error" && !RAN.has(src.status)) return null
	const unknown = mayHaveRun(src.status, src.data)
	if (isFailureEdge(e)) return unknown ? "unknown" : src.status === "error" ? "taken" : "not-taken"
	if (e.branch == null && failureSources.has(e.source) && src.status === "error") return unknown ? "unknown" : "not-taken"
	return null
}

/**
 * Each edge's run outcome (by edge id), from its ends' live results. Never changes the edges it reads.
 *
 * First CF-7's rules, from the source alone (executor.py `_edge_taken` for what CF-7 changes): a failure edge is
 * taken when its source ended in an error, not taken when it ran, and `unknown` when it errored after it may have run
 * (neither path runs); a plain edge out of a block with a failure path is not taken when that block errored, `unknown`
 * likewise. A taken edge into a block running now is `active`.
 *
 * Then the run's path (DE-4), once the target has a result: whether the source took the edge is `_edge_taken` on its
 * settled status (or the run's own answer, `opts.takesOf`, for an edge out of a sub-playbook block). Into a running or
 * awaiting target a taken edge is `active`; into a target that ran it is `taken` (a block other than a Join runs only
 * with every incoming edge taken), but a Join runs once every incoming branch has settled if any one edge was taken,
 * so an edge into one that its source didn't take is not; into a skipped target a taken edge is `held` (the run stopped at that block for another reason). An edge
 * not taken is `not-taken` when it is a true/false branch out of a block that ran (its Decision chose the other),
 * else `closed`. RB-2: every edge out of a source `opts.closes` names (a looped logic block, refused) is not taken,
 * failure edges included, so it reads `closed` once its target has a result.
 *
 * Idle (null): a dry run (`opts.dryRun`, or a dry-run result at either end: a dry run decides nothing), an edge the
 * run on the canvas never had (`opts.ranEdge`), a source without a result or still open (interrupted included), a
 * target without a result, pending, cancelled or dismissed, and a skip only deferred behind an open block
 * (`opts.isDeferred`).
 */
export function edgeOutcomes(
	edges: readonly (FailureEdge & { id: string })[],
	resultOf: (id: string) => EdgeResult | null | undefined,
	opts: EdgeOutcomeOptions = {}
): Record<string, EdgeRunState | null> {
	const failureSources = new Set(edges.filter(isFailureEdge).map(e => e.source))
	const isChange = opts.isChange ?? (() => false)
	const isJoin = opts.isJoin ?? (() => false)
	const isDeferred = opts.isDeferred ?? (() => false)
	const closes = opts.closes ?? (() => false)
	const out: Record<string, EdgeRunState | null> = {}
	for (const e of edges) {
		out[e.id] = null
		if (opts.dryRun) continue
		const src = resultOf(e.source)
		const tgt = resultOf(e.target) ?? null
		if (!src || dataFlag(src.data, "dry_run") || (tgt && dataFlag(tgt.data, "dry_run"))) continue
		if (opts.ranEdge && !opts.ranEdge(e)) continue
		const runTakes = opts.takesOf?.(e)
		if (runTakes === null) continue
		let takes: boolean
		// RB-2: a refused looped logic block takes no edge, its failure edges included (executor.py `_branch_skipped`)
		const closed = closes(e.source)
		if (runTakes === undefined) {
			const cf7 = closed ? null : cf7Outcome(e, src, failureSources)
			if (cf7) {
				out[e.id] = cf7 === "taken" && tgt && ACTIVE.has(tgt.status) ? "active" : cf7
				continue
			}
			if (!tgt || !SETTLED_SOURCE.has(src.status)) continue
			if (src.status === "skipped" && isDeferred(e.source)) continue
			takes = closed
				? false
				: edgeTakenBy(e.branch, src.status, {
						change: isChange(e.source),
						failureRouted: failureSources.has(e.source),
						unknown: mayHaveRun(src.status, src.data)
					})
		} else {
			if (!tgt) continue
			takes = runTakes
		}
		if (tgt.status === "skipped" && isDeferred(e.target)) continue
		const decided = (e.branch === "true" || e.branch === "false") && RAN.has(src.status)
		const notTaken: EdgeRunState = decided ? "not-taken" : "closed"
		if (ACTIVE.has(tgt.status)) out[e.id] = takes ? "active" : notTaken
		else if (REACHED.has(tgt.status)) out[e.id] = takes || (!closed && !isJoin(e.target)) ? "taken" : notTaken
		else if (tgt.status === "skipped") out[e.id] = takes ? "held" : notTaken
	}
	return out
}

/** The words an edge's pill shows: a failure edge always says so; a plain edge only when the run decided it. */
export const EDGE_RUN_LABEL = {
	failure: {
		base: "On failure",
		taken: "On failure · taken",
		active: "On failure · taken",
		"not-taken": "On failure · not taken",
		held: "On failure · next block skipped",
		closed: "On failure · not taken",
		unknown: "On failure · may have run — neither path ran"
	},
	plain: {
		"not-taken": "Not taken: the failure path ran",
		held: "Next block skipped",
		closed: "Not taken",
		unknown: "May have run — neither path ran"
	}
} as const

/**
 * The run's word for an edge it did not go through. Only edges say it: a Decision whose condition was false reads
 * "Took False" on its card (blockView), so the card never shares a phrase with the branch it rejected.
 */
export const EDGE_NOT_TAKEN = "Not taken"
/** The run's word for an edge its source took into a block that was skipped anyway (another way in wasn't taken). */
export const EDGE_HELD = "Next block skipped"

/** The second pill a True / False edge shows beside its branch pill once the run didn't go through it; else null. */
export function edgeRunPill(branch: string | null | undefined, state: EdgeRunState | null | undefined): string | null {
	if (branch !== "true" && branch !== "false") return null
	if (state === "held") return EDGE_HELD
	return state === "not-taken" || state === "closed" ? EDGE_NOT_TAKEN : null
}

/** A Decision quick-pick: compare the block's `block_status` to one of its values. */
export interface StatusChip {
	value: string
	label: string
}

const CHIP_LABEL: Readonly<Record<string, string>> = {
	success: "Succeeded?",
	failed: "Failed?",
	unknown: "Outcome unknown?"
}

/** The Decision quick-picks for the server's `block_status_values`, in its order; an unknown value reads `Is "x"?`. */
export function blockStatusChips(values: readonly string[]): StatusChip[] {
	return values.map(value => ({ value, label: Object.hasOwn(CHIP_LABEL, value) ? CHIP_LABEL[value] : `Is "${value}"?` }))
}

/** Whether a binding reads another block's `block_status` (so a Decision offers the quick-picks). */
export function readsBlockStatus(binding: unknown): boolean {
	return nodeRefOf(binding)?.path === BLOCK_STATUS
}

/** The block a binding reads, when it is a NodeRef (the Decision's value). */
export function nodeRefSourceOf(binding: unknown): string | null {
	return nodeRefOf(binding)?.node ?? null
}

/** Where a Decision sits relative to the block whose `block_status` it reads, when an error of that block closes it. */
export type StatusSide = "normal" | "failure" | "both"

/** The Decision quick-picks that can come true where the Decision sits, and why the others are left out. */
export interface StatusChipPlan {
	chips: StatusChip[]
	/** null when every value can be read; else where the Decision sits (the editor says so in one line). */
	side: StatusSide | null
}

/**
 * Where `decisionId` sits after `sourceId`, by the executor's `_edge_taken` (CF-7): the "normal" side is every block
 * reached, without passing a Join, from the source's edges that are not taken when it errors (a true/false edge
 * always; a plain edge when the source has a failure path or is a change action, `isChange`); the "failure" side is
 * every block reached the same way from its failure edges. A block on the normal side never runs after the source
 * failed (nor after an unknown outcome); one on the failure side runs only after it failed. Null when the Decision is
 * on neither side (it reads whatever the source ended with), or the source is not on the canvas or is the Decision.
 */
export function decisionSide(
	decisionId: string,
	sourceId: string,
	nodes: readonly FailureNode[],
	edges: readonly FailureEdge[],
	isChange: (id: string) => boolean
): StatusSide | null {
	const byId = new Map(nodes.map(n => [n.id, n]))
	if (sourceId === decisionId || !byId.has(sourceId) || !byId.has(decisionId)) return null
	const succ = successorsOf(byId, edges)
	const out = succ.get(sourceId) ?? []
	const routed = out.some(o => o.branch === FAILURE_BRANCH) || isChange(sourceId)
	const closed = out.filter(o => o.branch === "true" || o.branch === "false" || (o.branch == null && routed)).map(o => o.target)
	const failure = out.filter(o => o.branch === FAILURE_BRANCH).map(o => o.target)
	const onNormal = forwardReach(byId, succ, closed).has(decisionId)
	const onFailure = forwardReach(byId, succ, failure).has(decisionId)
	if (onNormal && onFailure) return "both"
	if (onNormal) return "normal"
	return onFailure ? "failure" : null
}

/** The `block_status` values a Decision on each side can never read (a failure side never reads an unknown outcome). */
const DEAD_VALUES: Readonly<Record<StatusSide, readonly string[]>> = {
	normal: ["failed", "unknown"],
	failure: ["success", "unknown"],
	both: ["success", "failed", "unknown"]
}

/**
 * The quick-picks a Decision offers for the server's `block_status_values`: every one, unless the Decision sits on a
 * side of the source where some can never come true (`decisionSide`); those are left out, so a chip never builds a
 * branch that can't run.
 */
export function statusChipPlan(
	decisionId: string,
	sourceId: string,
	nodes: readonly FailureNode[],
	edges: readonly FailureEdge[],
	isChange: (id: string) => boolean,
	values: readonly string[]
): StatusChipPlan {
	const side = decisionSide(decisionId, sourceId, nodes, edges, isChange)
	const dead = side ? DEAD_VALUES[side] : []
	return { chips: blockStatusChips(values).filter(c => !dead.includes(c.value)), side }
}

/** The one line the editor shows when some quick-picks are left out, naming the block the Decision reads. */
export function statusSideNote(side: StatusSide, block: string): string {
	if (side === "normal") {
		return `This Decision runs only when ${block} succeeds: put it on the failure path, or after a Join, to test a failure.`
	}
	if (side === "failure") return `This Decision is on the failure path of ${block}, so it runs only when ${block} failed.`
	return `This Decision follows both paths of ${block}, so it never runs: join them with a Join.`
}

/** The Connections menu's extra option for a block that can fail. */
export const FAILURE_OPTION = { label: "Run on failure", value: FAILURE_BRANCH } as const

/**
 * The branch options an outgoing edge offers: the usual ones, plus "Run on failure" when its block can fail, or when
 * the edge already is a failure edge (so a stray one stays readable and can be changed back).
 */
export function branchOptionsFor<O extends { label: string; value: string }>(
	base: readonly O[],
	def: { can_fail?: boolean } | null | undefined,
	current: string | null | undefined
): (O | typeof FAILURE_OPTION)[] {
	const options: (O | typeof FAILURE_OPTION)[] = [...base]
	if (def?.can_fail === true || current === FAILURE_BRANCH) options.push(FAILURE_OPTION)
	return options
}
