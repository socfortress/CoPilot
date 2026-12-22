/**
 * The customer's scan settings as a form (#1468). Pure: no Vue, no API.
 *
 * The backend takes every setting on every save, with the version that was read (a field left out is
 * refused, never reset), so the form starts from what was read and sends all of it back.
 */
import type { AttackSurfaceSettings, AttackSurfaceSettingsUpdate, AttackSurfaceWindows } from "@/types/attack-surface"
import { parsePorts } from "../attackSurface"

/** The backend's limits (`utils/jobs.py`, `schema/attack_surface.py`). */
export const MAX_EXTRA_PORTS = 256
export const MAX_RATE = 100_000
export const DAILY_HOURS_MAX = 24
export const WEEKLY_HOURS_MAX = 72

export interface SettingsDraft {
	daily_enabled: boolean
	weekly_enabled: boolean
	udp_enabled: boolean
	ssl_enum_ciphers: boolean
	/** As typed: "8443, 9000". */
	extraPorts: string
	/** Null: the runner's share of its budget. */
	maxRate: number | null
	timezone: string
	dailyStart: string
	/** Null while the box is empty. */
	dailyHours: number | null
	weeklyDay: number
	weeklyStart: string
	weeklyHours: number | null
}

export function draftOf(settings: AttackSurfaceSettings): SettingsDraft {
	const windows = settings.windows
	return {
		daily_enabled: settings.daily_enabled,
		weekly_enabled: settings.weekly_enabled,
		udp_enabled: settings.udp_enabled,
		ssl_enum_ciphers: settings.ssl_enum_ciphers,
		extraPorts: settings.extra_ports.join(", "),
		maxRate: settings.max_rate,
		timezone: windows.timezone,
		dailyStart: windows.daily.start,
		dailyHours: windows.daily.hours,
		weeklyDay: windows.weekly.weekday,
		weeklyStart: windows.weekly.start,
		weeklyHours: windows.weekly.hours
	}
}

function whole(value: number | null, low: number, high: number): boolean {
	return value !== null && Number.isInteger(value) && value >= low && value <= high
}

/** What is wrong with the form, in words, or null. The backend checks again. */
export function draftProblem(draft: SettingsDraft): string | null {
	const ports = parsePorts(draft.extraPorts)
	if (ports === null) return "Extra ports: numbers from 1 to 65535, separated by commas."
	if (ports.length > MAX_EXTRA_PORTS) return `Extra ports: at most ${MAX_EXTRA_PORTS}.`
	if (draft.maxRate !== null && !whole(draft.maxRate, 1, MAX_RATE)) {
		return `Rate: a whole number of packets a second, from 1 to ${MAX_RATE.toLocaleString("en-US")}, or empty.`
	}
	if (!draft.timezone) return "Choose a time zone."
	if (!whole(draft.dailyHours, 1, DAILY_HOURS_MAX)) return `The daily window lasts 1 to ${DAILY_HOURS_MAX} hours.`
	if (!whole(draft.weeklyHours, 1, WEEKLY_HOURS_MAX)) return `The weekly window lasts 1 to ${WEEKLY_HOURS_MAX} hours.`
	if (!whole(draft.weeklyDay, 0, 6)) return "Choose the weekly window's day."
	return null
}

export function windowsOf(draft: SettingsDraft): AttackSurfaceWindows {
	return {
		timezone: draft.timezone,
		daily: { start: draft.dailyStart, hours: draft.dailyHours ?? 0 },
		weekly: { weekday: draft.weeklyDay, start: draft.weeklyStart, hours: draft.weeklyHours ?? 0 }
	}
}

/**
 * The body of a save: the form, the customer's switch and the version read. `acknowledge` is the version of
 * the approval text an admin confirmed, sent only when switching scanning on. Null when the form is wrong.
 */
export function updateOf(
	settings: AttackSurfaceSettings,
	draft: SettingsDraft,
	enabled: boolean,
	acknowledge?: number
): AttackSurfaceSettingsUpdate | null {
	if (draftProblem(draft)) return null
	const update: AttackSurfaceSettingsUpdate = {
		expected_version: settings.version,
		enabled,
		daily_enabled: draft.daily_enabled,
		weekly_enabled: draft.weekly_enabled,
		udp_enabled: draft.udp_enabled,
		ssl_enum_ciphers: draft.ssl_enum_ciphers,
		extra_ports: parsePorts(draft.extraPorts) ?? [],
		max_rate: draft.maxRate,
		windows: windowsOf(draft)
	}
	if (enabled && acknowledge !== undefined) update.acknowledge_text_version = acknowledge
	return update
}

/** Whether the form says something else than what was read. */
export function draftChanged(settings: AttackSurfaceSettings, draft: SettingsDraft): boolean {
	const saved = draftOf(settings)
	const ports = parsePorts(draft.extraPorts)
	return (
		(Object.keys(saved) as (keyof SettingsDraft)[]).some(key => key !== "extraPorts" && saved[key] !== draft[key]) ||
		(ports === null ? true : ports.join(",") !== settings.extra_ports.join(","))
	)
}

/** No profile switched on: nothing would ever be scanned, even with scanning on. */
export function nothingScheduled(draft: SettingsDraft): boolean {
	return !draft.daily_enabled && !draft.weekly_enabled && !draft.udp_enabled
}
