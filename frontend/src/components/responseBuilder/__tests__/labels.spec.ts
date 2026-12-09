/**
 * Option labels (D15, LOAD-BEARING 2): optionLabel turns an operator / option id into a sentence for
 * DISPLAY only — the stored and sent value is always the raw id. The select contract keeps value = id.
 */
import { describe, expect, it, vi } from "vitest"
import { FALLBACK_OPTION_LABELS, optionLabel, optionSelectOptions } from "../labels"

describe("optionLabel", () => {
	it("reads the decision operator as a sentence from the fallback", () => {
		expect(optionLabel("greater_than", null)).toBe("is greater than")
		expect(optionLabel("less_than")).toBe("is less than")
		expect(optionLabel("not_equals")).toBe("does not equal")
	})

	it("prefers the backend's option_labels over the fallback", () => {
		expect(optionLabel("greater_than", { greater_than: "is greater than" })).toBe("is greater than")
		expect(optionLabel("24h", { "24h": "Past day" })).toBe("Past day")
	})

	it("returns the id itself for an unknown option", () => {
		expect(optionLabel("mystery", null)).toBe("mystery")
		expect(optionLabel("mystery", {})).toBe("mystery")
	})

	it("covers the backend OPTION_LABELS values", () => {
		expect(FALLBACK_OPTION_LABELS.OPEN).toBe("Open")
		expect(FALLBACK_OPTION_LABELS.quarantine).toBe("Quarantine (isolate)")
		expect(FALLBACK_OPTION_LABELS["Windows.System.PowerShell"]).toBe("PowerShell (Windows)")
		expect(FALLBACK_OPTION_LABELS.off).toBe("Keep duplicates")
	})
})

describe("optionSelectOptions keeps the raw id as the value", () => {
	it("shows the sentence but stores the id — the writer receives the raw id", () => {
		const opts = optionSelectOptions(["greater_than", "less_than"], null)
		expect(opts).toEqual([
			{ label: "is greater than", value: "greater_than" },
			{ label: "is less than", value: "less_than" }
		])
		// a select writes value, not label: the writer sees "greater_than", the user sees the sentence.
		const setLiteral = vi.fn()
		const picked = opts.find(o => o.label === "is greater than")
		setLiteral(picked?.value)
		expect(setLiteral).toHaveBeenCalledWith("greater_than")
	})
})
