import type { Segment } from "../attackSurface"
/**
 * Seeds and exclusions in words (#1468). Pure: no Vue, no API.
 *
 * A registry's answer (a registrant's name, organisation, handle, country) is outside text: it stays its own
 * `untrusted` segment. The registry's own name is CoPilot's.
 */
import type { AttackSurfaceSeed, ExclusionKind, SeedImportResult, SeedRegistration, SeedSuggestion } from "@/types/attack-surface"

/** "Registered at RIPE NCC to Example Ltd (EXAMPLE-NET), GB". */
export function registrationSegments(registration: SeedRegistration | null | undefined): Segment[] {
	if (!registration?.registry) return []
	const segments: Segment[] = [{ text: `Registered at ${registration.registry}` }]
	const holder = registration.organisation || registration.name
	if (holder) segments.push({ text: " to " }, { text: holder, untrusted: true })
	if (registration.handle) segments.push({ text: " (" }, { text: registration.handle, untrusted: true }, { text: ")" })
	if (registration.country) segments.push({ text: ", " }, { text: registration.country, untrusted: true })
	return segments
}

/** Whether a seed's hints say something an admin should look at: it may not be the customer's. */
export function seedDoubt(seed: AttackSurfaceSeed): boolean {
	return seed.source_gone || seed.hints.claimed_elsewhere === true || seed.hints.entra === "differs"
}

export const EXCLUSION_KIND_LABELS: Record<ExclusionKind, string> = {
	range: "Address or range",
	name: "Name"
}

export const EXCLUSION_KIND_HINTS: Record<ExclusionKind, string> = {
	range: "Any address or range: nothing is ever sent to it.",
	name: "The name and every name under it: never scanned."
}

/** A suggestion's key: one source, one thing in it, one value. */
export function suggestionKey(suggestion: Pick<SeedSuggestion, "source" | "source_ref" | "value">): string {
	return `${suggestion.source}:${suggestion.source_ref}:${suggestion.value}`
}

/** What can still be imported: not a seed yet, nothing wrong with it. */
export function importable(suggestion: SeedSuggestion): boolean {
	return !suggestion.added && !suggestion.problem
}

/** "2 added, 1 already a seed, 1 refused". */
export function importSummary(results: SeedImportResult[]): string {
	const added = results.filter(result => result.outcome === "added").length
	const already = results.filter(result => result.outcome === "already").length
	const refused = results.filter(result => result.outcome === "refused").length
	const parts = [`${added} added`]
	if (already) parts.push(`${already} already ${already === 1 ? "a seed" : "seeds"}`)
	if (refused) parts.push(`${refused} refused`)
	return parts.join(", ")
}
