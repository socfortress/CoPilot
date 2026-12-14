import type { FileState, PackCounts, PackFile, PackState, PackStatus, SyncOutcome } from "@/types/wazuh-rule-packs"

// The SOCFortress packs tab's words and order (#1447), pure. Every state is a word and an icon, never a colour alone.

type Tone = "success" | "warning" | "error" | "info" | "default"

export const PACK_STATES: Record<PackState, { label: string; tone: Tone; icon: string }> = {
	update_available: { label: "Update available", tone: "info", icon: "carbon:upgrade" },
	changed_here: { label: "Changed on this manager", tone: "warning", icon: "carbon:edit" },
	partly_installed: { label: "Partly installed", tone: "warning", icon: "carbon:incomplete" },
	unknown: { label: "Couldn't be read", tone: "error", icon: "carbon:help" },
	not_installed: { label: "Not installed", tone: "default", icon: "carbon:add-alt" },
	up_to_date: { label: "Up to date", tone: "success", icon: "carbon:checkmark-filled" }
}

export const FILE_STATES: Record<FileState, { label: string; tone: Tone }> = {
	new: { label: "Not on the manager", tone: "default" },
	current: { label: "Current", tone: "success" },
	outdated: { label: "Older version", tone: "info" },
	changed_here: { label: "Changed on this manager", tone: "warning" },
	renamed: { label: "Under an earlier name", tone: "info" },
	owned_elsewhere: { label: "Installed by Sysmon health", tone: "default" },
	unknown: { label: "Couldn't be read", tone: "error" }
}

export const OUTCOMES: Record<SyncOutcome, { label: string; tone: Tone }> = {
	stored: { label: "Stored", tone: "success" },
	up_to_date: { label: "Up to date", tone: "success" },
	older: { label: "Earlier release refused", tone: "error" },
	conflict: { label: "Conflicting release refused", tone: "error" },
	off: { label: "Off", tone: "default" },
	not_configured: { label: "No release key", tone: "warning" },
	invalid_url: { label: "Invalid address", tone: "error" },
	not_published: { label: "Not published", tone: "warning" },
	http_error: { label: "Failed", tone: "error" },
	unreachable: { label: "Unreachable", tone: "error" },
	too_large: { label: "Too large", tone: "error" },
	redirect_refused: { label: "Redirect refused", tone: "error" },
	verification_failed: { label: "Signature check failed", tone: "error" },
	storage_error: { label: "Not stored", tone: "error" }
}

export type PackFilter = "all" | "updates" | "changed_here" | "not_installed" | "up_to_date"

/** The list's filters, each with the count that goes beside it. */
export const FILTERS: { value: PackFilter; label: string; count: keyof PackCounts }[] = [
	{ value: "all", label: "All", count: "packs" },
	{ value: "updates", label: "Updates", count: "update_available" },
	{ value: "changed_here", label: "Changed here", count: "changed_here" },
	{ value: "not_installed", label: "Not installed", count: "not_installed" },
	{ value: "up_to_date", label: "Up to date", count: "up_to_date" }
]

const ORDER: PackState[] = [
	"update_available",
	"changed_here",
	"partly_installed",
	"unknown",
	"not_installed",
	"up_to_date"
]

export function matchesFilter(pack: PackStatus, filter: PackFilter): boolean {
	switch (filter) {
		case "updates":
			return pack.state === "update_available" && !pack.ignored
		case "changed_here":
			return pack.state === "changed_here"
		case "not_installed":
			return pack.state === "not_installed"
		case "up_to_date":
			return pack.state === "up_to_date"
		default:
			return true
	}
}

/** The packs shown: FILTER, then SEARCH in the title, id and summary; updates first, dismissed ones after them. */
export function visiblePacks(packs: PackStatus[], filter: PackFilter, search: string): PackStatus[] {
	const words = search.trim().toLowerCase().split(/\s+/).filter(Boolean)
	return packs
		.filter(p => matchesFilter(p, filter))
		.filter(p => words.every(w => `${p.title} ${p.id} ${p.summary}`.toLowerCase().includes(w)))
		.sort(
			(a, b) =>
				ORDER.indexOf(a.state) - ORDER.indexOf(b.state) ||
				Number(a.ignored) - Number(b.ignored) ||
				a.title.localeCompare(b.title)
		)
}

/** "1 rule", "3 rules". */
export function rulesText(count: number): string {
	return count === 1 ? "1 rule" : `${count} rules`
}

/** What a file holds: a decoders file holds no rules. */
export function fileContents(file: Pick<PackFile, "dir" | "rule_count">): string {
	return file.dir === "etc/decoders" ? "Decoders" : rulesText(file.rule_count)
}

/** Why a file reads as it does, in words: nothing for a plain state. */
export function fileNote(file: PackFile): string | null {
	const notes: string[] = []
	if (file.reason === "rules_disabled") notes.push(`Rules disabled in CoPilot: ${file.disabled_rules.join(", ")}`)
	else if (file.reason === "edited") notes.push("Edited on this manager: never replaced")
	if (file.installed_as) notes.push(`On the manager as ${file.installed_as}`)
	if (file.leftovers.length) notes.push(`Earlier copy still loaded: ${file.leftovers.join(", ")}`)
	return notes.length ? notes.join(". ") : null
}

export type DiffLineKind = "added" | "removed" | "hunk" | "header" | "same"

/**
 * A unified diff (the manager's copy against the release's) as lines of a kind, shown as text. Its two file headers
 * come before the first hunk: after it, a line starting "--- " is a removed line starting "-- ".
 */
export function diffLines(diff: string): { kind: DiffLineKind; text: string }[] {
	let inHunks = false
	return diff.split("\n").map(text => {
		if (text.startsWith("@@")) {
			inHunks = true
			return { kind: "hunk", text }
		}
		if (!inHunks && (text.startsWith("+++ ") || text.startsWith("--- "))) return { kind: "header", text }
		if (text.startsWith("+")) return { kind: "added", text }
		if (text.startsWith("-")) return { kind: "removed", text }
		return { kind: "same", text }
	})
}

/** A file shown whole (not on the manager yet): every line as it is. */
export function plainLines(content: string): { kind: DiffLineKind; text: string }[] {
	if (!content) return []
	return content
		.replace(/\n$/, "")
		.split("\n")
		.map(text => ({ kind: "same", text }))
}
