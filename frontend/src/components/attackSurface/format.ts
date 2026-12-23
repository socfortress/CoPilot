/** Dates as text for the Attack Surface pages (#1468). */
import type { AttackSurfaceScan } from "@/types/attack-surface"
import dayjs from "@/utils/dayjs"
import { formatDate } from "@/utils/format"

/** A date in the user's format. `formatDate` answers with what it was given when it can't read it: text either way. */
export function dateText(value: string, format: string): string {
	return String(formatDate(value, format))
}

/**
 * What the clocks in `zone` show at a moment, as a UTC date, or null for a zone the browser doesn't know. Not
 * dayjs's `tz()`: that one goes through the reader's own zone, and a time its clocks skip that day comes out an
 * hour late (01:00 in New York read in London on the last Sunday of March).
 */
function clockIn(zone: string, value: string) {
	try {
		const parts = new Intl.DateTimeFormat("en-US", {
			timeZone: zone,
			hourCycle: "h23",
			year: "numeric",
			month: "numeric",
			day: "numeric",
			hour: "numeric",
			minute: "numeric"
		}).formatToParts(new Date(value))
		const part = (type: Intl.DateTimeFormatPartTypes) => Number(parts.find(item => item.type === type)?.value)
		return dayjs.utc(Date.UTC(part("year"), part("month") - 1, part("day"), part("hour"), part("minute")))
	} catch {
		return null
	}
}

/** A moment by the clocks in `zone`, and the zone's name as the settings list it. By UTC when `zone` can't be used. */
export function zonedTime(value: string, zone: string | null, format: string): { text: string; zone: string } {
	const clock = zone ? clockIn(zone, value) : null
	return zone && clock
		? { text: clock.format(format), zone: zone.replace(/_/g, " ") }
		: { text: dayjs.utc(value).format(format), zone: "UTC" }
}

/** A zone's name in pieces, to wrap after a slash where a line is too short: "America/", "Argentina/", "Buenos Aires". */
export function zoneParts(zone: string): string[] {
	return zone.match(/[^/]+\/?/g) ?? []
}

/** How long a job took, or where it is: "took 19 minutes", "ended after 5 minutes", "started 5 minutes ago". */
export function jobTime(scan: Pick<AttackSurfaceScan, "started_at" | "finished_at" | "ended_at">): string {
	const { started_at: started, finished_at: finished, ended_at: ended } = scan
	const lasted = (until: string) => dayjs.duration(dayjs(until).diff(started)).humanize()
	if (started && finished) return `took ${lasted(finished)}`
	if (started && ended) return `ended after ${lasted(ended)}`
	if (ended) return `ended ${dayjs(ended).fromNow()}`
	return started ? `started ${dayjs(started).fromNow()}` : ""
}
