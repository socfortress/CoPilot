/**
 * The Apps & Actions pane's width (D04): dragged or keyed between 300 and 640px, remembered per user in
 * rb.layout.v1.<user> across a reload, reset by a double-click, and never taking the canvas's room.
 */
import { beforeEach, describe, expect, it } from "vitest"
import { ref } from "vue"
import { layoutKey, PANE_WIDTH, resetMemoryPrefs } from "../prefs"
import { PANE_RESERVED, usePaneWidth } from "../usePaneWidth"

function key(k: string) {
	let prevented = false
	return {
		event: { key: k, preventDefault: () => (prevented = true) } as unknown as KeyboardEvent,
		prevented: () => prevented
	}
}
const pointer = (x: number) => ({ clientX: x, pointerId: 1, currentTarget: null }) as unknown as PointerEvent
const stored = (user: string) => JSON.parse(localStorage.getItem(layoutKey(user)) || "{}")

beforeEach(() => {
	localStorage.clear()
	resetMemoryPrefs()
})

describe("usePaneWidth", () => {
	it("starts at 380px, steps by 16px on ← and →, and keeps the width for the next visit", () => {
		const pane = usePaneWidth(() => "ana", ref(0))
		expect(pane.effectiveWidth.value).toBe(PANE_WIDTH.def)
		const right = key("ArrowRight")
		pane.onResizeKey(right.event)
		expect(right.prevented()).toBe(true)
		expect(pane.effectiveWidth.value).toBe(PANE_WIDTH.def + PANE_WIDTH.step)
		expect(stored("ana").leftWidth).toBe(PANE_WIDTH.def + PANE_WIDTH.step)
		pane.onResizeKey(key("End").event)
		expect(stored("ana").leftWidth).toBe(PANE_WIDTH.max)
		// a reload reads it back; another user starts at the default
		expect(usePaneWidth(() => "ana", ref(0)).effectiveWidth.value).toBe(PANE_WIDTH.max)
		expect(usePaneWidth(() => "bob", ref(0)).effectiveWidth.value).toBe(PANE_WIDTH.def)
		const other = key("a")
		pane.onResizeKey(other.event)
		expect(other.prevented()).toBe(false)
	})

	it("follows a drag within its minimum and 640px and saves it when the drag ends", () => {
		const pane = usePaneWidth(() => "ana", ref(0))
		pane.onResizeDown(pointer(100))
		expect(pane.resizing.value).toBe(true)
		pane.onResizeMove(pointer(320))
		expect(pane.effectiveWidth.value).toBe(PANE_WIDTH.def + 220)
		expect(localStorage.getItem(layoutKey("ana"))).toBeNull()
		pane.onResizeMove(pointer(2000))
		expect(pane.effectiveWidth.value).toBe(PANE_WIDTH.max)
		pane.onResizeMove(pointer(-2000))
		expect(pane.effectiveWidth.value).toBe(PANE_WIDTH.min)
		pane.onResizeMove(pointer(320))
		pane.onResizeUp()
		expect(pane.resizing.value).toBe(false)
		expect(stored("ana").leftWidth).toBe(PANE_WIDTH.def + 220)
		pane.onResizeReset()
		expect(stored("ana").leftWidth).toBe(PANE_WIDTH.def)
	})

	it("keeps other layout keys it doesn't know", () => {
		localStorage.setItem(layoutKey("ana"), JSON.stringify({ rightWidth: 500 }))
		const pane = usePaneWidth(() => "ana", ref(0))
		pane.onResizeKey(key("Home").event)
		expect(stored("ana")).toEqual({ rightWidth: 500, leftWidth: PANE_WIDTH.min })
	})

	it("leaves the canvas its 240px on a narrow window, and gives the stored width back when it widens", () => {
		localStorage.setItem(layoutKey("ana"), JSON.stringify({ leftWidth: 600 }))
		const body = ref(1000)
		const pane = usePaneWidth(() => "ana", body)
		expect(pane.effectiveWidth.value).toBe(1000 - PANE_RESERVED)
		body.value = 700
		expect(pane.effectiveWidth.value).toBe(PANE_WIDTH.min)
		body.value = 1600
		expect(pane.effectiveWidth.value).toBe(600)
	})
})

describe("usePaneWidth: the Apps page list (D05)", () => {
	it("starts at its own default, stores under its own key without touching leftWidth, and resets to it", () => {
		localStorage.setItem(layoutKey("ana"), JSON.stringify({ leftWidth: 500 }))
		const list = usePaneWidth(() => "ana", ref(0), { key: "appsListWidth", def: 420, reserved: 360 })
		expect(list.effectiveWidth.value).toBe(420)
		list.onResizeKey(key("ArrowRight").event)
		expect(stored("ana")).toEqual({ leftWidth: 500, appsListWidth: 436 })
		list.onResizeReset()
		expect(stored("ana").appsListWidth).toBe(420)
		expect(usePaneWidth(() => "ana", ref(0)).effectiveWidth.value).toBe(500)
	})

	it("reads its default for a corrupt stored value, and leaves the given room beside it", () => {
		localStorage.setItem(layoutKey("ana"), JSON.stringify({ appsListWidth: "wide" }))
		expect(usePaneWidth(() => "ana", ref(0), { key: "appsListWidth", def: 420 }).effectiveWidth.value).toBe(420)
		localStorage.setItem(layoutKey("ana"), JSON.stringify({ appsListWidth: 600 }))
		const body = ref(800)
		const list = usePaneWidth(() => "ana", body, { key: "appsListWidth", def: 420, reserved: 360 })
		expect(list.effectiveWidth.value).toBe(440)
		body.value = 1400
		expect(list.effectiveWidth.value).toBe(600)
	})
})

// The Data pane sits on the right (D07): its handle is on its left edge (direction -1), so ← widens it and
// → narrows it — the mirror of the Build pane — and it stores under its own `rightWidth` key.
describe("usePaneWidth: the Data pane on the right (direction -1)", () => {
	function dataPane(user = "ana", body = ref(0)) {
		return usePaneWidth(() => user, body, { key: "rightWidth", def: 440, min: 340, max: 900, ceiling: 1600, direction: -1 })
	}

	it("widens on ArrowLeft and narrows on ArrowRight, and persists under rightWidth", () => {
		const pane = dataPane()
		expect(pane.effectiveWidth.value).toBe(440)
		pane.onResizeKey(key("ArrowLeft").event) // a left-edge handle: ← widens
		expect(pane.effectiveWidth.value).toBe(440 + PANE_WIDTH.step)
		expect(stored("ana").rightWidth).toBe(440 + PANE_WIDTH.step)
		pane.onResizeKey(key("ArrowRight").event) // → narrows
		expect(pane.effectiveWidth.value).toBe(440)
		expect(stored("ana").rightWidth).toBe(440)
		// its own key, never leftWidth
		expect(stored("ana").leftWidth).toBeUndefined()
	})

	it("widens on a leftward drag (direction -1)", () => {
		const pane = dataPane()
		pane.onResizeDown(pointer(500))
		pane.onResizeMove(pointer(420)) // dragged 80px left → +80px wide
		expect(pane.effectiveWidth.value).toBe(520)
		pane.onResizeUp()
		expect(stored("ana").rightWidth).toBe(520)
	})
})

// A pane can remember whether it is folded to its rail (collapsedKey); the flag persists across a reload.
describe("usePaneWidth: collapse-to-rail persistence", () => {
	it("writes the collapsed flag and reads it back on the next visit", () => {
		const pane = usePaneWidth(() => "ana", ref(0), { key: "rightWidth", collapsedKey: "rightCollapsed" })
		expect(pane.collapsed.value).toBeNull() // nothing stored yet
		pane.setCollapsed(true)
		expect(pane.collapsed.value).toBe(true)
		expect(stored("ana").rightCollapsed).toBe(true)
		// a reload reads it back
		expect(usePaneWidth(() => "ana", ref(0), { key: "rightWidth", collapsedKey: "rightCollapsed" }).collapsed.value).toBe(true)
		pane.setCollapsed(false)
		expect(stored("ana").rightCollapsed).toBe(false)
		expect(usePaneWidth(() => "ana", ref(0), { key: "rightWidth", collapsedKey: "rightCollapsed" }).collapsed.value).toBe(false)
	})

	it("has no collapsed flag without a collapsedKey", () => {
		const pane = usePaneWidth(() => "ana", ref(0))
		expect(pane.collapsed.value).toBeNull()
		pane.setCollapsed(true) // a no-op store-wise
		expect(stored("ana").rightCollapsed).toBeUndefined()
		expect(stored("ana").leftCollapsed).toBeUndefined()
	})
})
