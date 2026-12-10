// Block names (SOAR_BUILDER_DESIGN.md section 3.5), the one frontend definition of what an analyst may
// call a block on the canvas — mirroring the backend's domain/block_names.py exactly. A name is a display
// handle (`virustotal_reputation_1`) shown in the card title, every binding and for-each picker, the branch
// labels, the run timeline, the result headers and the approval card's untrusted list, so two blocks of one
// type no longer look identical. The engine never runs on names: bindings, edges, taint and approvals name
// blocks by id, so a rename breaks nothing. Analyst text, so it never becomes markup unescaped. Pure: no Vue.
//
// The slug helpers (`autoNameSlug` and its tables) and the "App" label live in catalog.ts and are reused
// here, never duplicated, so the Apps page's example datapaths and a block's auto name always agree.
import type { CatalogEntry } from "./catalog"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { IDENTIFIER_INPUT, own } from "./blockView"
import { actionDisplayName, appLabelOf, autoNameSlug, RESPOND_NAMES } from "./catalog"

/** A block name: 1 to 50 ASCII letters, digits or underscores (block_names.py BLOCK_NAME_MAX / PATTERN). */
export const BLOCK_NAME_MAX = 50
/** A block's notes: free analyst text, at most this many characters (block_names.py BLOCK_NOTES_MAX). */
export const BLOCK_NOTES_MAX = 500
/** The name a block may carry — the exact shape the backend validates on save and run. */
export const BLOCK_NAME_RE = /^\w{1,50}$/
/** The fixed refusal for an ill-formed name (never the value), equal to block_names.py INVALID_BLOCK_NAME. */
export const INVALID_BLOCK_NAME = `Block names use only letters, digits and underscores, up to ${BLOCK_NAME_MAX} characters`
/** The fixed refusal for two blocks sharing a name (case-insensitive), equal to DUPLICATE_BLOCK_NAMES. */
export const DUPLICATE_BLOCK_NAMES = "Block names must be unique"

/** The minimum a naming function reads off a block (a FlowNode satisfies it). */
export interface NameNode {
	id: string
	position: { x: number; y: number }
	data: {
		def: Pick<PlaybookNodeType, "type" | "label"> & { app?: string | null }
		bindings: Record<string, PlaybookBinding | unknown>
		name?: string | null
		nameCustom?: boolean
	}
}

interface NameOpts {
	/** Saved playbook and template names by id, so a sub-playbook block slugs/subtitles by its playbook. */
	playbookNames?: Record<string, string>
}

/** Whether `v` is a valid block name (the backend's `is_block_name`: a trailing newline never passes). */
export function isBlockName(v: unknown): v is string {
	return typeof v === "string" && BLOCK_NAME_RE.test(v)
}

/** The literal string an input is bound to, or "" when it is not a plain literal. */
function literalOf(bindings: Record<string, PlaybookBinding | unknown>, input: string): string {
	const raw = bindings?.[input]
	return typeof raw === "string" ? raw : ""
}

/** A block's auto-name slug (its first block is `<slug>_1`): reuses catalog.ts's `autoNameSlug`. */
export function slugFor(node: NameNode, opts?: NameOpts): string {
	const type = node.data.def.type
	const input = own(IDENTIFIER_INPUT, type)?.input
	const identifier = input ? literalOf(node.data.bindings, input) : ""
	const displayName = (type === "subplaybook" ? opts?.playbookNames?.[identifier] : undefined) ?? node.data.def.label ?? ""
	return autoNameSlug({ nodeType: type, identifier, displayName } as Pick<CatalogEntry, "nodeType" | "identifier" | "displayName">)
}

/** The smallest unused `<slug>_N` (N from 1), cut so the suffix never pushes it past the maximum. */
export function nextName(slug: string, taken: Set<string>): string {
	let n = 1
	for (;;) {
		const suffix = `_${n}`
		const candidate = slug.slice(0, BLOCK_NAME_MAX - suffix.length) + suffix // rb-allow-slice: block names cap at 50 (block_names.py)
		if (!taken.has(candidate.toLowerCase())) return candidate
		n++
	}
}

/** "" when `name` is a valid name not already `taken` (lowercase keys); else the fixed refusal. */
export function validName(name: string, taken: Set<string>): string {
	if (!BLOCK_NAME_RE.test(name)) return INVALID_BLOCK_NAME
	if (taken.has(name.toLowerCase())) return DUPLICATE_BLOCK_NAMES
	return ""
}

/**
 * `{block id: name}` for every node, deterministic and ordered by position (then id). Each node that
 * already carries a valid, not-yet-taken name keeps it; the rest are auto-named around them. Idempotent:
 * run again on nodes whose names are the applied map and the same map comes back.
 */
export function assignNames(nodes: NameNode[], opts?: NameOpts): Record<string, string> {
	const sorted = [...nodes].sort(
		(a, b) => a.position.y - b.position.y || a.position.x - b.position.x || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
	)
	const taken = new Set<string>()
	const out: Record<string, string> = {}
	// pass 1: keep each node's valid authored name, first-come by position
	for (const node of sorted) {
		const name = node.data.name
		if (isBlockName(name) && !taken.has(name.toLowerCase())) {
			out[node.id] = name
			taken.add(name.toLowerCase())
		}
	}
	// pass 2: auto-name the rest around the names already taken
	for (const node of sorted) {
		if (out[node.id]) continue
		const name = nextName(slugFor(node, opts), taken)
		out[node.id] = name
		taken.add(name.toLowerCase())
	}
	return out
}

// --- the auto-name lifecycle (D09), the pure core useBuilder delegates to ------------------------------
// A block carries an auto name that follows its chosen action/artifact until the analyst renames it by hand
// (`nameCustom`), after which the name is pinned. The engine never runs on names — bindings, edges, taint and
// approvals name blocks by id — so every function here only ever reads/writes `data.name`/`data.nameCustom`
// and a rename breaks no binding. Kept pure (an array of nodes, never Vue refs) so the lifecycle is testable
// without mounting the builder.

/** The names already used, lowercased, excluding one block (so its own name never blocks its own rename). */
export function namesTaken(nodes: NameNode[], exceptId?: string): Set<string> {
	const taken = new Set<string>()
	for (const n of nodes) {
		if (n.id === exceptId) continue
		if (isBlockName(n.data.name)) taken.add((n.data.name as string).toLowerCase())
	}
	return taken
}

/** A fresh, unique auto name for a block from its slug and the names already taken by the others. */
export function autoNameFor(node: NameNode, nodes: NameNode[], opts?: NameOpts): string {
	return nextName(slugFor(node, opts), namesTaken(nodes, node.id))
}

/** Re-slug a block's auto name after its action/artifact/playbook/shell changed — unless renamed by hand. */
export function reslugAutoName(node: NameNode, nodes: NameNode[], opts?: NameOpts): void {
	if (!node.data.nameCustom) node.data.name = autoNameFor(node, nodes, opts)
}

/**
 * Rename a block by hand, only when valid and free; pins it (`nameCustom`) so it stops following the action.
 * Returns whether the name was applied.
 */
export function renameBlock(node: NameNode, value: string, nodes: NameNode[]): boolean {
	if (validName(value, namesTaken(nodes, node.id)) !== "") return false
	node.data.name = value
	node.data.nameCustom = true
	return true
}

/** Drop a hand-picked name and go back to following the action (the auto name). */
export function clearCustomName(node: NameNode, nodes: NameNode[], opts?: NameOpts): void {
	node.data.nameCustom = false
	reslugAutoName(node, nodes, opts)
}

/**
 * A name from unvalidated data (a saved playbook's graph): every other character becomes `_`, cut to the
 * maximum, `null` when nothing is left (mirrors block_names.py clean_block_name).
 */
export function cleanBlockName(value: unknown): string | null {
	if (typeof value !== "string") return null
	const cleaned = value.trim().replace(/\W/g, "_").slice(0, BLOCK_NAME_MAX) // rb-allow-slice: block names cap at 50 (block_names.py)
	return cleaned || null
}

/** Notes from unvalidated data: text cut to the maximum, anything else `undefined` (clean_block_notes). */
export function cleanBlockNotes(value: unknown): string | undefined {
	return typeof value === "string" ? value.slice(0, BLOCK_NOTES_MAX) : undefined // rb-allow-slice: notes cap at 500 (block_names.py)
}

/**
 * On load, a block's name is "custom" only when its authored name survived re-numbering (a repaired or
 * filled name reads as auto, so it keeps following the action).
 */
export function nameCustomOnLoad(authored: string | null, assigned: string): boolean {
	return authored != null && authored === assigned
}

/** A block's card subtitle: the app it belongs to, and the action/artifact/playbook/shell it runs. */
export function blockSubtitle(
	def: Pick<PlaybookNodeType, "type" | "label"> & { app?: string | null },
	bindings: Record<string, PlaybookBinding | unknown>,
	opts?: NameOpts
): { app: string; action: string } {
	const app = appLabelOf(def)
	const type = def.type
	let action = def.label
	if (type === "copilot_action") action = actionDisplayName(literalOf(bindings, "action_name")) || def.label
	else if (type === "velociraptor_command") action = own(RESPOND_NAMES, literalOf(bindings, "shell")) || def.label
	else if (type === "velociraptor_quarantine") action = own(RESPOND_NAMES, literalOf(bindings, "action")) || def.label
	else if (type === "subplaybook") action = opts?.playbookNames?.[literalOf(bindings, "playbook")] || def.label
	else if (type === "velociraptor_collect") action = literalOf(bindings, "artifact_name") || def.label
	return { app, action }
}

/** An untrusted input row for the approval card: the input and the source block it came from, by name. */
export interface UntrustedSourceRow {
	input: string
	source: string
	blockType?: string
}

/**
 * The approval card's untrusted inputs: the backend's `untrusted_sources` ({input: {block_id, block_name,
 * block_type}}) when present — the block_name is the source, falling back to the names table then the id —
 * else the legacy `untrusted_inputs` ({input: id}) mapped through the names table.
 */
export function untrustedSourceRows(
	data: Record<string, unknown> | null | undefined,
	names: Record<string, string>
): UntrustedSourceRow[] {
	if (!data || typeof data !== "object") return []
	const sources = (data as { untrusted_sources?: unknown }).untrusted_sources
	if (sources && typeof sources === "object") {
		return Object.entries(sources as Record<string, unknown>).map(([input, raw]) => {
			const src = (raw && typeof raw === "object" ? raw : {}) as { block_id?: unknown; block_name?: unknown; block_type?: unknown }
			const blockId = typeof src.block_id === "string" ? src.block_id : ""
			const blockName = typeof src.block_name === "string" && src.block_name ? src.block_name : undefined
			const row: UntrustedSourceRow = { input, source: blockName ?? own(names, blockId) ?? blockId }
			if (typeof src.block_type === "string" && src.block_type) row.blockType = src.block_type
			return row
		})
	}
	const legacy = (data as { untrusted_inputs?: unknown }).untrusted_inputs
	if (legacy && typeof legacy === "object") {
		return Object.entries(legacy as Record<string, unknown>).map(([input, id]) => ({
			input,
			source: own(names, String(id)) ?? String(id)
		}))
	}
	return []
}
