/**
 * DE-P1: the polish that lives in templates and styles a mounted test can't reach cheaply. The empty canvas names
 * its template action and shows the flow icon (and keeps its three rb-canvas--empty hooks); the Start / End card
 * head matches a block card's (30px tile, 16px icon, title 600) and keeps its 12px corners, never a dome.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

const here = join(__dirname, "..")
const builder = readFileSync(join(here, "..", "..", "views", "responseBuilder", "ResponseBuilder.vue"), "utf8")
const terminal = readFileSync(join(here, "TerminalNode.vue"), "utf8")

describe("empty canvas (DE-P1)", () => {
	it("offers 'Start from a template' and shows the flow icon", () => {
		expect(builder).toContain("Start from a template")
		expect(builder).toMatch(/<Icon name="carbon:flow" :size="28" class="rb-canvas-empty-icon" \/>/)
	})

	it("keeps the three rb-canvas--empty hooks", () => {
		expect(builder.split("rb-canvas--empty").length - 1).toBe(3)
	})
})

describe("start / End card head (DE-P1)", () => {
	it("uses a 30px tile, a 16px icon and a 600 title", () => {
		expect(terminal).toMatch(/<Icon :name="data\.kind === 'start' \? 'carbon:play-filled-alt' : 'carbon:flag'" :size="16" \/>/)
		expect(terminal).toMatch(/\.tn-tile \{[^}]*width: 30px;[^}]*height: 30px;/)
		expect(terminal).toMatch(/\.tn-title \{[^}]*font-weight: 600;/)
	})

	it("keeps the card's 12px corners", () => {
		expect(terminal).toMatch(/\.tn-node \{[^}]*border-radius: 12px;/)
	})
})
