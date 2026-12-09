/**
 * RB-40: a canvas connection is named from its blocks' visible names ("Connection from X to Y, True branch"), Start and
 * End for the terminals, "Data link from X to Y" for a derived data edge, never from an id; withA11y hands back the same
 * object when nothing changed.
 */
import { describe, expect, it } from "vitest"
import { edgeAriaLabel, edgeEndName, withA11y } from "../edgeRouting"
import { END_ID, START_ID } from "../graphView"

const LABELS = { aB3x_9: "Isolate host", q7: "Notify SOC", blank: "   ", rlo: "evil\u202Eexe.txt" }

describe("edgeAriaLabel (RB-40)", () => {
	it("names a plain connection by its blocks' names", () => {
		const label = edgeAriaLabel({ id: "e1", source: "aB3x_9", target: "q7" }, LABELS)
		expect(label).toBe("Connection from Isolate host to Notify SOC")
		expect(label).not.toContain("aB3x_9")
	})

	it("says the branch, read from branch or data.branch; an unknown one adds nothing", () => {
		expect(edgeAriaLabel({ source: "aB3x_9", target: "q7", branch: "true" }, LABELS)).toBe("Connection from Isolate host to Notify SOC, True branch")
		expect(edgeAriaLabel({ source: "aB3x_9", target: "q7", data: { branch: "false" } }, LABELS)).toBe(
			"Connection from Isolate host to Notify SOC, False branch"
		)
		expect(edgeAriaLabel({ source: "aB3x_9", target: "q7", branch: "failure" }, LABELS)).toBe("Connection from Isolate host to Notify SOC, On failure")
		expect(edgeAriaLabel({ source: "aB3x_9", target: "q7", branch: "maybe" }, LABELS)).toBe("Connection from Isolate host to Notify SOC")
		expect(edgeAriaLabel({ source: "aB3x_9", target: "q7", branch: null }, LABELS)).toBe("Connection from Isolate host to Notify SOC")
	})

	it("says Start and End for the terminals", () => {
		expect(edgeAriaLabel({ id: `spine:${START_ID}->aB3x_9`, source: START_ID, target: "aB3x_9" }, LABELS)).toBe("Connection from Start to Isolate host")
		expect(edgeAriaLabel({ id: "x", source: "q7", target: END_ID }, LABELS)).toBe("Connection from Notify SOC to End")
	})

	it("says a derived edge is a data link", () => {
		expect(edgeAriaLabel({ id: "derived:aB3x_9->q7", source: "aB3x_9", target: "q7", data: { derived: true } }, LABELS)).toBe(
			"Data link from Isolate host to Notify SOC"
		)
	})

	it("marks hidden characters, and names a missing or blank block 'an unnamed block'", () => {
		expect(edgeEndName("rlo", LABELS)).toBe("evil⟨U+202E⟩exe.txt")
		expect(edgeEndName("blank", LABELS)).toBe("an unnamed block")
		expect(edgeEndName("gone", LABELS)).toBe("an unnamed block")
		expect(edgeEndName("toString", LABELS)).toBe("an unnamed block")
		expect(edgeAriaLabel({ source: "gone", target: "q7" }, LABELS)).toBe("Connection from an unnamed block to Notify SOC")
	})
})

describe("withA11y (RB-40)", () => {
	it("returns the same object when the name and description already match", () => {
		const o = { id: "e", ariaLabel: "L", domAttributes: { "aria-describedby": "d" } }
		expect(withA11y(o, "L", "d")).toBe(o)
		const bare = { id: "s", ariaLabel: "L" }
		expect(withA11y(bare, "L", null)).toBe(bare)
	})

	it("returns a new object otherwise, keeping other dom attributes", () => {
		const o: { id: string; ariaLabel?: string; domAttributes?: { "aria-describedby"?: string; title?: string } } = { id: "e", domAttributes: { title: "t" } }
		const next = withA11y(o, "L", "d")
		expect(next).not.toBe(o)
		expect(next.ariaLabel).toBe("L")
		expect(next.domAttributes).toEqual({ title: "t", "aria-describedby": "d" })
		expect(o.ariaLabel).toBeUndefined()
		const renamed = withA11y(next, "M", "d")
		expect(renamed).not.toBe(next)
		expect(renamed.ariaLabel).toBe("M")
	})

	it("adds no dom attributes when there is no description", () => {
		const next = withA11y({ id: "s" } as { id: string; ariaLabel?: string; domAttributes?: { "aria-describedby"?: string } }, "L", null)
		expect(next.ariaLabel).toBe("L")
		expect(next.domAttributes).toBeUndefined()
	})
})
