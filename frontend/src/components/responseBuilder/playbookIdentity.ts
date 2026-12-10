// Playbook identity and the unsaved-change flag (D18), as pure functions (no Vue, no I/O). The one
// graph serializer `savedGraphOf` is what the save (POST), the update (PUT), the Export JSON download
// and the dirty snapshot all read, so a freshly loaded playbook can never read dirty: load captures the
// baseline from the same bytes a save would send. Positions are rounded to integers so Vue Flow's own
// sub-pixel write-back of node positions never flips the flag.
import type { LayoutDirection } from "./graphView"
import type { PlaybookBinding, PlaybookIssue, PlaybookSavedGraph, PlaybookSource } from "@/types/playbooks.d"
import { bindingText } from "./blockView"
import { edgePayload, normalizeBranch } from "./edgeRouting"
import { FAILURE_TEXTS, failureConflictSources, failureNotAllowedSources, metaPathIssues } from "./failurePaths"
import { isTerminalId, stripVirtual } from "./graphView"
import { BINDING_DEFAULT_MAX, changeAncestors, OPTIONAL_KIND_CODE, OPTIONAL_TEXTS, optionalIssues } from "./optionalBindings"
import { stripBlankValueArg } from "./shuffleCategories"

/** The node fields the serializer and the issue check read (a structural view of a canvas block). */
export interface IdentityNode {
	id: string
	position: { x: number; y: number }
	data: {
		def: {
			type: string
			inputs?: { name: string; label?: string; required?: boolean; kind?: string; optional_allowed?: boolean }[]
			can_fail?: boolean
			/** "change" marks an endpoint action (CF-8: no optional binding reaches one). */
			risk?: string | null
		}
		bindings: Record<string, PlaybookBinding | unknown>
		foreach?: { node: string; path?: string | null } | null
		name?: string | null
		notes?: string | null
	}
}

/** The edge fields the serializer and the issue check read. */
export interface IdentityEdge {
	source: string
	target: string
	branch?: string
}

/**
 * The exact saved-graph payload a save sends: every real block with its rounded position, bindings,
 * for-each, name and notes, every real edge as {source,target,branch}, plus the canvas's flow direction
 * in meta.layout. Start/End anchors and derived edges are stripped (stripVirtual), so the download and
 * the snapshot never carry them. The ONE serializer for save, update, export and the dirty snapshot.
 */
export function savedGraphOf(
	nodes: readonly IdentityNode[],
	edges: readonly IdentityEdge[],
	direction: LayoutDirection
): PlaybookSavedGraph & { meta: { layout: { direction: LayoutDirection } } } {
	const graph = stripVirtual({
		nodes: nodes.map(n => ({
			id: n.id,
			type: n.data.def.type,
			position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
			// SH10: an "any tool" block's blank value is left out here too (its presence asks the backend to map a value),
			// so a saved, exported or sub-playbook copy is the graph Validate checked
			inputs: stripBlankValueArg(n.data.def.type, n.data.bindings),
			foreach: n.data.foreach || null,
			name: n.data.name,
			notes: n.data.notes || undefined
		})),
		edges: edges.map(edgePayload)
	})
	return { ...graph, meta: { layout: { direction } } } as PlaybookSavedGraph & { meta: { layout: { direction: LayoutDirection } } }
}

/** A stable JSON snapshot of the saved graph: two equal canvases serialize byte-for-byte equal. */
export function graphSnapshot(nodes: readonly IdentityNode[], edges: readonly IdentityEdge[], direction: LayoutDirection): string {
	return JSON.stringify(savedGraphOf(nodes, edges, direction))
}

/**
 * The playbook-level identity a save carries (name, description, tags, scope), normalized the way a save
 * sends it (name/description trimmed, scope "" → null). The dirty flag folds this in beside the graph
 * snapshot, so renaming the playbook or editing its description/tags/scope — the headline D18 edits — flips
 * the flag and arms the leave guards, while a load-then-no-edit stays clean (the baseline is captured from
 * the same bytes a save would send). The graph snapshot itself stays graph-only for the save-payload equality.
 */
export function identitySnapshot(name: string, description: string, tags: readonly string[], scope: string | null): string {
	return JSON.stringify({ name: name.trim(), description: description.trim(), tags: [...tags], scope: scope || null })
}

/** The playbook identity a snapshot folds in beside the graph. */
export interface SnapshotIdentity {
	name: string
	description: string
	tags: readonly string[]
	scope: string | null
}

/**
 * RB-38: the dirty baseline of a graph already serialized (graphSnapshot's string, e.g. the exact bytes a save sent),
 * with the playbook identity beside it. builderSnapshot is this over the live canvas, so the two never differ in form.
 */
export function savedSnapshot(graphKey: string, identity: SnapshotIdentity): string {
	return `${graphKey}|${identitySnapshot(identity.name, identity.description, identity.tags, identity.scope)}`
}

/** The whole dirty baseline: the graph snapshot plus the playbook identity (see identitySnapshot). */
export function builderSnapshot(
	nodes: readonly IdentityNode[],
	edges: readonly IdentityEdge[],
	direction: LayoutDirection,
	identity: SnapshotIdentity
): string {
	return savedSnapshot(graphSnapshot(nodes, edges, direction), identity)
}

/**
 * What to fix before launch: every required input bound to nothing (the card's own "empty" rule), and
 * every Decision block with no True/False branch leaving it. The engine still runs on ids, so a block's
 * display name (else its id) names the issue for the analyst. CF-7 adds the client copies of the server's
 * failure-branch and block-result checks (failurePaths.ts), each with the server's fixed text as its detail, and
 * CF-8 those of the optional-binding checks (optionalBindings.ts).
 */
export function playbookIssues(
	nodes: readonly IdentityNode[],
	edges: readonly IdentityEdge[],
	defaultMax: number = BINDING_DEFAULT_MAX
): PlaybookIssue[] {
	const issues: PlaybookIssue[] = []
	for (const node of nodes) {
		const name = node.data.name || node.id
		for (const inp of node.data.def.inputs || []) {
			if (!inp.required) continue
			if (bindingText(node.data.bindings[inp.name], {}, {}, { required: true }).kind === "empty") {
				issues.push({ nodeId: node.id, name, kind: "missing-input", detail: inp.label || inp.name, input: inp.name })
			}
		}
		if (node.data.def.type === "decision") {
			const branches = new Set(edges.filter(e => e.source === node.id).map(e => normalizeBranch(e.branch)))
			if (!branches.has("true") && !branches.has("false")) {
				issues.push({ nodeId: node.id, name, kind: "no-branch", detail: "No True / False branch" })
			}
		}
	}
	const byId = new Map(nodes.map(n => [n.id, n]))
	const nameOf = (id: string) => byId.get(id)?.data.name || id
	for (const id of failureNotAllowedSources(nodes, edges)) {
		issues.push({ nodeId: id, name: nameOf(id), kind: "failure-not-allowed", detail: FAILURE_TEXTS.failure_branch_not_allowed })
	}
	for (const id of failureConflictSources(nodes, edges)) {
		issues.push({ nodeId: id, name: nameOf(id), kind: "failure-conflict", detail: FAILURE_TEXTS.failure_branch_conflict })
	}
	for (const node of nodes) {
		for (const m of metaPathIssues(node, byId)) {
			const detail = m.kind === "meta-path" ? FAILURE_TEXTS.invalid_block_meta_path : FAILURE_TEXTS.block_meta_of_subplaybook
			issues.push({ nodeId: node.id, name: nameOf(node.id), kind: m.kind, detail, ...(m.input ? { input: m.input } : {}) })
		}
	}
	// CF-8: the client copies of the server's optional-binding checks, each with its fixed text
	const feeding = changeAncestors(nodes, edges)
	for (const node of nodes) {
		for (const o of optionalIssues(node, feeding, defaultMax)) {
			const detail = OPTIONAL_TEXTS[OPTIONAL_KIND_CODE[o.kind]]
			issues.push({ nodeId: node.id, name: nameOf(node.id), kind: o.kind, detail, ...(o.input ? { input: o.input } : {}) })
		}
	}
	return issues
}

/** A saved, non-template playbook is loaded (Save updates it in place; otherwise Save opens Save as). */
export function isSavedNonTemplate(kind: PlaybookSource, id: string | null): boolean {
	return kind === "saved" && !!id
}

const SOURCE_LABELS: Record<PlaybookSource, string> = {
	new: "New",
	template: "Template",
	saved: "Saved",
	run: "Run"
}

/** The source chip's word for where the loaded graph came from. */
export function sourceLabel(kind: PlaybookSource): string {
	return SOURCE_LABELS[kind] ?? "New"
}

/** The backend's limits on a launch's playbook id and name (schema/playbooks.py RunRequest). */
export const PLAYBOOK_ID_MAX = 80
export const PLAYBOOK_NAME_MAX = 255

/**
 * CF-D1 / R19: the canvas positions a launch sends, `{block id: {x, y}}`, rounded like savedGraphOf. The Start/End
 * anchors and any point that isn't a finite number are left out (display only: the backend drops them too).
 */
export function canvasPositions(nodes: readonly { id: string; position: { x: number; y: number } }[]): Record<string, { x: number; y: number }> {
	const out: Record<string, { x: number; y: number }> = {}
	for (const n of nodes) {
		if (isTerminalId(n.id)) continue
		const x = n.position?.x
		const y = n.position?.y
		if (typeof x !== "number" || typeof y !== "number" || !Number.isFinite(x) || !Number.isFinite(y)) continue
		out[n.id] = { x: Math.round(x), y: Math.round(y) }
	}
	return out
}

/**
 * CF-D1: the playbook a launch names (its id and trimmed name), so Recent runs and the approvals queue show it. An
 * id or a name over the backend's limit is left out, never cut short: a display field never gets a launch refused.
 */
export function launchIdentity(id: string | null | undefined, name: string | null | undefined): { playbook_id?: string; playbook_name?: string } {
	const out: { playbook_id?: string; playbook_name?: string } = {}
	// Counted in code points, as the backend counts them.
	if (typeof id === "string" && id && Array.from(id).length <= PLAYBOOK_ID_MAX) out.playbook_id = id
	const trimmed = typeof name === "string" ? name.trim() : ""
	if (trimmed && Array.from(trimmed).length <= PLAYBOOK_NAME_MAX) out.playbook_name = trimmed
	return out
}
