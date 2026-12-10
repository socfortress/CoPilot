// D36: reading R20's library refusals. A DELETE (or a scope-moving PUT) of a playbook other saved playbooks use as
// a sub-playbook answers 409 {success:false, message, code:"in_use", parents, hidden_parents}. Pure: the parse is
// strict (a malformed parent is dropped, never guessed), and every name stays the server's untrusted text, shown
// later through mustache + visibleText.
import type { PlaybookInUseParent } from "@/types/playbooks.d"
import { visibleText } from "./untrustedText"

export interface InUseInfo {
	message: string
	parents: PlaybookInUseParent[]
	hidden: number
}

function isRecord(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

const IN_USE_FALLBACK = "This playbook is used as a sub-playbook by other saved playbooks. Nothing was changed."

/** The 409 `in_use` body of an axios error, validated; null for anything else (another status, code or shape). */
export function inUseFromError(err: unknown): InUseInfo | null {
	if (!isRecord(err)) return null
	const res = err.response
	if (!isRecord(res) || res.status !== 409) return null
	const data = res.data
	if (!isRecord(data) || data.code !== "in_use" || !Array.isArray(data.parents)) return null
	const parents: PlaybookInUseParent[] = []
	for (const p of data.parents) {
		if (!isRecord(p) || typeof p.id !== "string" || !p.id || typeof p.name !== "string") continue
		parents.push({
			id: p.id,
			name: p.name,
			created_by: typeof p.created_by === "string" ? p.created_by : null,
			can_edit: p.can_edit === true
		})
	}
	const rawHidden = data.hidden_parents
	const hidden = typeof rawHidden === "number" && Number.isFinite(rawHidden) && rawHidden > 0 ? Math.floor(rawHidden) : 0
	const message = typeof data.message === "string" && data.message.trim() ? data.message : IN_USE_FALLBACK
	return { message, parents, hidden }
}

/** The delete confirmation: the playbook by name (visible text) and, when others use it, how many. */
export function deleteConfirmText(name: string, usedBy: number): string {
	const n = Number.isFinite(usedBy) && usedBy > 0 ? Math.floor(usedBy) : 0
	const head = `Delete “${visibleText(name)}”?`
	const use =
		n > 0
			? ` It is used as a sub-playbook by ${n} saved playbook${n === 1 ? "" : "s"}: the delete will be refused until it is removed from ${n === 1 ? "that playbook" : "them"}.`
			: ""
	return `${head}${use} This cannot be undone.`
}

/** Who to ask about a parent the caller can't change. */
export function askWhom(parent: PlaybookInUseParent): string {
	return parent.can_edit ? "You can edit it" : `Ask ${parent.created_by ? visibleText(parent.created_by) : "its creator"} or an admin`
}

/** What a 409 `in_use` refused: a delete, or a Save (PUT) that would move the playbook to another customer. */
export type InUseAction = "delete" | "move"

/**
 * The closing line of the in-use dialog. A refused delete changed nothing. A refused move refused the WHOLE save
 * (the server checks before any write), so the edits are unsaved too: say which customer the playbook keeps, and
 * the two ways forward.
 */
export function inUseNote(action: InUseAction, storedScope: string | null | undefined): string {
	if (action === "delete") return "Nothing was deleted."
	const keeps = storedScope && storedScope.trim() ? `customer ${visibleText(storedScope)}` : "its current scope"
	return `Nothing was saved: the playbook keeps ${keeps}. Set the customer back in Settings to save your changes, or use Save as copy.`
}
