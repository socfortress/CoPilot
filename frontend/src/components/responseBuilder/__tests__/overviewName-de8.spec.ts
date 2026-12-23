/**
 * DE-8: a zoomed-out card's name grows with a layout-affecting font size (it wraps inside the card) instead of a CSS
 * transform (which painted it over the next card). overviewNameScale caps the growth at 2.2 and keeps the name within
 * 3 lines of the title column; the card hands it to its CSS as --rb-ov. The owner's canvas fixes stay.
 * The card has three levels by zoom (overlap.cardLevel): Detail at 90% and above, Compact from 50%, Overview below.
 * A Compact row grows by compactScale (1 / zoom, at most 1.5), and no level is ever taller than the Detail card.
 */
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import {
	canvasScale,
	CARD_WIDTH,
	cardLevel,
	COMPACT_MAX_SCALE,
	COMPACT_ZOOM,
	compactScale,
	fitOverviewScale,
	mergeBoxes,
	MONO_ADVANCE_EM,
	NAME_FONT_PX,
	OVERVIEW_FIT_FLOOR,
	OVERVIEW_NAME_COLUMN,
	OVERVIEW_NAME_MAX_LINES,
	OVERVIEW_NAME_MAX_SCALE,
	OVERVIEW_ZOOM,
	overviewNameScale
} from "../overlap"
import PlaybookNode from "../PlaybookNode.vue"
import { DECISION } from "./fixtures/logicBlocks"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i") })
}))

/** The lines a name of `len` characters takes in the title column at scale `s`, under the mono width model. */
function linesAt(len: number, s: number): number {
	const perLine = Math.floor(OVERVIEW_NAME_COLUMN / (NAME_FONT_PX * MONO_ADVANCE_EM * s))
	return Math.ceil(len / perLine)
}

describe("de-8 overviewNameScale", () => {
	it("is 1 at and above the overview zoom", () => {
		expect(overviewNameScale(1)).toBe(1)
		expect(overviewNameScale(OVERVIEW_ZOOM)).toBe(1)
		expect(overviewNameScale(0.6)).toBe(1)
		expect(overviewNameScale(2)).toBe(1)
	})

	it("grows as 1 / zoom below it, capped at 2.2", () => {
		expect(OVERVIEW_NAME_MAX_SCALE).toBe(2.2)
		// 50% is still the Compact level: the Overview starts below it
		expect(overviewNameScale(0.5)).toBe(1)
		expect(overviewNameScale(0.49)).toBe(2.04)
		expect(overviewNameScale(0.45)).toBe(2.2)
		expect(overviewNameScale(0.3)).toBe(2.2)
		expect(overviewNameScale(0.2)).toBe(2.2)
	})

	it("a zoom that isn't a positive number reads as 1", () => {
		for (const z of [Number.NaN, 0, -0.4, undefined, null, Number.POSITIVE_INFINITY]) expect(overviewNameScale(z)).toBe(1)
	})

	it("a long name grows less, never below 1; a short one gets the cap", () => {
		expect(overviewNameScale(0.3, 50)).toBe(2.028)
		expect(overviewNameScale(0.3, 23)).toBe(2.2)
		expect(overviewNameScale(0.3, 400)).toBe(1)
	})

	it("a grown name stays within 3 lines of the title column, for every length and zoom", () => {
		for (const zoom of [0.59, 0.5, 0.45, 0.4, 0.35, 0.3, 0.2]) {
			for (let len = 1; len <= 200; len++) {
				const s = overviewNameScale(zoom, len)
				expect(s).toBeGreaterThanOrEqual(1)
				expect(s).toBeLessThanOrEqual(OVERVIEW_NAME_MAX_SCALE)
				// at scale 1 the name wraps exactly as on the full card; any growth keeps it within the limit
				if (s > 1) expect(linesAt(len, s), `zoom ${zoom}, ${len} characters`).toBeLessThanOrEqual(OVERVIEW_NAME_MAX_LINES)
			}
		}
	})
})

describe("the three levels by zoom", () => {
	it("detail at 90% and above, Compact from 50%, Overview below; a zoom that isn't a positive number is Detail", () => {
		expect(COMPACT_ZOOM).toBe(0.9)
		expect(OVERVIEW_ZOOM).toBe(0.5)
		expect([1.8, 1, 0.9].map(z => cardLevel(z))).toEqual(["detail", "detail", "detail"])
		expect([0.89, 0.7, 0.5].map(z => cardLevel(z))).toEqual(["compact", "compact", "compact"])
		expect([0.49, 0.3, 0.1].map(z => cardLevel(z))).toEqual(["overview", "overview", "overview"])
		for (const z of [Number.NaN, 0, -1, undefined, null, Number.POSITIVE_INFINITY]) expect(cardLevel(z)).toBe("detail")
	})

	it("a Compact row grows as 1 / zoom, at most 1.5, and only in the Compact range", () => {
		expect(COMPACT_MAX_SCALE).toBe(1.5)
		expect(compactScale(0.85)).toBe(1.176)
		expect(compactScale(0.8)).toBe(1.25)
		expect(compactScale(0.6)).toBe(1.5)
		expect(compactScale(0.5)).toBe(1.5)
		for (const z of [1, 0.9, 0.49, 0.3, Number.NaN, 0, undefined, null]) expect(compactScale(z)).toBe(1)
		// at 85% the row is the board's: 54px high, a 13px name, on screen
		expect(Math.round(52 * compactScale(0.85) * 0.85)).toBe(52)
		expect(Math.round(13 * compactScale(0.85) * 0.85)).toBe(13)
	})

	it("what sits between the cards grows as 1 / zoom below the Detail level, at most 2", () => {
		expect(canvasScale(1)).toBe(1)
		expect(canvasScale(0.9)).toBe(1)
		expect(canvasScale(0.8)).toBe(1.25)
		expect(canvasScale(0.5)).toBe(2)
		expect(canvasScale(0.3)).toBe(2)
		for (const z of [Number.NaN, 0, undefined, null]) expect(canvasScale(z)).toBe(1)
	})
})

describe("de-8 the card hands the scale to its CSS", () => {
	function card(zoom: number, name?: string) {
		const def: PlaybookNodeType = DECISION
		return mount(PlaybookNode, { props: { id: "d1", data: { def, bindings: {}, result: null, name }, zoom } })
	}

	it("--rb-ov is 2.2 at zoom 0.3 and 1 at zoom 1", () => {
		expect(card(0.3).find(".pb-node").attributes("style")).toContain("--rb-ov: 2.2")
		expect(card(1).find(".pb-node").attributes("style")).toContain("--rb-ov: 1;")
	})

	it("a Compact card takes the Compact scale, and the card's own lines grow with the zoom alone (--rb-k)", () => {
		const w = card(0.8)
		expect(w.find(".pb-node").classes()).toEqual(expect.arrayContaining(["compact", "lod-compact"]))
		expect(w.find(".pb-node").attributes("style")).toContain("--rb-ov: 1.25")
		expect(w.find(".pb-node").attributes("style")).toContain("--rb-k: 1.25")
		expect(card(0.3).find(".pb-node").attributes("style")).toContain("--rb-k: 2")
		expect(card(1).find(".pb-node").attributes("style")).toContain("--rb-k: 1")
		expect(card(1).find(".pb-node").classes()).toContain("lod-detail")
	})

	it("a long name gets a smaller scale, and its full text is kept", () => {
		const name = "isolate_host_after_three_malicious_verdicts_from_virustotal_x"
		const w = card(0.3, name)
		expect(w.find(".pb-node").attributes("style")).toContain(`--rb-ov: ${overviewNameScale(0.3, name.length)}`)
		expect(w.find(".pb-title").text()).toBe(name)
	})
})

describe("de-8 CSS: a real font size, no transform, nothing widened", () => {
	const SRC = join(__dirname, "..")
	const node = readFileSync(join(SRC, "PlaybookNode.vue"), "utf8")

	it("the title grows with a calc font size, never transform: scale", () => {
		const title = node.match(/\n\.pb-title \{[^}]*\}/)?.[0] ?? ""
		expect(title).toContain("font-size: calc(13px * var(--rb-ov")
		expect(node).not.toMatch(/transform:\s*scale\(var\(--rb-ov/)
		expect(title).not.toMatch(/transform(?:-origin)?\s*:/)
	})

	it("the card has one width at every level, so a grown name can't widen it; the Overview puts the name under the tile and the status", () => {
		const ov = node.match(/\.pb-node\.overview\.ov-grown \.pb-title \{[^}]*\}/)?.[0] ?? ""
		expect(ov).toContain("contain: inline-size")
		// one fixed width, the one the scales are worked out for, never the content's
		const card = node.match(/\n\.pb-node \{[^{}]*/)?.[0] ?? ""
		expect(card).toContain(`\n\twidth: ${CARD_WIDTH}px;`)
		expect(node).not.toMatch(/width: max-content/)
		// the Overview's head: the tile and the marks (status) on a first row, the name on a second, across the card
		const head = node.match(/\.pb-node\.overview \{\s*\.pb-head \{[^}]*\}/)?.[0] ?? ""
		expect(head).toContain("display: grid")
		expect(head).toMatch(/"tile marks"\s*"name name"/)
		// a Compact row's sizes all take the same scale
		const compact = node.match(/\.pb-node\.compact \{[\s\S]*?\n\}/)?.[0] ?? ""
		expect(compact).toContain("min-height: calc(52px * var(--rb-ov, 1))")
		expect(compact).toContain("width: calc(24px * var(--rb-ov, 1))")
	})

	it("keeps the owner's canvas fixes", () => {
		const builder = readFileSync(join(SRC, "../../views/responseBuilder/ResponseBuilder.vue"), "utf8")
		expect(builder.split("rb-canvas--empty").length - 1).toBe(3)
		// the Start and End anchors are the board's pills now: 30px high with 15px corners (never a card with a dome)
		const terminal = readFileSync(join(SRC, "TerminalNode.vue"), "utf8")
		const pill = terminal.match(/\n\.tn-pill \{[^}]*\}/)?.[0] ?? ""
		expect(pill).toContain("min-height: 30px")
		expect(pill).toContain("border-radius: 15px")
	})
})

describe("de-8 fitOverviewScale: the overview is never taller than the full card", () => {
	it("leaves a card that fits, or whose heights aren't known yet, alone", () => {
		expect(fitOverviewScale(2.2, 80, 90, 40)).toBe(2.2)
		expect(fitOverviewScale(2.2, 90.4, 90, 40)).toBe(2.2)
		expect(fitOverviewScale(2.2, 120, 0, 40)).toBe(2.2)
		expect(fitOverviewScale(2.2, 0, 90, 40)).toBe(2.2)
	})

	it("lowers the scale in proportion to the overflow the name gives back", () => {
		// 71.5px of name, 21.5px too tall: the name keeps 50 / 71.5 of its height
		expect(fitOverviewScale(2.2, 111.5, 90, 71.5)).toBe(1.538)
	})

	it("always makes progress, ends at 1, never goes below 1 or above the scale it was given", () => {
		expect(fitOverviewScale(2, 91, 90, 1000)).toBe(1.95)
		expect(fitOverviewScale(1.08, 200, 90, 10)).toBe(1)
		expect(fitOverviewScale(OVERVIEW_FIT_FLOOR + 0.01, 100, 90, 1000)).toBe(1)
		expect(fitOverviewScale(1, 500, 90, 10)).toBe(1)
		expect(fitOverviewScale(Number.NaN, 500, 90, 10)).toBe(1)
		expect(fitOverviewScale(2.2, 500, 90, 0)).toBe(1)
		for (const [s, ov, full, name] of [[2.2, 130, 90, 60], [1.6, 95, 90, 30], [2, 400, 90, 300]]) {
			const next = fitOverviewScale(s, ov, full, name)
			expect(next).toBeGreaterThanOrEqual(1)
			expect(next).toBeLessThan(s)
		}
	})
})

describe("de-8 the card fits its overview under its full-size box", () => {
	// A layout model for jsdom (which lays nothing out): the full card is 300 × 90; in the overview the card is 40px of
	// chrome plus a two-line name whose height grows with --rb-ov, as a real font size does.
	const FULL = { w: 300, h: 90 }
	function scaleOf(el: Element): number {
		const root = el.closest(".pb-node") as HTMLElement | null
		return Number(root?.style.getPropertyValue("--rb-ov")) || 1
	}
	function nameHeight(el: Element): number {
		return 2 * 13 * 1.25 * scaleOf(el)
	}
	function install() {
		vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
			if (this.classList.contains("pb-title")) return nameHeight(this)
			if (this.classList.contains("pb-node")) {
				if (!this.classList.contains("overview")) return FULL.h
				const title = this.querySelector(".pb-title")
				return 40 + (title ? nameHeight(title) : 0)
			}
			return 0
		})
		vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(function (this: HTMLElement) {
			return this.classList.contains("pb-node") ? FULL.w : 0
		})
	}
	afterEach(() => vi.restoreAllMocks())

	function mountCard(zoom: number) {
		return mount(PlaybookNode, { props: { id: "j1", data: { def: DECISION, bindings: {}, result: null, name: "join_branches" }, zoom } })
	}
	async function settle() {
		for (let i = 0; i < 12; i++) await nextTick()
	}

	it("zoomed out after a full-size layout: the name grows only as far as the full card's height allows", async () => {
		install()
		const w = mountCard(1)
		await settle()
		await w.setProps({ zoom: 0.3 })
		await settle()
		const el = w.find(".pb-node").element as HTMLElement
		const scale = Number(el.style.getPropertyValue("--rb-ov"))
		expect(scale).toBeGreaterThan(1)
		expect(scale).toBeLessThan(2.2)
		expect(el.offsetHeight).toBeLessThanOrEqual(FULL.h + 0.5)
		expect(w.find(".pb-node").classes()).toContain("ov-grown")
		// what the layout memo would read in the overview never grows the full-size box it already holds
		const memo = new Map([["j1", { ...FULL }]])
		expect(mergeBoxes(memo, [["j1", { w: el.offsetWidth, h: el.offsetHeight }]])).toBe(false)
		expect(w.find(".pb-title").text()).toBe("join_branches")
	})

	it("at every zoom from the minimum to 100% the card is never taller than its full size", async () => {
		install()
		const w = mountCard(1)
		await settle()
		for (const zoom of [0.1, 0.2, 0.3, 0.45, 0.5, 0.59, 0.6, 0.8, 1]) {
			await w.setProps({ zoom })
			await settle()
			const el = w.find(".pb-node").element as HTMLElement
			expect(el.offsetHeight, `zoom ${zoom}`).toBeLessThanOrEqual(FULL.h + 0.5)
		}
	})

	it("a Compact row never outgrows its Detail card: its scale is fitted down until it fits", async () => {
		// the Detail card is 70px high; a Compact row is 52px at scale 1 and grows whole with its scale
		vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(function (this: HTMLElement) {
			return this.classList.contains("pb-node") ? CARD_WIDTH : 0
		})
		vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
			if (!this.classList.contains("pb-node")) return 0
			return this.classList.contains("compact") ? 52 * scaleOf(this) : 70
		})
		const w = mountCard(1)
		await settle()
		await w.setProps({ zoom: 0.5 })
		await settle()
		const el = w.find(".pb-node").element as HTMLElement
		expect(w.find(".pb-node").classes()).toContain("compact")
		const scale = Number(el.style.getPropertyValue("--rb-ov"))
		expect(scale).toBeLessThan(compactScale(0.5))
		expect(scale).toBeGreaterThanOrEqual(1)
		expect(el.offsetHeight).toBeLessThanOrEqual(70.5)
		// with room to spare it keeps the zoom's own scale
		await w.setProps({ zoom: 0.85 })
		await settle()
		expect(Number(el.style.getPropertyValue("--rb-ov"))).toBe(compactScale(0.85))
		expect(w.find(".pb-title").text()).toBe("join_branches")
	})

	it("a card with no room to spare keeps scale 1 and reads as the full card (chips inline)", async () => {
		install()
		vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
			if (this.classList.contains("pb-title")) return nameHeight(this)
			if (this.classList.contains("pb-node")) return this.classList.contains("overview") ? 40 + 2 * 13 * 1.25 * scaleOf(this) + 50 : FULL.h
			return 0
		})
		const w = mountCard(1)
		await settle()
		await w.setProps({ zoom: 0.3 })
		await settle()
		expect(w.find(".pb-node").attributes("style")).toContain("--rb-ov: 1")
		expect(w.find(".pb-node").classes()).not.toContain("ov-grown")
	})
})
