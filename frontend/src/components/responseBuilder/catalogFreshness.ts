// RB-16: when a catalogue was read, said on its app's head ("Read 4 min ago"), local time with UTC in the title, a
// stale inventory said plainly, and whether this viewer may re-read it from its source (an admin's, by the server's
// own check: anyone else is refused 403). Pure.
import type { ShuffleSourceState } from "./catalog"
import type { RefreshableSource, SourceTimes } from "./useCatalog"
import type { CopilotActionCatalogResponse } from "@/types/playbooks.d"
import { clockText, isoMs } from "./blockView"
import { shuffleShared } from "./catalog"
import { agoText } from "./shuffleDatastoreBrowse"

export interface FreshnessView {
	/** "Read 4 min ago (2026-12-01 10:00:00)": the local time beside how long ago. */
	text: string
	/** The same moment in UTC, for the title. */
	title: string
	/** Said when the source served an old copy (its last re-read failed); null otherwise. */
	stale: string | null
}

/** An ISO time from Python (microseconds, an offset) read to the millisecond; NaN when it isn't one. */
function isoToMs(iso: string): number {
	return isoMs(iso.trim().replace(/(\.\d{3})\d+/, "$1"))
}

/**
 * The CoPilot Actions inventory's read time (the server's `fetched_at`): "Read 4 min ago", or "Re-read from the source 4 min ago"
 * after an admin's re-read. A stale copy (status ok with a reason: the last re-read of the service failed) is said
 * as such. Null without a readable inventory.
 */
export function actionsFreshness(
	data: CopilotActionCatalogResponse | null | undefined,
	times: Pick<SourceTimes, "refreshedAt"> | null,
	nowMs: number
): FreshnessView | null {
	if (!data || data.status !== "ok" || typeof data.fetched_at !== "string" || !data.fetched_at.trim()) return null
	const ms = isoToMs(data.fetched_at)
	if (!Number.isFinite(ms)) return null
	const clock = clockText(new Date(ms).toISOString())
	if (!clock) return null
	const ago = agoText(ms, nowMs)
	const reason = typeof data.status_reason === "string" ? data.status_reason.trim() : ""
	const refreshed = !!times && times.refreshedAt > 0
	// a re-read the service failed is answered with the old copy (status ok, a reason, the old fetched_at): never said
	// as a re-read that happened
	const lead = refreshed && !reason ? "Re-read from the source" : "Read"
	let stale: string | null = null
	if (reason && refreshed && times) stale = `The re-read ${agoText(times.refreshedAt, nowMs)} failed: showing the copy read ${ago}`
	else if (reason) stale = `Stale copy, read ${ago}: the last re-read of the CoPilot Action service failed`
	return { text: `${lead} ${ago} (${clock.local})`, title: `Read at ${clock.utc} (UTC)`, stale }
}

/**
 * The notes an app's head shows beside CatalogFreshness: the CoPilot Actions stale reason is left out there, since
 * the freshness row already says it (with when); the grid and the catalogue rows keep it.
 */
export function headNotes(notes: readonly string[], source: RefreshableSource | null, data: CopilotActionCatalogResponse | null | undefined): string[] {
	if (source !== "actions" || !data || typeof data.status_reason !== "string") return [...notes]
	// only when the row does say it (a readable read time); the time it reads doesn't matter here
	if (!actionsFreshness(data, null, Date.now())?.stale) return [...notes]
	const reason = data.status_reason
	return notes.filter(n => n !== reason)
}

/**
 * The customer's Shuffle as this browser received it (Shuffle's answers carry no read time): "Re-read from Shuffle 4 min ago"
 * after an admin's re-read, else "Listed 4 min ago", noting CoPilot may answer from a copy it keeps a few minutes.
 */
export function shuffleFreshness(times: SourceTimes | null, nowMs: number): FreshnessView | null {
	if (!times || !times.loadedAt) return null
	const clock = clockText(new Date(times.loadedAt).toISOString())
	if (!clock) return null
	const ago = agoText(times.loadedAt, nowMs)
	const text =
		times.refreshedAt > 0 && times.refreshedAt === times.loadedAt
			? `Re-read from Shuffle ${ago} (${clock.local})`
			: `Listed ${ago} (${clock.local}): CoPilot may answer from a copy it keeps for a few minutes`
	return { text, title: `Received at ${clock.utc} (UTC)`, stale: null }
}

/** What canRefresh reads of a source's state. */
export interface RefreshState {
	actions?: { data: CopilotActionCatalogResponse | null; loading: boolean } | null
	shuffle?: ShuffleSourceState | null
}

/**
 * Whether this viewer is offered "Re-read from source": an admin only, never while a read is in flight; the CoPilot
 * Actions inventory once configured and read; the customer's Shuffle once read for that customer, available and
 * not a shared org the server refuses.
 */
export function canRefresh(source: RefreshableSource, isAdmin: boolean, state: RefreshState): boolean {
	if (!isAdmin) return false
	if (source === "actions") {
		const a = state.actions
		if (!a || a.loading || !a.data) return false
		return a.data.status !== "not_configured"
	}
	const sh = state.shuffle
	if (!sh || sh.loading || !sh.customer) return false
	const data = sh.data
	if (!data || data.customer !== sh.customer || data.status?.available !== true) return false
	const shared = shuffleShared(sh)
	return !(shared && !shared.usable)
}
