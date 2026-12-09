// D22: the backend's validation issues on the canvas, as pure functions (no Vue, no I/O). The builder keeps
// ONE issues surface: D18's client checks (playbookIdentity.ts:playbookIssues) merged with the issues the
// server returned from POST /playbooks/validate, or from a refused Save / Launch ({success:false, message,
// issues}). A server issue stays "live" (rings its block, lists in the panel) only while its block is
// structurally unchanged since the answer: a block's fingerprint covers its type, bindings, for-each and its
// in/out edges, never its position, name, notes or result. Every string here is untrusted text: nothing is
// rewritten, the view escapes it (visibleText / Breakable, never raw markup).
import type { IdentityEdge, IdentityNode } from "./playbookIdentity"
import type { BuilderIssue, NodeIssueMark, PlaybookIssue, PlaybookValidationIssue } from "@/types/playbooks.d"
import { normalizeBranch } from "./edgeRouting"
import { VALUE_ARG_INPUT } from "./shuffleCategories"
import { visibleText } from "./untrustedText"

/** A Shuffle action's per-value binding input (shuffle.ts ARG_PREFIX). */
const ARG_INPUT_PREFIX = "arg."

/** The group / row name for an issue that is about the whole graph, not one block. */
export const GRAPH_LEVEL_NAME = "Playbook"

/** The backend code for each client check (so a server row and a client row dedupe). */
export const CLIENT_CODE: Record<PlaybookIssue["kind"], string> = {
	"missing-input": "missing_required_input",
	"no-branch": "decision_no_branch",
	// CF-7: the failure-branch and block-result checks, anchored as the backend anchors them
	"failure-not-allowed": "failure_branch_not_allowed",
	"failure-conflict": "failure_branch_conflict",
	"meta-path": "invalid_block_meta_path",
	"meta-subplaybook": "block_meta_of_subplaybook",
	// CF-8: the optional-binding checks, anchored on the block and input as the backend anchors them
	"invalid-optional-flag": "invalid_optional_flag",
	"invalid-binding-default": "invalid_binding_default",
	"default-without-optional": "default_without_optional",
	"optional-on-change": "optional_not_allowed_on_change",
	"optional-reaches-change": "optional_reaches_change"
}

function isRecord(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}

/**
 * The issues of a backend answer, parsed defensively: [] for a non-array; an item without a string code or
 * message is dropped; severity is "warning" only when exactly that (an unknown one fails loud, as an error);
 * node_id / input become a string or null. The text itself is never altered.
 */
export function parseServerIssues(raw: unknown): PlaybookValidationIssue[] {
	if (!Array.isArray(raw)) return []
	const out: PlaybookValidationIssue[] = []
	for (const item of raw) {
		if (!isRecord(item)) continue
		const { code, message, severity, node_id: nodeId, input } = item
		if (typeof code !== "string" || typeof message !== "string") continue
		out.push({
			code,
			message,
			severity: severity === "warning" ? "warning" : "error",
			node_id: typeof nodeId === "string" ? nodeId : null,
			input: typeof input === "string" ? input : null
		})
	}
	return out
}

/**
 * The issues a refused request carried (`err.response.data.issues`), or null when the body has none (a
 * 422, a network error, a `{detail}` body). Never reads `detail`; the toast keeps using the body's message.
 */
export function issuesFromError(err: unknown): PlaybookValidationIssue[] | null {
	if (!isRecord(err)) return null
	const response = err.response
	if (!isRecord(response)) return null
	const data = response.data
	if (!isRecord(data) || !Array.isArray(data.issues)) return null
	return parseServerIssues(data.issues)
}

/** JSON with every object's keys sorted, so two equal values serialize equal whatever their key order. */
export function stableJson(v: unknown): string {
	if (Array.isArray(v)) return `[${v.map(x => stableJson(x === undefined ? null : x)).join(",")}]`
	if (isRecord(v)) {
		const keys = Object.keys(v)
			.filter(k => v[k] !== undefined)
			.sort()
		return `{${keys.map(k => `${JSON.stringify(k)}:${stableJson(v[k])}`).join(",")}}`
	}
	if (v === undefined) return "null"
	return JSON.stringify(v) ?? "null"
}

/** A block's structural fingerprint: type, bindings, for-each and its in/out edges (never position or name). */
export function nodeFingerprint(node: IdentityNode, edges: readonly IdentityEdge[]): string {
	const outs = edges
		.filter(e => e.source === node.id)
		.map(e => `${e.target}|${normalizeBranch(e.branch) ?? ""}`)
		.sort()
	const ins = edges
		.filter(e => e.target === node.id)
		.map(e => `${e.source}|${normalizeBranch(e.branch) ?? ""}`)
		.sort()
	return stableJson([node.data.def.type, node.data.bindings ?? {}, node.data.foreach ?? null, outs, ins])
}

/**
 * Every block's fingerprint (by id), one print of the whole graph's structure, and (CF-D1) the launch context the
 * server judged it in (the customer and the alert, `contextKey`): the Shuffle checks depend on it.
 */
export interface IssueBasis {
	prints: Map<string, string>
	graph: string
	context: string
}

/** CF-D1: the part of a launch's context the server's checks depend on (the customer and the alert). */
export function contextKey(customerCode: string | null | undefined, alertId: number | null | undefined): string {
	return stableJson([customerCode || null, alertId ?? null])
}

/** RB-31: the customer and alert a `contextKey` names; null for anything that isn't one. */
export function contextOf(key: string): { customer: string | null; alertId: number | null } | null {
	let parsed: unknown
	try {
		parsed = JSON.parse(key)
	} catch {
		return null
	}
	if (!Array.isArray(parsed) || parsed.length !== 2) return null
	const [customer, alertId] = parsed as unknown[]
	if (customer !== null && typeof customer !== "string") return null
	if (alertId !== null && (typeof alertId !== "number" || !Number.isFinite(alertId))) return null
	return { customer, alertId }
}

/** RB-30/RB-31: an alert and customer as the builder says them (untrusted codes through visibleText). */
export function contextTargetText(alertId: number | null | undefined, customer: string | null | undefined): string {
	if (alertId && customer) return `alert #${alertId} · customer ${visibleText(customer)}`
	if (alertId) return `alert #${alertId}`
	if (customer) return `customer ${visibleText(customer)} (no alert)`
	return "no alert or customer"
}

export function issueBasis(nodes: readonly IdentityNode[], edges: readonly IdentityEdge[], context = contextKey(null, null)): IssueBasis {
	const prints = new Map<string, string>()
	for (const n of nodes) prints.set(n.id, nodeFingerprint(n, edges))
	const pairs = [...prints.entries()].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
	return { prints, graph: stableJson(pairs), context }
}

/** CF-D1: the server's Shuffle checks (their codes start with this) depend on the customer and alert sent with them. */
export const SHUFFLE_CODE_PREFIX = "shuffle_"

export function isContextIssue(code: string | null | undefined): boolean {
	return typeof code === "string" && code.startsWith(SHUFFLE_CODE_PREFIX)
}

/** A Shuffle block (its type starts with `shuffle_`): what the server checks against the customer. */
export function hasShuffleBlock(nodes: readonly IdentityNode[]): boolean {
	return nodes.some(n => n.data.def.type.startsWith("shuffle_"))
}

/** The server's last answer: where it came from, its issues and the canvas it judged. */
export interface ServerIssueRecord {
	source: "validate" | "save" | "launch"
	issues: PlaybookValidationIssue[]
	basis: IssueBasis
}

/**
 * Codes whose truth depends on OTHER blocks (a cycle through several blocks, a reference to a block that may
 * come back, a duplicated id): their anchor block's own fingerprint can stay the same while the cause is
 * fixed elsewhere, so they stay live only while the whole graph's structure is unchanged.
 */
export const CROSS_BLOCK_CODES: ReadonlySet<string> = new Set([
	"data_cycle",
	"duplicate_id",
	"noderef_unknown_target",
	"foreach_source_missing",
	"dangling_edge",
	"invalid_noderef_path",
	// CF-7: these depend on other blocks' types or edges, which the anchor's own fingerprint does not cover
	"failure_branch_conflict",
	"failure_branch_not_allowed",
	"block_meta_of_subplaybook",
	// CF-8: whether a block feeds a change action depends on the blocks and edges after it
	"optional_reaches_change",
	// SB-7: these depend on the for-each list block's inputs (its length) and on every Shuffle block of the run
	"shuffle_foreach_too_many_items",
	"shuffle_foreach_items_capped",
	"shuffle_foreach_run_budget",
	// SB-9: a datastore loop's list length depends on the for-each list block's inputs
	"shuffle_datastore_foreach_too_many_items",
	"shuffle_datastore_foreach_items_capped"
])

/** The block type that inlines another playbook at launch (the backend expands it then, not on /validate). */
export const SUBPLAYBOOK_TYPE = "subplaybook"

export function hasSubplaybook(nodes: readonly IdentityNode[]): boolean {
	return nodes.some(n => n.data.def.type === SUBPLAYBOOK_TYPE)
}

/** The warnings of a record, as a record of their own (null when it has none). */
export function warningsOf(record: ServerIssueRecord | null): ServerIssueRecord | null {
	if (!record) return null
	const warnings = record.issues.filter(i => i.severity === "warning")
	return warnings.length ? { ...record, issues: warnings } : null
}

/**
 * What a successful launch leaves: the record's warnings only, re-labelled as the launch's so it can never
 * pass for a clean Validate (a launch answer says nothing about warnings); null when none are left.
 */
export function afterLaunchSuccess(record: ServerIssueRecord | null): ServerIssueRecord | null {
	const w = warningsOf(record)
	return w ? { ...w, source: "launch" } : null
}

/**
 * SBD-3: the warnings a successful launch answered with (backend RunResponse.warnings, e.g. SB-4's
 * shuffle_runs_blocked), parsed like any server issue. A launch that answered 2xx was never refused, so each one
 * is a warning whatever severity it carried: it never becomes an error row, and never blocks the next launch.
 */
export function launchWarnings(raw: unknown): PlaybookValidationIssue[] {
	return parseServerIssues(raw).map(i => ({ ...i, severity: "warning" as const }))
}

/**
 * SBD-3: what a successful launch leaves, given the warnings it answered with. Without any it is exactly
 * afterLaunchSuccess (the earlier answer's warnings, re-labelled as the launch's). With some, the launch's own
 * warnings are the record, judged on the launched canvas, and the earlier answer's warnings are carried beside
 * them (liveServerIssues drops a carried copy of the same warning). Never source "validate": it can't read clean.
 */
export function afterLaunchAnswer(
	server: ServerIssueRecord | null,
	carried: ServerIssueRecord | null,
	warnings: readonly PlaybookValidationIssue[],
	basis: IssueBasis
): { server: ServerIssueRecord | null; carried: ServerIssueRecord | null } {
	const kept = afterLaunchSuccess(server)
	if (!warnings.length) return { server: kept, carried }
	return { server: { source: "launch", issues: [...warnings], basis }, carried: kept ?? carried }
}

/**
 * SBD-3: the toast after a launch that answered with warnings (the server text as given); null when there are none.
 * The backend sends one warning per block (one shuffle_runs_blocked per Shuffle block), so the same text on several
 * blocks is said once with how many blocks carry it; only different texts are counted ("see Issues").
 */
export function launchWarningsText(warnings: readonly PlaybookValidationIssue[]): string | null {
	if (!warnings.length) return null
	const distinct = [...new Set(warnings.map(w => w.message))]
	if (distinct.length === 1) {
		const blocks = warnings.length > 1 ? ` (${warnings.length} blocks)` : ""
		return `The run started with a warning: ${distinct[0]}${blocks}`
	}
	return `The run started with ${distinct.length} different warnings: see Issues`
}

/**
 * The warnings to keep beside a refusal (a refused Save or Launch lists errors only): the previous answer's
 * warnings when it had any, else the ones already carried. A Validate or a successful Save replaces them.
 */
export function carryWarnings(previous: ServerIssueRecord | null, carried: ServerIssueRecord | null): ServerIssueRecord | null {
	return warningsOf(previous) ?? carried
}

/**
 * The canvas block a server `node_id` names: the exact id, else (an expanded sub-playbook's `sp/inner`) the
 * sub-playbook block named by the first segment, with the rest as `inner`.
 */
export function canvasNodeFor(
	nodeId: string | null | undefined,
	ids: ReadonlySet<string> | ReadonlyMap<string, unknown>
): { canvasId: string | null; inner: string | null } {
	if (typeof nodeId !== "string" || !nodeId) return { canvasId: null, inner: null }
	if (ids.has(nodeId)) return { canvasId: nodeId, inner: null }
	const cut = nodeId.indexOf("/")
	if (cut > 0) {
		const head = nodeId.substring(0, cut) // rb-allow-slice: the id's first path segment
		if (ids.has(head)) return { canvasId: head, inner: nodeId.substring(cut + 1) }
	}
	return { canvasId: null, inner: null }
}

/** A server issue still live on the canvas: where it anchors and how many identical ones it stands for. */
export interface LiveServerIssue {
	issue: PlaybookValidationIssue
	canvasId: string | null
	inner: string | null
	count: number
}

/**
 * The records' issues still live on `now`: an anchored issue while its block's fingerprint is unchanged (an
 * edited or removed block drops its issues); a graph-level one, one whose block is not on the canvas, or one
 * whose code depends on other blocks (CROSS_BLOCK_CODES) only while the whole graph's structure is unchanged.
 * Identical issues of one record collapse into one with a count; a later record never repeats an earlier one's.
 */
export function liveServerIssues(
	records: ServerIssueRecord | null | readonly (ServerIssueRecord | null)[],
	now: IssueBasis | null
): LiveServerIssue[] {
	if (!now) return []
	const list = (Array.isArray(records) ? records : [records]).filter((r): r is ServerIssueRecord => !!r)
	const out: LiveServerIssue[] = []
	const earlier = new Set<string>()
	for (const record of list) {
		const byKey = new Map<string, LiveServerIssue>()
		for (const issue of record.issues) {
			const { canvasId, inner } = canvasNodeFor(issue.node_id, record.basis.prints)
			const blockScoped = canvasId !== null && !CROSS_BLOCK_CODES.has(issue.code)
			const live = blockScoped ? now.prints.get(canvasId) === record.basis.prints.get(canvasId) : now.graph === record.basis.graph
			if (!live) continue
			// CF-D1: a Shuffle issue was judged for one customer and alert; another context makes it stale.
			if (isContextIssue(issue.code) && now.context !== record.basis.context) continue
			const key = stableJson([canvasId, inner, issue.code, issue.input ?? null, canvasId === null ? (issue.node_id ?? null) : null])
			if (earlier.has(key)) continue
			const seen = byKey.get(key)
			if (seen) {
				seen.count++
				continue
			}
			const row: LiveServerIssue = { issue, canvasId, inner, count: 1 }
			byKey.set(key, row)
			out.push(row)
		}
		for (const k of byKey.keys()) earlier.add(k)
	}
	return out
}

function inputLabelOf(node: IdentityNode | undefined, input: string | null | undefined): string | null {
	if (!node || !input) return null
	const def = (node.data.def.inputs || []).find(i => i.name === input)
	if (def?.label) return def.label
	// SH10: a Shuffle argument bound on its own (`arg.<name>`), which no declared input lists; `arg._value` is an
	// "any tool" block's value
	if (input === VALUE_ARG_INPUT) return "Value"
	if (input.startsWith(ARG_INPUT_PREFIX) && input.length > ARG_INPUT_PREFIX.length) return `Argument ${input.replace(ARG_INPUT_PREFIX, "")}`
	return null
}

/** A client row's input label: a missing input names itself; any other names its input from the block's definition. */
function clientInputLabel(c: PlaybookIssue, byId: ReadonlyMap<string, IdentityNode>): string | null {
	return c.kind === "missing-input" ? c.detail : inputLabelOf(byId.get(c.nodeId), c.input)
}

/**
 * The ONE merged issues list: live server rows first, then D18's client rows, in canvas order. A client row
 * the server already reported (same block, code and input) is dropped, so the server's severity and code win.
 */
export function mergeIssues(client: readonly PlaybookIssue[], live: readonly LiveServerIssue[], nodes: readonly IdentityNode[]): BuilderIssue[] {
	const byId = new Map<string, IdentityNode>()
	const orderOf = new Map<string, number>()
	nodes.forEach((n, i) => {
		byId.set(n.id, n)
		orderOf.set(n.id, i)
	})
	const rows: { row: BuilderIssue; rank: number; server: boolean }[] = []
	const taken = new Set<string>()
	live.forEach((l, i) => {
		const node = l.canvasId !== null ? byId.get(l.canvasId) : undefined
		const dedupe = `${l.canvasId ?? ""}|${l.issue.code}|${l.issue.input ?? ""}`
		if (l.inner === null) taken.add(dedupe)
		rows.push({
			row: {
				key: `s${i}|${dedupe}|${l.inner ?? ""}`,
				nodeId: l.canvasId,
				name: node ? node.data.name || node.id : GRAPH_LEVEL_NAME,
				kind: "server",
				detail: l.issue.message,
				severity: l.issue.severity,
				code: l.issue.code,
				input: l.issue.input ?? null,
				// an inner issue's input belongs to the sub-playbook's own block type, not this one's
				inputLabel: l.inner === null ? inputLabelOf(node, l.issue.input) : null,
				inner: l.inner,
				unplaced: l.canvasId === null ? (l.issue.node_id ?? null) : null,
				count: l.count
			},
			rank: l.canvasId !== null ? (orderOf.get(l.canvasId) ?? nodes.length) : -1,
			server: true
		})
	})
	client.forEach((c, i) => {
		const code = CLIENT_CODE[c.kind]
		const dedupe = `${c.nodeId}|${code}|${c.input ?? ""}`
		if (taken.has(dedupe)) return
		rows.push({
			row: {
				key: `c${i}|${dedupe}|${c.detail}`,
				nodeId: c.nodeId,
				name: c.name,
				kind: c.kind,
				detail: c.detail,
				severity: "error",
				code,
				input: c.input ?? null,
				inputLabel: clientInputLabel(c, byId)
			},
			rank: orderOf.get(c.nodeId) ?? nodes.length,
			server: false
		})
	})
	// Stable sort: canvas order, server rows before client rows per block.
	return rows
		.map((r, i) => ({ ...r, i }))
		.sort((a, b) => a.rank - b.rank || Number(b.server) - Number(a.server) || a.i - b.i)
		.map(r => r.row)
}

/** One panel group: a block (or the graph) and its rows, errors first. */
export interface IssueGroup {
	key: string
	nodeId: string | null
	name: string
	severity: "error" | "warning"
	issues: BuilderIssue[]
}

/**
 * The rows grouped by block: the graph-level group first, then blocks in `order` (the run order), any other
 * block after them in first-seen order. Errors before warnings inside a group; a group is its worst row.
 */
export function groupIssues(issues: readonly BuilderIssue[], order: readonly string[] = []): IssueGroup[] {
	const groups = new Map<string, IssueGroup>()
	for (const i of issues) {
		const key = i.nodeId === null ? "\u0000graph" : `n:${i.nodeId}`
		let g = groups.get(key)
		if (!g) {
			g = { key, nodeId: i.nodeId, name: i.nodeId === null ? GRAPH_LEVEL_NAME : i.name, severity: "warning", issues: [] }
			groups.set(key, g)
		}
		g.issues.push(i)
		if ((i.severity ?? "error") === "error") g.severity = "error"
	}
	const rank = new Map<string, number>()
	order.forEach((id, i) => rank.set(id, i))
	const list = [...groups.values()]
	const seen = new Map<IssueGroup, number>()
	list.forEach((g, i) => seen.set(g, i))
	const sevRank = (s: string | undefined) => ((s ?? "error") === "error" ? 0 : 1)
	for (const g of list) g.issues = g.issues.map((r, i) => ({ r, i })).sort((a, b) => sevRank(a.r.severity) - sevRank(b.r.severity) || a.i - b.i).map(x => x.r)
	return list.sort((a, b) => {
		if (a.nodeId === null) return b.nodeId === null ? 0 : -1
		if (b.nodeId === null) return 1
		const ra = rank.get(a.nodeId) ?? Number.MAX_SAFE_INTEGER
		const rb = rank.get(b.nodeId) ?? Number.MAX_SAFE_INTEGER
		return ra - rb || (seen.get(a) ?? 0) - (seen.get(b) ?? 0)
	})
}

/**
 * Each block's ring and badge: the live server rows plus, when given, D18's client rows (as errors, minus any
 * the server already reported for the same block, code and input, exactly as mergeIssues drops them), so the
 * badge counts what the panel's group for that block lists. Error beats warning.
 */
export function nodeIssueMarks(
	live: readonly LiveServerIssue[],
	nodes: readonly IdentityNode[],
	client: readonly PlaybookIssue[] = []
): Map<string, NodeIssueMark> {
	const byId = new Map<string, IdentityNode>()
	for (const n of nodes) byId.set(n.id, n)
	const marks = new Map<string, NodeIssueMark>()
	const markOf = (id: string) => {
		let m = marks.get(id)
		if (!m) {
			m = { severity: "warning", items: [] }
			marks.set(id, m)
		}
		return m
	}
	const taken = new Set<string>()
	for (const l of live) {
		if (l.canvasId === null) continue
		if (l.inner === null) taken.add(`${l.canvasId}|${l.issue.code}|${l.issue.input ?? ""}`)
		const m = markOf(l.canvasId)
		if (l.issue.severity === "error") m.severity = "error"
		m.items.push({
			code: l.issue.code,
			message: l.issue.message,
			input: l.issue.input ?? null,
			inputLabel: l.inner === null ? inputLabelOf(byId.get(l.canvasId), l.issue.input) : null,
			inner: l.inner
		})
	}
	for (const c of client) {
		if (!byId.has(c.nodeId)) continue
		const code = CLIENT_CODE[c.kind]
		if (taken.has(`${c.nodeId}|${code}|${c.input ?? ""}`)) continue
		const m = markOf(c.nodeId)
		m.severity = "error"
		m.items.push({
			code,
			message: issueRowText({ kind: c.kind, detail: c.detail }),
			input: c.input ?? null,
			inputLabel: clientInputLabel(c, byId),
			inner: null
		})
	}
	return marks
}

/** Two mark maps say the same (so a drag never hands every card a new prop). */
export function sameMarks(a: ReadonlyMap<string, NodeIssueMark>, b: ReadonlyMap<string, NodeIssueMark>): boolean {
	if (a.size !== b.size) return false
	for (const [id, m] of a) {
		const o = b.get(id)
		if (!o || o.severity !== m.severity || stableJson(o.items) !== stableJson(m.items)) return false
	}
	return true
}

/** How many errors and warnings (a row without a severity counts as an error). */
export function issueTally(issues: readonly { severity?: "error" | "warning" }[]): { errors: number; warnings: number } {
	let errors = 0
	let warnings = 0
	for (const i of issues) {
		if (i.severity === "warning") warnings++
		else errors++
	}
	return { errors, warnings }
}

/**
 * What the last check can vouch for: "clean" when the last Validate found nothing and the graph's structure
 * has not changed since; "partial" when that holds but the graph has a sub-playbook block (the backend checks
 * an inlined playbook only at launch, so a clean Validate says nothing about it); null otherwise.
 */
export function checkState(
	record: ServerIssueRecord | null,
	now: IssueBasis | null,
	nodes: readonly IdentityNode[] = []
): "clean" | "partial" | null {
	if (!record || !now || record.source !== "validate" || record.issues.length || now.graph !== record.basis.graph) return null
	// CF-D1: a clean check of Shuffle blocks held for the customer and alert it was sent with, not for another.
	if (now.context !== record.basis.context && hasShuffleBlock(nodes)) return null
	return hasSubplaybook(nodes) ? "partial" : "clean"
}

/** RB-31: a Validate that checked this very graph's Shuffle blocks for another customer or alert than the one shown now. */
export interface CheckedElsewhere {
	/** The customer and alert it was checked for. */
	customer: string | null
	alertId: number | null
	/** How many of its Shuffle issues are held back until the context matches again. */
	hidden: number
}

/**
 * RB-31: the last Validate's answer was for another customer or alert than `now` (the context a launch sends), the graph
 * is unchanged and it has a Shuffle block, so nothing it said about those blocks holds for this launch; null otherwise.
 */
export function checkedElsewhere(
	record: ServerIssueRecord | null,
	now: IssueBasis | null,
	nodes: readonly IdentityNode[]
): CheckedElsewhere | null {
	if (!record || !now || record.source !== "validate" || now.graph !== record.basis.graph) return null
	if (now.context === record.basis.context || !hasShuffleBlock(nodes)) return null
	const ctx = contextOf(record.basis.context)
	if (!ctx) return null
	return { customer: ctx.customer, alertId: ctx.alertId, hidden: record.issues.filter(i => isContextIssue(i.code)).length }
}

/** RB-31: what the builder says when the last check was for another customer or alert than `launchTarget`. */
export function checkedElsewhereText(c: CheckedElsewhere, launchTarget: string): string {
	const base =
		`Checked for ${contextTargetText(c.alertId, c.customer)}, but a launch sends ${launchTarget}. Shuffle blocks are checked for `
		+ "the customer and alert they run for: set them in Run inputs, or validate again for this launch."
	if (c.hidden <= 0) return base
	return `${base} ${c.hidden} Shuffle issue${c.hidden === 1 ? "" : "s"} found then show${c.hidden === 1 ? "s" : ""} again once Run inputs match.`
}

/** The last Validate found nothing, the graph has not changed since, and no sub-playbook is left unchecked. */
export function isCheckedClean(record: ServerIssueRecord | null, now: IssueBasis | null, nodes: readonly IdentityNode[] = []): boolean {
	return checkState(record, now, nodes) === "clean"
}

/** The row's main line: D18's wording for the client checks, the server's fixed message otherwise. */
export function issueRowText(i: Pick<BuilderIssue, "kind" | "detail">): string {
	if (i.kind === "no-branch") return "Decision has no branch"
	if (i.kind === "missing-input") return `Missing: ${i.detail}`
	return i.detail
}
