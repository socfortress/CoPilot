// RB-12D: "may not run" — a block whose type /node-types reports `available: false` on this deployment (its configuration
// isn't in place), or one a `block_unavailable` validate warning names. A warning only: the check is configuration, and
// the run still decides as it always did. Pure. Every reason is the server's fixed text, shown as text (visibleText).
import type { NodeIssueMark, PlaybookNodeType, PlaybookSummary } from "@/types/playbooks.d"

/** The badge's word, on a block, in Configure and on a library row. */
export const MAY_NOT_RUN_WORD = "May not run"

/** Said when the server marks a type unavailable without a reason of its own. */
export const UNAVAILABLE_FALLBACK = "Not available on this deployment"

/** The validate warning's code (backend domain/validate.py `block_unavailable`). */
export const BLOCK_UNAVAILABLE_CODE = "block_unavailable"

/**
 * Why a block may not run: its type's own unavailability (`available === false`, with its `unavailable_reason`), and
 * every `block_unavailable` warning on its mark (a sub-playbook's inner block prefixed "Inside <inner>:"), each once. The
 * block's own warning is left out when its type already says it (the same fact, worded twice).
 * `null` when there is nothing to say: `available` null (not checked) or true alone never marks a block.
 */
export function blockMayNotRun(
	def: Pick<PlaybookNodeType, "available" | "unavailable_reason"> | null | undefined,
	mark: NodeIssueMark | null | undefined
): string[] | null {
	const out: string[] = []
	const add = (text: string) => {
		const t = text.trim()
		if (t && !out.includes(t)) out.push(t)
	}
	const typeSaysIt = !!def && def.available === false
	if (typeSaysIt) add(typeof def.unavailable_reason === "string" && def.unavailable_reason.trim() ? def.unavailable_reason : UNAVAILABLE_FALLBACK)
	for (const item of mark?.items ?? []) {
		if (item.code !== BLOCK_UNAVAILABLE_CODE || typeof item.message !== "string" || !item.message.trim()) continue
		// The block's own warning ("<label> may not run on this deployment: <reason>.", validate.py BLOCK_UNAVAILABLE_TEXT)
		// is built from the same report /node-types reads, so once the type says it, it would only repeat the reason.
		if (typeSaysIt && !item.inner) continue
		add(item.inner ? `Inside ${item.inner}: ${item.message}` : item.message)
	}
	return out.length ? out : null
}

export interface LibraryUnavailableRow {
	type: string
	label: string
	reason: string
}

export type LibraryMayNotRun = { state: "unknown" } | { state: "ok" } | { state: "some"; rows: LibraryUnavailableRow[] }

/**
 * A library row's `unavailable_types`: `unknown` when the server didn't compute it (null, absent or not a list: never
 * read as "all available"), `ok` for an empty list, else each type once with its label and reason from /node-types (the
 * type name and UNAVAILABLE_FALLBACK when /node-types no longer knows it: the server's claim is kept, never contradicted).
 */
export function libraryMayNotRun(
	summary: Pick<PlaybookSummary, "unavailable_types"> | null | undefined,
	nodeTypes: readonly Pick<PlaybookNodeType, "type" | "label" | "unavailable_reason">[]
): LibraryMayNotRun {
	const raw: unknown = summary?.unavailable_types
	if (!Array.isArray(raw)) return { state: "unknown" }
	const rows: LibraryUnavailableRow[] = []
	const seen = new Set<string>()
	for (const t of raw) {
		if (typeof t !== "string" || !t || seen.has(t)) continue
		seen.add(t)
		const def = nodeTypes.find(n => n.type === t)
		const reason = def && typeof def.unavailable_reason === "string" && def.unavailable_reason.trim() ? def.unavailable_reason : UNAVAILABLE_FALLBACK
		rows.push({ type: t, label: def?.label || t, reason })
	}
	return rows.length ? { state: "some", rows } : { state: "ok" }
}
