// Data-safety chains for the block config panel (D15), mirroring backend domain/taint.py
// compute_output_taint. A block's output is **untrusted** when it carries fetched or endpoint-reported
// data, **trusted** when it is made only from analyst-typed values, and **propagate** when it passes its
// inputs' taint through (format/merge/filter/extract/decision/prompt). The walk is **path-aware**: a NodeRef
// that reads a propagate block's trusted path (decision.result, prompt.answer) does not carry its taint; a
// whole-output ref never is trusted. An input bound to an untrusted source is what the Configure tab warns
// about (for a free-text command surface) and what the Advanced tab's data-safety chains list. It **fails
// closed**, exactly like the backend: a block whose taint the backend did not send and whose type is in no
// interim set propagates rather than reads as trusted. Pure: no Vue, no I/O.
import type { LeafType } from "./resolvePath"
import type { PlaybookBinding, PlaybookNodeInputDef, PlaybookNodeType, PlaybookOutputField } from "@/types/playbooks.d"
import { REFUSES_UNTRUSTED_INPUTS, REFUSES_UNTRUSTED_PREFIXES } from "./actionDoc"
import { own, taintOf } from "./blockView"
import { BLOCK_ERROR, BLOCK_STATUS, blockStatusOf, hasEnded } from "./failurePaths"
import { matchesIndicator, valueType } from "./resolvePath"
import { SHUFFLE_ACTION_TYPE, SHUFFLE_WORKFLOW_TYPE } from "./shuffle"
import { isDatastoreIdInput, REFUSES_UNTRUSTED_DATASTORE } from "./shuffleDatastore"
import { isFileIdInput, REFUSES_UNTRUSTED_FILE } from "./shuffleFiles"
import { isDatastoreForeachType, isShuffleForeachType } from "./shuffleForeach"

// valueType / matchesIndicator live in resolvePath.ts (the pure engine port) and are re-exported here so
// the datapath picker has one import for everything it reads about a datapath.
export { matchesIndicator, valueType }

/** The minimal node shape these functions read (a FlowNode / BuilderNode satisfies it). */
export interface GraphNodeLike {
	id: string
	data: {
		def: Pick<PlaybookNodeType, "type" | "inputs"> & {
			taint?: string
			trusted_paths?: readonly string[]
			/** RB-17: the server's per-value prefix that refuses fetched data (absent: an older backend, the mirror decides). */
			refuses_untrusted_prefix?: string | null
			/** RB-17: whether a destination `arg.<input>` (the chosen action's `destination_inputs`) refuses fetched data. */
			refuses_untrusted_destinations?: boolean
		}
		bindings: Record<string, PlaybookBinding>
		foreach?: { node: string; path?: string } | null
	}
}

type NodeDef = GraphNodeLike["data"]["def"]

/** One hop of a data-safety chain: a node by id, its display name and its block type. */
export interface ChainRef {
	id: string
	name: string
	type: string
}

/** One input of a node whose bound source resolves to untrusted data. */
export interface TaintRow {
	input: string
	/** The untrusted origin at the end of the chain. */
	origin: ChainRef
	/** The path from the directly-bound node down to the origin (origin is the last entry). */
	chain: ChainRef[]
}

/** The taint class of a block: trusted | untrusted | propagate. Fails CLOSED (propagate), as the backend does. */
function taintClass(def: NodeDef): "untrusted" | "propagate" | "trusted" {
	const t = taintOf(def)
	if (t === "untrusted") return "untrusted"
	if (t === "propagate") return "propagate"
	if (t === "trusted") return "trusted"
	// "other": the backend sent no `taint` and the block isn't in blockView's untrusted set (an older backend;
	// R08 always sends one). The backend's _taint_class returns "propagate" for such a node ("Nothing is
	// trusted by default (fail closed)"), so match it rather than reading an unknown block as trusted.
	return "propagate"
}

/** The trusted datapaths of a block (sent by /node-types): reading one of them clears a propagate block's taint. */
function trustedPathsOf(def: NodeDef): readonly string[] {
	return def.trusted_paths ?? []
}

/**
 * Whether reading `path` of a source block whose body is `srcBodyUntrusted` yields untrusted data — mirrors
 * backend `_src_untrusted_on_path`. An `untrusted` block is always untrusted; a `trusted` one never is; a
 * `propagate` block is clean on a *named* trusted path (a whole-output ref — empty/absent path — is never
 * trusted), else it carries its body.
 *
 * CF-7: a NodeRef read of one of the server's `block_trusted_paths` (`block_status`: how any block ended, from a
 * fixed set the engine produces) is trusted whatever the block; `block_error` falls through and keeps the block's
 * own taint. A for-each list (`asList`) is read from the block's own data, never those paths, so it never is.
 * `blockTrusted` defaults to none (fail closed: an older backend, or a caller that has not loaded them).
 */
function srcUntrustedOnPath(
	srcDef: NodeDef,
	path: string | null | undefined,
	srcBodyUntrusted: boolean,
	blockTrusted: readonly string[] = [],
	asList = false
): boolean {
	if (!asList && path && blockTrusted.includes(path)) return false
	const cls = taintClass(srcDef)
	if (cls === "untrusted") return true
	if (cls !== "propagate") return false // "trusted"
	if (path && trustedPathsOf(srcDef).includes(path)) return false
	return srcBodyUntrusted
}

function nodeRefOf(binding: PlaybookBinding | undefined): string | null {
	if (binding && typeof binding === "object" && "node" in binding) return String((binding as { node: string }).node)
	return null
}

function nodeRefPathOf(binding: PlaybookBinding | undefined): string | null {
	if (binding && typeof binding === "object" && "path" in binding) {
		const p = (binding as { path?: string | null }).path
		return p == null ? null : String(p)
	}
	return null
}

function isItemRef(binding: PlaybookBinding | undefined): boolean {
	return !!(binding && typeof binding === "object" && "item" in binding)
}

function foreachSource(node: GraphNodeLike): string | null {
	return node.data.foreach?.node ?? null
}

function foreachPath(node: GraphNodeLike): string | null {
	const p = node.data.foreach?.path
	return p == null ? null : String(p)
}

/**
 * Each node id → whether its output body is untrusted, propagating along NodeRef inputs and a for-each source,
 * **path-aware**: a NodeRef reading a source's trusted path (decision.result) does not carry its taint. A
 * missing reference carries nothing; a data cycle resolves to untrusted (fail safe). Mirrors
 * domain/taint.py compute_output_taint. `blockTrusted`: the server's `block_trusted_paths` (CF-7).
 */
export function computeTaint(nodes: readonly GraphNodeLike[], blockTrusted: readonly string[] = []): Record<string, boolean> {
	const byId = new Map(nodes.map(n => [n.id, n]))
	const taint: Record<string, boolean> = {}
	const resolving = new Set<string>()

	function resolve(nid: string): boolean {
		if (Object.hasOwn(taint, nid)) return taint[nid]
		if (resolving.has(nid)) return true // a data cycle — fail safe
		const node = byId.get(nid)
		if (!node) return false // a reference to a node that isn't here — nothing to carry
		resolving.add(nid)
		const cls = taintClass(node.data.def)
		let result = false
		if (cls === "untrusted") {
			result = true
		} else if (cls === "propagate") {
			for (const binding of Object.values(node.data.bindings || {})) {
				const ref = nodeRefOf(binding)
				if (ref) {
					const src = byId.get(ref)
					if (src && srcUntrustedOnPath(src.data.def, nodeRefPathOf(binding), resolve(ref), blockTrusted)) {
						result = true
						break
					}
				}
				if (isItemRef(binding)) {
					const srcId = foreachSource(node)
					const src = srcId ? byId.get(srcId) : undefined
					if (src && srcUntrustedOnPath(src.data.def, foreachPath(node), resolve(src.id), blockTrusted, true)) {
						result = true
						break
					}
				}
			}
		}
		resolving.delete(nid)
		taint[nid] = result
		return result
	}

	for (const nid of byId.keys()) resolve(nid)
	return taint
}

function refOf(node: GraphNodeLike, labelOf: (id: string) => string | undefined): ChainRef {
	return { id: node.id, name: labelOf(node.id) ?? node.id, type: node.data.def.type }
}

/** The chain from a directly-bound untrusted node down to the untrusted origin (origin is last), path-aware. */
function buildChain(
	startId: string,
	byId: Map<string, GraphNodeLike>,
	taint: Record<string, boolean>,
	labelOf: (id: string) => string | undefined,
	blockTrusted: readonly string[] = []
): ChainRef[] {
	const chain: ChainRef[] = []
	const visited = new Set<string>()
	let id: string | null = startId
	while (id) {
		const node = byId.get(id)
		if (!node || visited.has(id)) break
		visited.add(id)
		chain.push(refOf(node, labelOf))
		if (taintClass(node.data.def) === "untrusted") break // the origin
		// a propagate node: follow the first input whose source resolves to untrusted on its path
		let next: string | null = null
		for (const binding of Object.values(node.data.bindings || {})) {
			const ref = nodeRefOf(binding)
			if (ref) {
				const src = byId.get(ref)
				if (src && srcUntrustedOnPath(src.data.def, nodeRefPathOf(binding), !!taint[ref], blockTrusted)) {
					next = ref
					break
				}
			}
			if (isItemRef(binding)) {
				const srcId = foreachSource(node)
				const src = srcId ? byId.get(srcId) : undefined
				if (src && srcUntrustedOnPath(src.data.def, foreachPath(node), !!taint[src.id], blockTrusted, true)) {
					next = src.id
					break
				}
			}
		}
		id = next
	}
	return chain
}

/** Whether a single binding of `node` resolves to untrusted data, path-aware (the direct check taintChain uses). */
function bindingUntrusted(
	node: GraphNodeLike,
	binding: PlaybookBinding | undefined,
	byId: Map<string, GraphNodeLike>,
	taint: Record<string, boolean>,
	blockTrusted: readonly string[] = []
): { directId: string; untrusted: boolean } | null {
	let directId = nodeRefOf(binding)
	let path = nodeRefPathOf(binding)
	let asList = false
	if (!directId && isItemRef(binding)) {
		directId = foreachSource(node)
		path = foreachPath(node)
		asList = true
	}
	if (!directId) return null
	const src = byId.get(directId)
	if (!src) return null
	return { directId, untrusted: srcUntrustedOnPath(src.data.def, path, !!taint[directId], blockTrusted, asList) }
}

/**
 * The node's inputs whose bound source resolves to untrusted data, each with the chain to its origin.
 * Only NodeRef and ItemRef bindings can be untrusted; literals, entities and a propagate block's trusted
 * path are trusted (CF-7: so is a block's `block_status`, one of `blockTrusted`).
 */
export function taintChain(
	node: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	labelOf: (id: string) => string | undefined,
	blockTrusted: readonly string[] = []
): TaintRow[] {
	const byId = new Map(nodes.map(n => [n.id, n]))
	const taint = computeTaint(nodes, blockTrusted)
	const rows: TaintRow[] = []
	for (const [input, binding] of Object.entries(node.data.bindings || {})) {
		const resolved = bindingUntrusted(node, binding, byId, taint, blockTrusted)
		if (!resolved || !resolved.untrusted) continue // trusted (or a trusted path) raises no warning
		const chain = buildChain(resolved.directId, byId, taint, labelOf, blockTrusted)
		if (!chain.length) continue
		rows.push({ input, origin: chain[chain.length - 1], chain })
	}
	return rows
}

/**
 * Whether the engine refuses this input bound to untrusted data as a free-text command surface (RB-17D: the server's
 * `refuses_untrusted_kind === "command"` when sent, else its `refuses_untrusted`, else the mirror).
 */
function inputRefuses(nodeType: string, inp: PlaybookNodeInputDef): boolean {
	if (inp.refuses_untrusted_kind !== undefined) return inp.refuses_untrusted_kind === "command"
	if (typeof inp.refuses_untrusted === "boolean") return inp.refuses_untrusted
	return (own(REFUSES_UNTRUSTED_INPUTS, nodeType) ?? []).includes(inp.name)
}

/** RB-17D: whether the server sent `refuses_untrusted_kind` on this block type's inputs (else the mirrors decide). */
function serverKinds(def: NodeDef): boolean {
	return (def.inputs || []).some(inp => inp.refuses_untrusted_kind !== undefined)
}

/** RB-17D: the inputs the server marks with this refusal kind. */
function inputsOfKind(def: NodeDef, kind: "datastore_id" | "file_id"): Set<string> {
	return new Set((def.inputs || []).filter(inp => inp.refuses_untrusted_kind === kind).map(inp => inp.name))
}

/**
 * The subset of `taintChain` for inputs the engine actually refuses when bound to untrusted data — the
 * change block's Configure-tab warning. (The Advanced tab lists every chain through `taintChain`.)
 */
export function refusedUntrusted(
	node: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	labelOf: (id: string) => string | undefined,
	blockTrusted: readonly string[] = []
): TaintRow[] {
	const refusing = new Set((node.data.def.inputs || []).filter(inp => inputRefuses(node.data.def.type, inp)).map(inp => inp.name))
	// SH2: a Shuffle change block's per-value `arg.<input>` bindings are command surfaces too (no declared input). RB-17D:
	// the server's prefix when sent (null: none), else the mirror
	const def = node.data.def
	const prefix = def.refuses_untrusted_prefix !== undefined ? def.refuses_untrusted_prefix : own(REFUSES_UNTRUSTED_PREFIXES, def.type)
	return taintChain(node, nodes, labelOf, blockTrusted).filter(r => refusing.has(r.input) || (!!prefix && r.input.startsWith(prefix)))
}

/**
 * SB-5: the subset of `taintChain` for a Shuffle datastore block's key and category (REFUSES_UNTRUSTED_DATASTORE): the
 * engine refuses fetched data there whatever the block's risk (a read, a write or a delete), since it would choose which
 * entry is read, written or deleted. [] for any other block. The command-input warning (`refusedUntrusted`) never lists
 * these.
 */
export function refusedDatastore(
	node: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	labelOf: (id: string) => string | undefined,
	blockTrusted: readonly string[] = []
): TaintRow[] {
	const def = node.data.def
	// RB-17D: the server's kinds when sent, else the mirror
	if (serverKinds(def)) {
		const names = inputsOfKind(def, "datastore_id")
		return names.size ? taintChain(node, nodes, labelOf, blockTrusted).filter(r => names.has(r.input)) : []
	}
	const type = def.type
	if (!Object.hasOwn(REFUSES_UNTRUSTED_DATASTORE, type)) return []
	return taintChain(node, nodes, labelOf, blockTrusted).filter(r => isDatastoreIdInput(type, r.input))
}

// interim: mirrors domain/taint.py FILE_ID_SHUFFLE_SOURCES (= domain/shuffle.py SHUFFLE_TYPES: the Shuffle action and
// workflow-run blocks of every risk; not the datastore, recent-runs or file blocks, nor the legacy generic workflow type)
export const FILE_ID_SHUFFLE_SOURCES: ReadonlySet<string> = new Set([...Object.values(SHUFFLE_ACTION_TYPE), ...Object.values(SHUFFLE_WORKFLOW_TYPE)])

/**
 * SB-26B: whether `source`'s own output may give `reader`'s Shuffle file id (the binding's shape aside): the reader has
 * no for-each, the source is a Shuffle action or workflow-run block (FILE_ID_SHUFFLE_SOURCES) with no for-each, and no
 * fetched data reaches the source's own inputs (else fetched data would launder through it). Mirrors
 * domain/taint.py file_id_source; the server's issues stay authoritative.
 */
export function shuffleFileSourceOk(
	reader: GraphNodeLike,
	source: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	blockTrusted: readonly string[] = []
): boolean {
	if (reader.data.foreach || source.id === reader.id) return false
	if (!FILE_ID_SHUFFLE_SOURCES.has(source.data.def.type) || source.data.foreach) return false
	return taintChain(source, nodes, () => undefined, blockTrusted).length === 0
}

/** SB-26B: why a Shuffle block the file id is bound straight to still can't give it (domain/taint.py file_id_shuffle_refusal). */
export interface ShuffleFileRefusal {
	/** "fed": fetched data reaches the Shuffle block's own inputs; "looped": it, or the file read, runs once per item. */
	kind: "fed" | "looped"
	/** Where the fetched data began ("fed" only). */
	origin?: ChainRef
}

/**
 * SB-26B: when `source` is a Shuffle action or workflow-run block (FILE_ID_SHUFFLE_SOURCES) other than `reader` that
 * `shuffleFileSourceOk` still refuses, why; else null (another kind of block, or an allowed one). "fed" names where the
 * fetched data reaching the Shuffle block's inputs began (its first such input by name, as the server picks it), else
 * "looped". Mirrors domain/taint.py file_id_shuffle_refusal; the server's issues stay authoritative. Pure.
 */
export function shuffleFileSourceRefusal(
	reader: GraphNodeLike,
	source: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	labelOf: (id: string) => string | undefined = () => undefined,
	blockTrusted: readonly string[] = []
): ShuffleFileRefusal | null {
	if (source.id === reader.id || !FILE_ID_SHUFFLE_SOURCES.has(source.data.def.type)) return null
	if (shuffleFileSourceOk(reader, source, nodes, blockTrusted)) return null
	const fed = [...taintChain(source, nodes, labelOf, blockTrusted)].sort((a, b) => (a.input < b.input ? -1 : a.input > b.input ? 1 : 0))
	const first = fed[0]
	return first ? { kind: "fed", origin: first.origin } : { kind: "looped" }
}

/** The inputs of a block type the engine refuses fetched data in as a Shuffle file id (the server's kinds, else the mirror). */
function fileIdInputNames(def: NodeDef): string[] {
	if (serverKinds(def)) return [...inputsOfKind(def, "file_id")]
	return Object.hasOwn(REFUSES_UNTRUSTED_FILE, def.type) ? [...REFUSES_UNTRUSTED_FILE[def.type]] : []
}

/** The block `node`'s `input` is bound straight to (a NodeRef, not of `block_error`), when it is a file id input; else null. */
function directFileIdSource(node: GraphNodeLike, input: string, nodes: readonly GraphNodeLike[]): GraphNodeLike | null {
	if (!isFileIdInput(node.data.def.type, input)) return null
	const bindings = node.data.bindings || {}
	const binding = Object.hasOwn(bindings, input) ? bindings[input] : undefined
	if (isItemRef(binding)) return null
	const ref = nodeRefOf(binding)
	if (!ref || nodeRefPathOf(binding) === BLOCK_ERROR) return null
	return nodes.find(n => n.id === ref) ?? null
}

/**
 * SB-26B: the id of the Shuffle block whose own output gives `node`'s file id `input`, when that is the one fetched
 * source the engine takes; else null (a typed id, or any other source, which the engine refuses). The binding must be a
 * NodeRef (never the current item or a run input), not of `block_error`, to a block `shuffleFileSourceOk` accepts. A
 * Sub-playbook block's output is `fileIdFromSubplaybook`'s: the builder sees it unexpanded, so the server decides. Pure.
 */
export function fileIdShuffleSource(
	node: GraphNodeLike,
	input: string,
	nodes: readonly GraphNodeLike[],
	blockTrusted: readonly string[] = []
): string | null {
	const source = directFileIdSource(node, input, nodes)
	if (!source) return null
	return shuffleFileSourceOk(node, source, nodes, blockTrusted) ? source.id : null
}

/**
 * SB-26B: whether `node`'s file id `input` is bound straight to a Sub-playbook block's output. The server judges the
 * expanded graph (allowed only when that output block is itself a Shuffle block fed nothing fetched), which the builder
 * doesn't see: it shows no refusal of its own there and leaves the decision to /validate's issues. Pure.
 */
export function fileIdFromSubplaybook(node: GraphNodeLike, input: string, nodes: readonly GraphNodeLike[]): boolean {
	const source = directFileIdSource(node, input, nodes)
	return !!source && source.data.def.type === "subplaybook"
}

/** SB-26B: one file id input bound straight to a Shuffle block that can't give it (`refusedFileShuffleSources`). */
export interface FileShuffleRefusalRow extends ShuffleFileRefusal {
	input: string
	/** The Shuffle block the input is bound to. */
	shuffle: ChainRef
}

/**
 * SB-26B: the file id inputs of `node` bound straight to a Shuffle block that still can't give the id, with why. These
 * rows are left out of `refusedFileId` (whose text says a Shuffle block's output is allowed) and get their own warning.
 */
export function refusedFileShuffleSources(
	node: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	labelOf: (id: string) => string | undefined,
	blockTrusted: readonly string[] = []
): FileShuffleRefusalRow[] {
	const rows: FileShuffleRefusalRow[] = []
	// only an input whose binding carries fetched data is refused at all (a block's `block_status` is trusted)
	const untrusted = new Set(taintChain(node, nodes, labelOf, blockTrusted).map(r => r.input))
	for (const input of fileIdInputNames(node.data.def)) {
		const source = untrusted.has(input) ? directFileIdSource(node, input, nodes) : null
		if (!source) continue
		const why = shuffleFileSourceRefusal(node, source, nodes, labelOf, blockTrusted)
		if (why) rows.push({ input, shuffle: refOf(source, labelOf), ...why })
	}
	return rows
}

/**
 * SB-26: the subset of `taintChain` for "Read a Shuffle file"'s file id (REFUSES_UNTRUSTED_FILE): the engine refuses
 * fetched data there whatever the block's risk, since it would choose which file is read (Shuffle doesn't scope a file
 * id to an organization). SB-26B: an id bound straight to a Shuffle block (allowed, or `refusedFileShuffleSources`) or
 * to a Sub-playbook block (`fileIdFromSubplaybook`) is left out here. [] for any other block. The command-input warning
 * (`refusedUntrusted`) never lists it.
 */
export function refusedFileId(
	node: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	labelOf: (id: string) => string | undefined,
	blockTrusted: readonly string[] = []
): TaintRow[] {
	// SB-26B: left out here: an allowed Shuffle source, a Sub-playbook block's output (the server decides) and a Shuffle
	// block that can't give the id (`refusedFileShuffleSources`, its own warning, saying why)
	const excluded = (input: string) => {
		const source = directFileIdSource(node, input, nodes)
		if (!source) return false
		return source.data.def.type === "subplaybook" || FILE_ID_SHUFFLE_SOURCES.has(source.data.def.type)
	}
	const names = new Set(fileIdInputNames(node.data.def))
	return names.size ? taintChain(node, nodes, labelOf, blockTrusted).filter(r => names.has(r.input) && !excluded(r.input)) : []
}

/**
 * RB-17D: why fetched data may not choose where a read or write Shuffle request goes (domain/taint.py, the comment on
 * COMMAND_FREE_TEXT_ARG_RULE). Said before the engine's own refusal text.
 */
export const DESTINATION_UNTRUSTED_WHY =
	"This argument says where the request goes or who receives it: fetched data here would let whoever wrote it pick the destination of the customer's Shuffle runner."

/** RB-17D: the engine's own refusal of an inline block's free-text input (services/executor.py), verbatim. */
export function destinationRefusalText(input: string): string {
	return `Refused for safety: untrusted data from an upstream block reaches this block's free-text input (${input}). Bind it to a literal or an alert entity, not to fetched data (intel, events, comments, collections).`
}

/**
 * RB-17D: the subset of `taintChain` on a read or write Shuffle block's `arg.<name>` for each name in the chosen action's
 * `destination_inputs` (where a request goes or who receives it): the run refuses fetched data there. [] unless the
 * block type says it judges destinations (`refuses_untrusted_destinations`) and the action names some.
 */
export function refusedDestination(
	node: GraphNodeLike,
	nodes: readonly GraphNodeLike[],
	labelOf: (id: string) => string | undefined,
	blockTrusted: readonly string[] = [],
	destinationInputs: readonly string[] = []
): TaintRow[] {
	if (node.data.def.refuses_untrusted_destinations !== true || !destinationInputs.length) return []
	const names = new Set(destinationInputs.filter(n => typeof n === "string" && n).map(n => `arg.${n}`))
	if (!names.size) return []
	return taintChain(node, nodes, labelOf, blockTrusted).filter(r => names.has(r.input))
}

// --- D16: the datapath picker's level-1 sources (which upstream blocks may be read, in rank order) and its
// level-2 fields (declared outputs merged with paths discovered over the block's last-run data). Pure, like
// the rest of this file: no Vue, no I/O. An edge carries source → target, so the picker reads them.
export interface GraphEdgeLike {
	source: string
	target: string
}

function isObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

/**
 * Each node id → the set of node ids it must run AFTER (its dependencies), mirroring executor
 * `_dependency_map`: a NodeRef binding's source, a for-each source, AND every incoming edge's source. The
 * edges matter: a flow edge creates a dependency the data bindings alone do not, so a block downstream of
 * `thisNode` only by an edge must still be refused as a source (it would close a cycle).
 */
function dependencyMap(nodes: readonly GraphNodeLike[], edges: readonly GraphEdgeLike[]): Map<string, Set<string>> {
	const byId = new Set(nodes.map(n => n.id))
	const deps = new Map<string, Set<string>>(nodes.map(n => [n.id, new Set<string>()]))
	for (const n of nodes) {
		for (const binding of Object.values(n.data.bindings || {})) {
			const ref = nodeRefOf(binding)
			if (ref && byId.has(ref) && ref !== n.id) deps.get(n.id)?.add(ref)
		}
		const f = foreachSource(n)
		if (f && byId.has(f) && f !== n.id) deps.get(n.id)?.add(f)
	}
	for (const e of edges || []) {
		if (deps.has(e.target) && byId.has(e.source) && e.source !== e.target) deps.get(e.target)?.add(e.source)
	}
	return deps
}

/**
 * The transitive set of nodes `nodeId` runs after — its ancestors in the dependency DAG. A candidate source
 * whose ancestor set contains `thisNode` cannot be picked: binding `thisNode` to it would make each run after
 * the other (a data cycle the engine settles as "Circular or unresolvable node dependency"). Cycle-safe.
 */
export function ancestorsOf(nodeId: string, nodes: readonly GraphNodeLike[], edges: readonly GraphEdgeLike[] = []): Set<string> {
	const deps = dependencyMap(nodes, edges)
	const out = new Set<string>()
	const stack = [...(deps.get(nodeId) ?? [])]
	while (stack.length) {
		const id = stack.pop() as string
		if (id === nodeId || out.has(id)) continue
		out.add(id)
		for (const d of deps.get(id) ?? []) {
			if (!out.has(d)) stack.push(d)
		}
	}
	out.delete(nodeId)
	return out
}

/**
 * D36: the transitive set of nodes that run AFTER `nodeId` — its descendants in the dependency DAG (a NodeRef,
 * a for-each or a flow edge pointing at it, and so on downstream). A binding picker must never offer one of them
 * as a source: binding `nodeId` to its own descendant closes a cycle. Cycle-safe; `nodeId` itself is excluded.
 */
export function descendantsOf(nodeId: string, nodes: readonly GraphNodeLike[], edges: readonly GraphEdgeLike[] = []): Set<string> {
	const deps = dependencyMap(nodes, edges)
	// Invert: each node → the nodes that depend on it.
	const users = new Map<string, string[]>()
	for (const [id, ds] of deps) {
		for (const d of ds) {
			const list = users.get(d)
			if (list) list.push(id)
			else users.set(d, [id])
		}
	}
	const out = new Set<string>()
	const stack = [...(users.get(nodeId) ?? [])]
	while (stack.length) {
		const id = stack.pop() as string
		if (id === nodeId || out.has(id)) continue
		out.add(id)
		for (const u of users.get(id) ?? []) {
			if (!out.has(u)) stack.push(u)
		}
	}
	out.delete(nodeId)
	return out
}

/** Each node's rank = the longest dependency path to it (a source is before what reads it). Cycle-safe. */
export function rankOf(nodes: readonly GraphNodeLike[], edges: readonly GraphEdgeLike[] = []): Map<string, number> {
	const deps = dependencyMap(nodes, edges)
	const rank = new Map<string, number>()
	const resolving = new Set<string>()
	function r(id: string): number {
		const seen = rank.get(id)
		if (seen !== undefined) return seen
		if (resolving.has(id)) return 0 // a cycle: break it at 0
		resolving.add(id)
		let max = -1
		for (const d of deps.get(id) ?? []) max = Math.max(max, r(d))
		resolving.delete(id)
		const v = max + 1
		rank.set(id, v)
		return v
	}
	for (const id of deps.keys()) r(id)
	return rank
}

/**
 * PB-11: the server's NodeRef path grammar (backend/app/playbooks/domain/validate.py `_NODEREF_PATH`, pinned by
 * sourceRules-drift-pb11.spec.ts): dotted keys of letters, digits, "_", "-" and "." only. A path outside it is refused
 * (invalid_noderef_path) at Validate, Dry run and Launch.
 */
export const ADDRESSABLE_PATH = /^[\w.-]*$/
/** PB-11: one key a path can name: the grammar's characters, never a "." (the engine splits a path on its dots). */
export const ADDRESSABLE_KEY = /^[\w-]+$/
/** PB-11: why a discovered key can't be picked (shown under it in the datapath picker). */
export const UNADDRESSABLE_NOTE =
	`The engine reads a path made of letters, digits, "_" and "-" separated by ".", so it can't reach a key with any other character (a ".", a space, "@", ":" or a bracket)`
/** PB-11: under a custom path the server would refuse. */
export const CUSTOM_PATH_GRAMMAR_NOTE = `A path may hold only letters, digits, "_", "-" and "." (fields separated by ".", e.g. results.0.ip)`

/** A datapath discovered by walking a block's last-run data: a scalar, or a list (never its indices). */
export interface DiscoveredLeaf {
	path: string
	type: LeafType
	value: unknown
	isList?: boolean
	count?: number
	itemFields?: string[]
	/**
	 * A key the path grammar can't name (PB-11: any character outside `ADDRESSABLE_KEY`, a "." included, which the engine
	 * splits a path on: executor `_path_into`).
	 */
	unaddressable?: boolean
}

function itemFieldsOf(arr: readonly unknown[]): string[] {
	const first = arr.find(x => isObject(x))
	// A key with "." can't be reached as `<list>.<n>.<key>` (the engine splits a path on "."), and PB-11: nor can any key
	// outside the path grammar (a space, "@", ":"...), which the server refuses. Drop them: each would build an
	// unusable "First item's <field>" path. Declared item_fields already fit.
	return first ? Object.keys(first).filter(k => ADDRESSABLE_KEY.test(k)) : []
}

/**
 * Walk a block's last-run data into leaf datapaths: a scalar leaf at each scalar, one list leaf at each array
 * (its item fields, never its indices), and a key outside the path grammar (a dotted one included) flagged
 * `unaddressable` without recursing (the engine can't reach `a.b` inside `{"a.b": …}`). A non-object top level yields nothing. Bounded by depth and
 * a leaf cap so a huge result never floods the picker.
 */
export function discoverPaths(data: unknown, opts: { maxDepth?: number; maxPaths?: number } = {}): DiscoveredLeaf[] {
	const maxDepth = opts.maxDepth ?? 6
	const maxPaths = opts.maxPaths ?? 400
	const out: DiscoveredLeaf[] = []
	function walk(node: Record<string, unknown>, prefix: string, depth: number): void {
		for (const [key, value] of Object.entries(node)) {
			if (out.length >= maxPaths) return
			const path = prefix ? `${prefix}.${key}` : key
			// PB-11: any key outside the path grammar (a "." included) is flagged, never walked into
			const bad = !ADDRESSABLE_KEY.test(key)
			if (Array.isArray(value)) {
				// a list the grammar can't name offers none of its items' fields either (`<bad key>.0.<f>` is refused too)
				out.push({ path, type: "list", value, isList: true, count: value.length, itemFields: bad ? [] : itemFieldsOf(value), ...(bad ? { unaddressable: true } : {}) })
			} else if (isObject(value)) {
				if (bad || depth + 1 >= maxDepth) out.push({ path, type: "object", value, ...(bad ? { unaddressable: true } : {}) })
				else walk(value, path, depth + 1)
			} else {
				out.push({ path, type: valueType(value), value, ...(bad ? { unaddressable: true } : {}) })
			}
		}
	}
	if (isObject(data)) walk(data, "", 0)
	return out
}

/** A datapath declared by a node type's output table (D13), or its plain `output_fields` list. */
export interface DeclaredLeaf {
	path: string
	type?: LeafType
	contains?: string[]
	itemFields?: string[]
	/** RB-7D: the server's description of a for-each wrapper field (untrusted text, shown whole through mustache). */
	description?: string
}

/** The datapaths a block declares: its D13 output table, else its plain `output_fields`, else nothing. */
export function declaredOutputs(def: Pick<PlaybookNodeType, "outputs" | "output_fields">): DeclaredLeaf[] {
	if (def.outputs && def.outputs.length) {
		return def.outputs.map((o: PlaybookOutputField) => ({ path: o.path, type: o.type, contains: o.contains, itemFields: o.item_fields }))
	}
	return (def.output_fields ?? []).map(p => ({ path: p }))
}

/**
 * SB-7: the roots of the for-each wrapper only a bounded loop carries (backend FOREACH_OUTPUTS, "Shuffle blocks only"):
 * a Shuffle read block's and (SB-9) a Shuffle datastore read's or write's.
 */
const SHUFFLE_ONLY_FOREACH_ROOTS: ReadonlySet<string> = new Set(["runs", "not_sent", "item_cap"])

/**
 * RB-7: the roots of the for-each wrapper only an unbounded loop carries (backend outputs.py FOREACH_OUTPUTS, "Not on
 * Shuffle blocks"): `stopped`, which executor.py sets only when the loop is not bounded (a bounded loop says it in its
 * `runs` rows and `not_sent` instead).
 */
const NON_SHUFFLE_ONLY_FOREACH_ROOTS: ReadonlySet<string> = new Set(["stopped"])

/** The leading scope qualifier of a wrapper field's description, already applied by the filter above it. */
const WRAPPER_SCOPE_RE = /^(?:Shuffle blocks only|Not on Shuffle blocks(?: \([^)]*\))?): /

/**
 * RB-7D: a for-each wrapper field's description as the picker shows it: the server's text whole, less its scope
 * qualifier ("Shuffle blocks only: ", "Not on Shuffle blocks (…): "), which the picker already applied by offering the
 * field at all, with its first letter capitalised. Anything that isn't a string reads "".
 */
export function wrapperDescription(text: unknown): string {
	if (typeof text !== "string") return ""
	const rest = text.replace(WRAPPER_SCOPE_RE, "")
	return rest ? rest.charAt(0).toUpperCase() + rest.substring(1) : ""
}

/**
 * The datapaths a block declares where it sits on the canvas: a block run once per item (`foreach`) outputs the
 * server's for-each wrapper (node-types `foreach_outputs`: count, ok, failed, items, results; for a Shuffle read block
 * or a datastore read or write runs, not_sent and item_cap; RB-7, for any other block stopped and its fields), not
 * its own table, each with the server's description. Without the wrapper (an older backend) or a loop, its own.
 */
export function blockDeclaredOutputs(
	def: Pick<PlaybookNodeType, "type" | "outputs" | "output_fields">,
	foreach: unknown,
	foreachOutputs: readonly PlaybookOutputField[]
): DeclaredLeaf[] {
	if (!foreach || !foreachOutputs.length) return declaredOutputs(def)
	const bounded = isShuffleForeachType(def.type) || isDatastoreForeachType(def.type)
	return foreachOutputs
		.filter(o => {
			const root = o.path.split(".")[0]
			return bounded ? !NON_SHUFFLE_ONLY_FOREACH_ROOTS.has(root) : !SHUFFLE_ONLY_FOREACH_ROOTS.has(root)
		})
		.map(o => {
			const desc = wrapperDescription(o.description)
			return { path: o.path, type: o.type, contains: o.contains, itemFields: o.item_fields, ...(desc ? { description: desc } : {}) }
		})
}

/** One row of the picker's level-2 list: a datapath, declared and/or seen in the last run. */
export interface MergedLeaf {
	path: string
	type?: LeafType
	value?: unknown
	isList?: boolean
	count?: number
	itemFields?: string[]
	contains?: string[]
	/** Declared by the block's output table (D13 / output_fields). */
	declared: boolean
	/** Seen in the block's last-run data (`discoverPaths`). */
	lastRun: boolean
	unaddressable?: boolean
	/** RB-7D: the server's description of a declared for-each wrapper field (untrusted text). */
	description?: string
}

/** Union the declared datapaths with those discovered in the last run; a path in both is one row. */
export function mergeLeaves(declared: readonly DeclaredLeaf[], discovered: readonly DiscoveredLeaf[]): MergedLeaf[] {
	const byPath = new Map<string, MergedLeaf>()
	for (const d of declared) {
		// A declared `list` output IS a list before the block has run, so the picker's list affordances (whole
		// list / first item / loop) and the for-each filter work without a run. `count` stays undefined (no run).
		byPath.set(d.path, {
			path: d.path,
			type: d.type,
			contains: d.contains,
			itemFields: d.itemFields,
			isList: d.type === "list" || undefined,
			declared: true,
			lastRun: false,
			...(d.description ? { description: d.description } : {})
		})
	}
	for (const r of discovered) {
		const existing = byPath.get(r.path)
		if (existing) {
			existing.lastRun = true
			existing.value = r.value
			existing.type = existing.type ?? r.type
			if (r.isList) {
				existing.isList = true
				existing.count = r.count
				existing.itemFields = existing.itemFields ?? r.itemFields
			}
			if (r.unaddressable) existing.unaddressable = true
		} else {
			byPath.set(r.path, {
				path: r.path,
				type: r.type,
				value: r.value,
				isList: r.isList,
				count: r.count,
				itemFields: r.itemFields,
				declared: false,
				lastRun: true,
				unaddressable: r.unaddressable
			})
		}
	}
	return [...byPath.values()]
}

/**
 * CF-7: the "Block result" rows of a block in the picker, after its own fields: the server's `block_outputs`
 * (`block_status`, `block_error`), each read whole. None in for-each mode (a for-each list is never one of them) and
 * none for a Sub-playbook block (it has no single result). With the block's last result, each row shows what it read:
 * `block_status` as `outputs.block_status_of` reads the status, `block_error` the error text when it failed. Only a
 * result that has ended counts (`hasEnded`): a block still pending, running, awaiting a decision or skipped, and a dry
 * run's preview, leave the rows as declared with no value (never "skipped", which no running reader sees, nor a
 * dry run's "success").
 */
export function blockResultLeaves(
	def: Pick<PlaybookNodeType, "type">,
	blockOutputs: readonly PlaybookOutputField[],
	mode: "input" | "foreach",
	result?: { status?: string | null; data?: unknown; error?: string | null } | null
): MergedLeaf[] {
	if (mode === "foreach" || def.type === "subplaybook") return []
	return blockOutputs.map(o => {
		const ended = !!result && hasEnded(result.status, result.data)
		const leaf: MergedLeaf = { path: o.path, type: o.type, contains: o.contains, declared: true, lastRun: ended, isList: false }
		if (result && ended) {
			if (o.path === BLOCK_STATUS) leaf.value = blockStatusOf(result.status, result.data)
			else if (o.path === BLOCK_ERROR) leaf.value = result.status === "error" ? (result.error ?? "") : ""
		}
		return leaf
	})
}

/** One upstream block the picker offers as a source, with its taint, whether it would loop, and its rank. */
export interface SourceCandidate<N extends GraphNodeLike = GraphNodeLike> {
	node: N
	id: string
	/** Its output carries fetched / endpoint data (so the picker tags it "Untrusted output"). */
	untrusted: boolean
	/** Picking it would create a data cycle — it is downstream of this block (shown disabled). */
	disabled: boolean
	rank: number
}

/**
 * Every other block, as a level-1 source: untrusted from the taint walk, disabled when picking it would loop
 * (this block is among its ancestors), ranked by run order. Enabled sources come first, then by rank, then id.
 */
export function sourceCandidates<N extends GraphNodeLike>(
	thisNode: N,
	nodes: readonly N[],
	edges: readonly GraphEdgeLike[] = [],
	blockTrusted: readonly string[] = []
): SourceCandidate<N>[] {
	const taint = computeTaint(nodes, blockTrusted)
	const rank = rankOf(nodes, edges)
	const rows: SourceCandidate<N>[] = []
	for (const n of nodes) {
		if (n.id === thisNode.id) continue
		rows.push({
			node: n,
			id: n.id,
			untrusted: !!taint[n.id] || taintOf(n.data.def) === "untrusted",
			disabled: ancestorsOf(n.id, nodes, edges).has(thisNode.id),
			rank: rank.get(n.id) ?? 0
		})
	}
	return rows.sort((a, b) => Number(a.disabled) - Number(b.disabled) || a.rank - b.rank || a.id.localeCompare(b.id))
}

/** The indicator kinds the "Matching type only" filter checks for an input (from its contains / entity_type). */
const INDICATOR_ALIAS: Record<string, "ip" | "domain" | "hash" | "url" | "cve"> = {
	ip: "ip",
	ipv4: "ip",
	ipv6: "ip",
	domain: "domain",
	hostname_domain: "domain",
	hash: "hash",
	md5: "hash",
	sha1: "hash",
	sha256: "hash",
	url: "url",
	cve: "cve"
}

/** The indicator kinds for an input — from its `contains` / `entity_type`; empty hints match all five. */
export function indicatorKindsFor(input: Pick<PlaybookNodeInputDef, "contains" | "entity_type"> | null | undefined): ("ip" | "domain" | "hash" | "url" | "cve")[] {
	const kinds = new Set<"ip" | "domain" | "hash" | "url" | "cve">()
	const add = (v?: string | null) => {
		const k = v ? INDICATOR_ALIAS[v.toLowerCase()] : undefined
		if (k) kinds.add(k)
	}
	for (const c of input?.contains ?? []) add(c)
	add(input?.entity_type)
	return kinds.size ? [...kinds] : ["ip", "domain", "hash", "url", "cve"]
}
