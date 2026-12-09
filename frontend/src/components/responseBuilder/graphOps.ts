// D36: graph operations that never lose data or leave a reference dangling. Pure (no Vue, no I/O): the builder
// calls them inside its own single nodes write, so an operation stays one undo step.
import type { PlaybookBinding } from "@/types/playbooks.d"

/** The parts of a block's data these operations read and rebuild (BuilderNode's data satisfies it). */
export interface GraphOpsData {
	bindings: Record<string, PlaybookBinding>
	params?: Record<string, string>
	foreach?: { node: string; path?: string } | null
	notes?: string
}

export interface GraphOpsNode<D extends GraphOpsData = GraphOpsData> {
	id: string
	data: D
}

/** One input a removal cleared: the block's display name and the input (`for each` for the loop source). */
export interface ClearedInput {
	block: string
	input: string
}

function cloneJson<T>(v: T): T {
	return v === undefined ? v : (JSON.parse(JSON.stringify(v)) as T)
}

/**
 * What a duplicated block carries over: its bindings, params, for-each and notes, deep-cloned so editing the
 * copy never changes the source. Its name and result are NOT copied (the copy is auto-named fresh and unrun).
 */
export function duplicateBlockData<D extends GraphOpsData>(
	data: D
): Pick<GraphOpsData, "bindings" | "params" | "foreach"> & { notes?: string } {
	const out: Pick<GraphOpsData, "bindings" | "params" | "foreach"> & { notes?: string } = {
		bindings: cloneJson(data.bindings || {}),
		params: cloneJson(data.params || {}),
		foreach: data.foreach ? { ...data.foreach } : null
	}
	if (typeof data.notes === "string" && data.notes) out.notes = data.notes
	return out
}

function refNode(b: PlaybookBinding | undefined): string | null {
	return b && typeof b === "object" && "node" in b ? String((b as { node: string }).node) : null
}

function isItemRef(b: PlaybookBinding | undefined): boolean {
	return !!b && typeof b === "object" && "item" in b
}

/**
 * Remove blocks and clear every reference the survivors held to them: a NodeRef to a removed block becomes an
 * empty literal; a for-each over a removed block is dropped, and with it that block's "current item" bindings
 * (the same rule as un-setting the loop by hand). Only the survivors that referenced a removed block are rebuilt
 * as new objects (new `data`, new `bindings`); every untouched node keeps its identity. `cleared` lists each
 * cleared input as `{block, input}` for the toast: the block named by `labelOf`, the input by `inputLabelOf` (its
 * def's label; the binding key when it gives none).
 */
export function removeBlocks<N extends GraphOpsNode>(
	nodes: readonly N[],
	ids: Iterable<string>,
	labelOf: (id: string) => string,
	inputLabelOf: (node: N, key: string) => string = (_node, key) => key
): { nodes: N[]; cleared: ClearedInput[] } {
	const removed = new Set(ids)
	const cleared: ClearedInput[] = []
	const out: N[] = []
	for (const n of nodes) {
		if (removed.has(n.id)) continue
		const bindings = n.data.bindings || {}
		const loopGone = !!n.data.foreach && removed.has(n.data.foreach.node)
		const hitRefs = Object.entries(bindings).filter(([, b]) => {
			const r = refNode(b)
			return r !== null && removed.has(r)
		})
		if (!loopGone && !hitRefs.length) {
			out.push(n)
			continue
		}
		const label = labelOf(n.id)
		const next: Record<string, PlaybookBinding> = { ...bindings }
		const inputName = (k: string) => inputLabelOf(n, k) || k
		for (const [k] of hitRefs) {
			next[k] = ""
			cleared.push({ block: label, input: inputName(k) })
		}
		let foreach = n.data.foreach ?? null
		if (loopGone) {
			foreach = null
			cleared.push({ block: label, input: "for each" })
			for (const [k, b] of Object.entries(next)) {
				if (isItemRef(b)) {
					next[k] = ""
					cleared.push({ block: label, input: inputName(k) })
				}
			}
		}
		out.push({ ...n, data: { ...n.data, bindings: next, foreach } })
	}
	return { nodes: out, cleared }
}

/** The removal toast: how many blocks, and every input to bind again (whole, nothing cut). Empty when none. */
export function clearedToast(removedCount: number, cleared: readonly ClearedInput[]): string {
	if (!cleared.length) return ""
	const blocks = `${removedCount} block${removedCount === 1 ? "" : "s"}`
	const refs = `${cleared.length} reference${cleared.length === 1 ? "" : "s"} to ${removedCount === 1 ? "it" : "them"}`
	return `Deleted ${blocks}; ${refs} cleared. Bind again: ${cleared.map(c => `${c.block} · ${c.input}`).join(", ")}`
}
