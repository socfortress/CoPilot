/**
 * CF-D1 (pure): what a launch sends about the playbook: the canvas positions (rounded like savedGraphOf, the Start/End
 * anchors and non-finite points left out) and the playbook's id and name (an over-long one left out, never cut).
 */
import { describe, expect, it } from "vitest"
import { END_ID, START_ID } from "../graphView"
import { canvasPositions, launchIdentity, PLAYBOOK_ID_MAX, PLAYBOOK_NAME_MAX } from "../playbookIdentity"

describe("canvasPositions", () => {
	it("rounds every block's position and leaves out the Start/End anchors", () => {
		expect(
			canvasPositions([
				{ id: START_ID, position: { x: 1, y: 2 } },
				{ id: "a", position: { x: 10.4, y: 20.6 } },
				{ id: "b", position: { x: -3.5, y: 0 } },
				{ id: END_ID, position: { x: 5, y: 6 } }
			])
		).toEqual({ a: { x: 10, y: 21 }, b: { x: -3, y: 0 } })
	})

	it("leaves out a point that isn't a finite number", () => {
		expect(
			canvasPositions([
				{ id: "a", position: { x: Number.NaN, y: 1 } },
				{ id: "b", position: { x: 1, y: Number.POSITIVE_INFINITY } },
				{ id: "c", position: { x: 1, y: 2 } }
			])
		).toEqual({ c: { x: 1, y: 2 } })
		expect(canvasPositions([])).toEqual({})
	})
})

describe("launchIdentity", () => {
	it("sends a saved or template id and the trimmed name", () => {
		expect(launchIdentity("7", "  Contain host ")).toEqual({ playbook_id: "7", playbook_name: "Contain host" })
		expect(launchIdentity("template:contain", "Contain")).toEqual({ playbook_id: "template:contain", playbook_name: "Contain" })
	})

	it("sends nothing for an unsaved canvas with no name", () => {
		expect(launchIdentity(null, "")).toEqual({})
		expect(launchIdentity(undefined, "   ")).toEqual({})
		expect(launchIdentity(null, "Draft")).toEqual({ playbook_name: "Draft" })
	})

	it("leaves out an id over 80 or a name over 255 characters, never cuts it", () => {
		expect(launchIdentity("x".repeat(PLAYBOOK_ID_MAX), "n")).toEqual({ playbook_id: "x".repeat(80), playbook_name: "n" })
		expect(launchIdentity("x".repeat(PLAYBOOK_ID_MAX + 1), "n")).toEqual({ playbook_name: "n" })
		expect(launchIdentity("7", "y".repeat(PLAYBOOK_NAME_MAX))).toEqual({ playbook_id: "7", playbook_name: "y".repeat(255) })
		expect(launchIdentity("7", "y".repeat(PLAYBOOK_NAME_MAX + 1))).toEqual({ playbook_id: "7" })
	})

	it("counts characters as the backend does (code points)", () => {
		const emoji = "\u{1F6E1}".repeat(PLAYBOOK_NAME_MAX)
		expect(launchIdentity("7", emoji).playbook_name).toBe(emoji)
	})
})
