/**
 * A large block result (D06): 1,284 events with 23 keys each (21 flat fields, a nested `process`, a
 * `tags` list), a value four levels below `events` past the first page, a right-to-left override in
 * a cell, a key only the last event has, and lists at depth 1 and depth 3.
 */

/** U+202E RIGHT-TO-LEFT OVERRIDE, built from its code point so no editor hides it. */
export const RLO = String.fromCharCode(0x202E)
export const ZWSP = String.fromCharCode(0x200B)

export const EVENT_COUNT = 1284
export const FLAT_FIELDS = 21

function field(n: number): string {
	return `field_${String(n).padStart(2, "0")}`
}

export function makeEvent(i: number): Record<string, unknown> {
	const ev: Record<string, unknown> = {}
	for (let k = 0; k < FLAT_FIELDS; k++) ev[field(k)] = k === 0 ? i : `e${i}-f${k}`
	ev.process = { name: `proc${i}.exe`, parent: { name: `parent${i}.exe`, cmd: { line: `parent${i}.exe --run ${i}` } } }
	ev.tags = [`t${i % 7}`, `group-${i % 3}`]
	return ev
}

/** 1,284 events with exactly 23 keys each (no extra key on the last one): the acceptance table. */
export function flatResult(): Record<string, unknown> {
	return { events: Array.from({ length: EVENT_COUNT }, (_, i) => makeEvent(i)) }
}

export function bigResult(): Record<string, unknown> {
	const events = Array.from({ length: EVENT_COUNT }, (_, i) => makeEvent(i))
	;(events[1000].process as { parent: { name: string } }).parent.name = "needle.exe"
	events[7].field_03 = `evil${RLO}txt.exe`
	events[EVENT_COUNT - 1].zz_last = "the last key"
	return {
		total: 3000,
		events,
		meta: { hits: [{ id: 1, host: "a" }, { id: 2, host: "b" }], took_ms: 12 },
		a: { b: { x: [{ deep: 2 }], c: { x: [{ deeper: 3 }] } } }
	}
}
