/**
 * D32: a bool artifact parameter's view. Unset, it reads the artifact's own default (Velociraptor's 'Y' is on), so
 * the control never shows Off beside an On default; an explicit value reads as set; anything else is shown as it is.
 */
import { describe, expect, it } from "vitest"
import { BOOL_CHOICE_VALUE, boolParamView, parseBoolWord } from "../boolParam"

describe("parseBoolWord", () => {
	it("reads Velociraptor's bool spellings in any case, and nothing else", () => {
		for (const v of [true, "Y", " yes ", "1", "TRUE", "y"]) expect(parseBoolWord(v)).toBe(true)
		for (const v of [false, "n", "No", "0", "false"]) expect(parseBoolWord(v)).toBe(false)
		for (const v of ["", "maybe", null, undefined, 1, {}]) expect(parseBoolWord(v)).toBeNull()
	})
})

describe("boolParamView", () => {
	it("unset with default Y is on, marked as the default", () => {
		expect(boolParamView("", "Y")).toEqual({
			choice: "default",
			on: true,
			defaultOn: true,
			defaultLabel: "Default (On)",
			stateText: "On (default)",
			custom: null
		})
		expect(boolParamView(null, true).on).toBe(true)
		expect(boolParamView(undefined, "yes").stateText).toBe("On (default)")
	})

	it("unset with default N, or no default, is off", () => {
		const n = boolParamView("", "N")
		expect(n.on).toBe(false)
		expect(n.stateText).toBe("Off (default)")
		expect(n.defaultLabel).toBe("Default (Off)")
		const none = boolParamView("", null)
		expect(none.on).toBe(false)
		expect(none.stateText).toBe("Off (not set)")
		expect(none.defaultLabel).toBe("Default")
		expect(boolParamView("  ", "").stateText).toBe("Off (not set)")
	})

	it("an unreadable default is named, not guessed", () => {
		const v = boolParamView("", "sometimes")
		expect(v.on).toBe(false)
		expect(v.stateText).toBe("Default: sometimes")
	})

	it("an explicit value wins over the default", () => {
		const off = boolParamView("false", "Y")
		expect(off.choice).toBe("off")
		expect(off.on).toBe(false)
		expect(off.stateText).toBe("Off")
		expect(boolParamView("Y", "N").choice).toBe("on")
		expect(boolParamView("true", null).stateText).toBe("On")
	})

	it("a value that is neither is shown as it is, never coerced", () => {
		const v = boolParamView("maybe", "Y")
		expect(v.choice).toBeNull()
		expect(v.custom).toBe("maybe")
		expect(v.on).toBe(false)
		expect(v.stateText).toBe("Set to “maybe”, not On or Off")
	})
})

describe("bOOL_CHOICE_VALUE", () => {
	it("default leaves the parameter unset; On and Off write what the switch wrote", () => {
		expect(BOOL_CHOICE_VALUE).toEqual({ default: "", on: "true", off: "false" })
	})
})
