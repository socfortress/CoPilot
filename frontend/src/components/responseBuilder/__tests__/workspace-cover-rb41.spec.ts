/**
 * RB-41: what a floating pane covers (pure). A sheet or the maximized Data pane makes the canvas inert; a left sheet
 * also covers the Data rail; only the Build sheet gets a scrim (over the canvas strip it leaves), the Data sheet and the
 * maximized pane none (nothing of the canvas shows beside them); an overlay covers nothing (DE-5b keeps the
 * canvas live beside it). Focus that a cover strands moves into the pane, and back out to the rail or the docked pane.
 * The Library drawer's width follows the window.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { afterEach, describe, expect, it } from "vitest"
import { coverFocusTarget, drawerWidth, floatCover, focusStranded, RAIL_WIDTH } from "../workspace"

describe("floatCover (RB-41)", () => {
	it("a Build sheet covers the canvas and the Data rail, with a scrim from the stage's edge", () => {
		expect(floatCover("sheet", "rail")).toEqual({ canvas: true, coveredRail: "right", scrim: "left", scrimLeft: 0 })
	})

	it("a Data sheet covers the canvas and leaves the Build rail usable, with no scrim (nothing of the canvas shows)", () => {
		// the sheet runs from the Build rail's edge to the stage's: a scrim there would sit wholly under it, never clickable
		expect(floatCover("rail", "sheet")).toEqual({ canvas: true, coveredRail: null, scrim: null, scrimLeft: 0 })
		expect(RAIL_WIDTH).toBe(40)
	})

	it("the maximized Data pane covers the canvas without a scrim", () => {
		expect(floatCover("docked", "maximized")).toEqual({ canvas: true, coveredRail: null, scrim: null, scrimLeft: 0 })
		expect(floatCover("rail", "maximized")).toEqual({ canvas: true, coveredRail: null, scrim: null, scrimLeft: 0 })
	})

	it.each([
		["overlay", "rail"],
		["rail", "overlay"],
		["docked", "docked"],
		["rail", "rail"],
		["docked", "rail"]
	] as const)("%s / %s covers nothing (the canvas stays live)", (l, r) => {
		expect(floatCover(l, r)).toEqual({ canvas: false, coveredRail: null, scrim: null, scrimLeft: 0 })
	})
})

describe("coverFocusTarget (RB-41)", () => {
	it("moves stranded focus into a pane as it starts covering", () => {
		expect(coverFocusTarget({ prev: "rail", state: "sheet", stranded: true })).toBe("float")
		expect(coverFocusTarget({ prev: "docked", state: "maximized", stranded: true })).toBe("float")
	})

	it("moves stranded focus back out as it stops covering", () => {
		expect(coverFocusTarget({ prev: "sheet", state: "rail", stranded: true })).toBe("rail")
		expect(coverFocusTarget({ prev: "maximized", state: "docked", stranded: true })).toBe("docked")
		expect(coverFocusTarget({ prev: "maximized", state: "rail", stranded: true })).toBe("rail")
	})

	it("leaves focus that is somewhere (the name field, a card Esc returned it to)", () => {
		expect(coverFocusTarget({ prev: "rail", state: "sheet", stranded: false })).toBeNull()
		expect(coverFocusTarget({ prev: "sheet", state: "rail", stranded: false })).toBeNull()
	})

	it("an overlay or a dock never moves focus", () => {
		expect(coverFocusTarget({ prev: "rail", state: "overlay", stranded: true })).toBeNull()
		expect(coverFocusTarget({ prev: "overlay", state: "rail", stranded: true })).toBeNull()
		expect(coverFocusTarget({ prev: "rail", state: "docked", stranded: true })).toBeNull()
		expect(coverFocusTarget({ prev: undefined, state: "docked", stranded: true })).toBeNull()
		expect(coverFocusTarget({ prev: "sheet", state: "sheet", stranded: true })).toBeNull()
	})
})

describe("focusStranded (RB-41)", () => {
	afterEach(() => {
		document.body.innerHTML = ""
	})

	it("nowhere, on the page, on a removed element or inside inert content is stranded", () => {
		expect(focusStranded(null, document.body)).toBe(true)
		expect(focusStranded(document.body, document.body)).toBe(true)
		const gone = document.createElement("button")
		expect(focusStranded(gone, document.body)).toBe(true)
		const wrap = document.createElement("div")
		wrap.setAttribute("inert", "")
		const inside = document.createElement("button")
		wrap.appendChild(inside)
		document.body.appendChild(wrap)
		expect(focusStranded(inside, document.body)).toBe(true)
	})

	it("a live element is not", () => {
		const live = document.createElement("button")
		document.body.appendChild(live)
		expect(focusStranded(live, document.body)).toBe(false)
	})
})

describe("drawerWidth (RB-41)", () => {
	it("is 92% of the window, at most the cap, 1024 when not measured", () => {
		expect(drawerWidth(1280, 720)).toBe(720)
		expect(drawerWidth(700, 720)).toBe(644)
		expect(drawerWidth(0, 720)).toBe(720)
		expect(drawerWidth(500, 480)).toBe(460)
	})
})

describe("the builder makes the canvas inert under a cover (RB-41)", () => {
	const SRC = readFileSync(join(__dirname, "..", "..", "..", "views", "responseBuilder", "ResponseBuilder.vue"), "utf-8")

	it("the canvas section is inert while covered, with a scrim that closes the sheet", () => {
		const tag = /<section\s+class="rb-canvas"[^>]*>/.exec(SRC)?.[0] ?? ""
		expect(tag).not.toBe("")
		// also under the expanded run, a page over the whole editor body
		expect(tag).toContain(":inert=\"cover.canvas || runExpandedOn || undefined\"")
		expect(SRC).toContain("const cover = computed(() => floatCover(ws.leftState.value, ws.rightState.value))")
		expect(SRC).toMatch(/class="rb-scrim"[\s\S]*?@click="closeCoveringSheet"/)
		expect(SRC).toContain(":covered=\"cover.coveredRail === 'left'\"")
		expect(SRC).toContain(":covered=\"cover.coveredRail === 'right'\"")
	})

	it("keeps the owner's empty-canvas class three times", () => {
		expect(SRC.split("rb-canvas--empty").length - 1).toBe(3)
	})
})
