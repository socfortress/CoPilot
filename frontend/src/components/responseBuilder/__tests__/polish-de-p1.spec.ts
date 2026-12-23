/**
 * DE-P1: the polish that lives in templates and styles a mounted test can't reach cheaply. The empty canvas names
 * its template action and shows the flow icon (and keeps its three rb-canvas--empty hooks); the Start and End
 * anchors are the Console look's pills (30px high, 15px corners, a 13px icon, the name at 600), never a domed card.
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

describe("start / End pill (DE-P1, the Console look)", () => {
	it("uses a 13px icon and a 600 name", () => {
		expect(terminal).toMatch(/<Icon :name="data\.kind === 'start' \? 'carbon:play-filled-alt' : 'carbon:flag'" :size="13" \/>/)
		expect(terminal).toMatch(/\.tn-title \{[^}]*font-weight: 600;/)
	})

	it("is a 30px pill with 15px corners on the pane plane", () => {
		const pill = terminal.match(/\n\.tn-pill \{[^}]*\}/)?.[0] ?? ""
		expect(pill).toContain("min-height: 30px;")
		expect(pill).toContain("border-radius: 15px;")
		expect(pill).toContain("background: var(--rb-pane);")
		expect(terminal).not.toContain("999px")
	})
})
