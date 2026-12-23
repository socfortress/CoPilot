/**
 * The Console layout's narrow window (the board "Finestra stretta", a 1024px workspace): the left pane stays docked, at
 * most 284px wide, and the right pane is a rail that opens over the canvas. Above 1120px both panes dock; under 760px
 * both fold to rails and one opens over the canvas at a time.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { nextTick, ref } from "vue"
import { PANE_WIDTH, RIGHT_PANE } from "../prefs"
import { paneCover } from "../useBlockPlacement"
import { useWorkspace } from "../useWorkspace"
import { OVERLAY_GAP, RAIL_WIDTH, SPLIT_LEFT_MAX } from "../workspace"

function make(body: number, vw = body + 120, hasRun = true) {
	const bodyWidth = ref(body)
	const viewportWidth = ref(vw)
	const ws = useWorkspace({ user: () => "ana", bodyWidth, viewportWidth, hasRun: () => hasRun })
	return { ws, bodyWidth, viewportWidth }
}

describe("useWorkspace: the split layout", () => {
	beforeEach(() => localStorage.clear())
	afterEach(() => localStorage.clear())

	it("at a 1024px workspace the left pane docks and the right one is a rail", () => {
		const { ws } = make(1024)
		expect(ws.mode.value).toBe("split")
		expect(ws.split.value).toBe(true)
		expect(ws.docked.value).toBe(false)
		expect(ws.leftState.value).toBe("docked")
		expect(ws.rightState.value).toBe("rail")
	})

	it("the docked left pane is at most 284px wide there, and takes that room beside the canvas", () => {
		const { ws } = make(1024)
		expect(PANE_WIDTH.def).toBeGreaterThan(SPLIT_LEFT_MAX)
		expect(ws.left.effectiveWidth.value).toBe(SPLIT_LEFT_MAX)
		expect(ws.leftOccupied.value).toBe(SPLIT_LEFT_MAX)
	})

	it("opening the right pane puts it over the canvas; closing it folds it back; the left pane never floats", () => {
		const { ws } = make(1024)
		ws.expand("right")
		expect(ws.rightState.value).toBe("overlay")
		expect(ws.leftState.value).toBe("docked")
		ws.collapse("right")
		expect(ws.rightState.value).toBe("rail")
		// the left pane folds and unfolds by hand, as when docked
		ws.collapse("left")
		expect(ws.leftState.value).toBe("rail")
		expect(ws.leftOccupied.value).toBe(RAIL_WIDTH)
		ws.expand("left")
		expect(ws.leftState.value).toBe("docked")
		expect(ws.overlayOpen.value).toBeNull()
	})

	it("folding the left pane leaves an open right pane open", () => {
		const { ws } = make(1024)
		ws.expand("right")
		ws.collapse("left")
		expect(ws.rightState.value).toBe("overlay")
	})

	it("reveal opens the right pane from its rail, and leaves an open one alone", () => {
		const { ws } = make(1024)
		ws.reveal("right")
		expect(ws.rightState.value).toBe("overlay")
		ws.reveal("right")
		expect(ws.rightState.value).toBe("overlay")
	})

	it("the right pane over the canvas never reaches the docked left pane: a gap stays", () => {
		const { ws } = make(800)
		ws.expand("right")
		const room = 800 - ws.leftOccupied.value - OVERLAY_GAP
		expect(ws.right.effectiveWidth.value).toBeLessThanOrEqual(Math.max(RIGHT_PANE.min, room))
	})

	it("is never maximized: the right pane is not docked", () => {
		const { ws } = make(1024)
		ws.expand("right")
		expect(ws.canMaximize.value).toBe(false)
		ws.toggleMaximize()
		expect(ws.maximized.value).toBe(false)
	})

	it("widening to 1120px docks both panes and forgets the overlay; narrowing under 760px folds both", async () => {
		const { ws, bodyWidth } = make(1024)
		ws.expand("right")
		bodyWidth.value = 1300
		await nextTick()
		expect(ws.mode.value).toBe("docked")
		expect(ws.overlayOpen.value).toBeNull()
		expect(ws.leftState.value).toBe("docked")
		expect(ws.rightState.value).toBe("docked")
		expect(ws.left.effectiveWidth.value).toBe(PANE_WIDTH.def)
		bodyWidth.value = 740
		expect(ws.mode.value).toBe("overlay")
		expect(ws.leftState.value).toBe("rail")
		expect(ws.rightState.value).toBe("rail")
	})

	it("coming from the overlay layout with the left pane open, split docks it and drops the left overlay", async () => {
		const { ws, bodyWidth } = make(740)
		ws.expand("left")
		expect(ws.leftState.value).toBe("overlay")
		bodyWidth.value = 1000
		await nextTick()
		expect(ws.mode.value).toBe("split")
		expect(ws.leftState.value).toBe("docked")
		expect(ws.overlayOpen.value).toBeNull()
	})
})

describe("paneCover: what a pane hides of the canvas in the split layout", () => {
	it("the left pane behaves as docked; the right one covers its width less its own rail", () => {
		expect(paneCover({ mode: "split", side: "left", state: "docked", paneWidth: 284, canvasWidth: 700 })).toEqual({})
		expect(paneCover({ mode: "split", side: "left", state: "rail", paneWidth: 284, canvasWidth: 700 })).toEqual({ right: 284 - RAIL_WIDTH })
		expect(paneCover({ mode: "split", side: "right", state: "overlay", paneWidth: 388, canvasWidth: 700 })).toEqual({ right: 388 - RAIL_WIDTH })
		// the overlay layout is unchanged: the pane sits beside its rail
		expect(paneCover({ mode: "overlay", side: "right", state: "overlay", paneWidth: 388, canvasWidth: 700 })).toEqual({ right: 388 })
	})
})
