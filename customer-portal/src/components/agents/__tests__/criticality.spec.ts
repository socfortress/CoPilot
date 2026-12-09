import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import { defineComponent } from "vue"
import {
	CRITICALITY_CHOICES,
	CRITICALITY_LEVELS,
	criticalityChoice,
	criticalityDotStyle,
	criticalityFilter,
	criticalityLabel,
	criticalityOptions,
	criticalityRank,
	criticalityTone,
	criticalityValue,
	normalizeCriticality,
	NOT_SET,
	renderCriticalityLabel
} from "@/components/agents/criticality"
import i18n from "@/lang"

/** An asset's criticality (#1410): four levels, and Not set, which is never Low. */
describe("criticality", () => {
	it("lists Not set first, then the levels from Low to Critical", () => {
		expect(CRITICALITY_LEVELS).toEqual(["Low", "Medium", "High", "Critical"])
		expect(CRITICALITY_CHOICES).toEqual(["not_set", "Low", "Medium", "High", "Critical"])
		expect(criticalityOptions().map(option => option.value)).toEqual([
			"not_set",
			"Low",
			"Medium",
			"High",
			"Critical"
		])
	})

	it("reads a level whatever its case, and anything else as no level", () => {
		expect(["high", " CRITICAL ", "Low", "medium"].map(normalizeCriticality)).toEqual([
			"High",
			"Critical",
			"Low",
			"Medium"
		])
		expect([null, undefined, "", "not_set", "Severe", 3].map(normalizeCriticality)).toEqual([
			null,
			null,
			null,
			null,
			null,
			null
		])
	})

	it("turns null into Not set for the selects, and Not set back into null for the API", () => {
		expect(criticalityChoice(null)).toBe(NOT_SET)
		expect(criticalityChoice("high")).toBe("High")
		expect(criticalityValue(NOT_SET)).toBeNull()
		expect(criticalityValue("Critical")).toBe("Critical")
	})

	it("ranks Not set below Low, never as Low", () => {
		expect(CRITICALITY_CHOICES.map(criticalityRank)).toEqual([0, 1, 2, 3, 4])
		expect(criticalityRank(null)).toBe(0)
		expect(criticalityRank("Low")).toBeGreaterThan(criticalityRank(null))
	})

	it("colours Critical and High as errors, Medium as a warning, Low as success, and Not set as a ring", () => {
		expect(CRITICALITY_CHOICES.map(criticalityTone)).toEqual(["none", "success", "warning", "error", "error"])
		expect(criticalityDotStyle("Critical")).toEqual({
			borderColor: "var(--error-color)",
			backgroundColor: "var(--error-color)"
		})
		expect(criticalityDotStyle("Medium").backgroundColor).toBe("var(--warning-color)")
		expect(criticalityDotStyle("Low").backgroundColor).toBe("var(--success-color)")
		expect(criticalityDotStyle(null)).toEqual({
			borderColor: "var(--fg-secondary-color)",
			backgroundColor: "transparent"
		})
	})

	it("names each choice in the language in force, never the API's value", () => {
		expect(CRITICALITY_CHOICES.map(criticalityLabel)).toEqual(["Not set", "Low", "Medium", "High", "Critical"])
		i18n.global.locale.value = "it"
		expect(criticalityOptions().map(option => option.label)).toEqual([
			"Non impostata",
			"Bassa",
			"Media",
			"Alta",
			"Critica"
		])
		expect(criticalityLabel(null)).toBe("Non impostata")
	})

	it("sends a filter's known values once each, in the selects' order", () => {
		expect(criticalityFilter(["Critical", "not_set", "high", "Critical", "bogus"])).toEqual([
			"not_set",
			"High",
			"Critical"
		])
		expect(criticalityFilter([])).toEqual([])
		expect(criticalityFilter(null)).toEqual([])
	})

	it("shows a dot and the word in an option, so the colour is never alone", () => {
		const render = (value: string, label: string) =>
			mount(defineComponent({ render: () => renderCriticalityLabel({ value, label }) }))
		const high = render("High", "High")
		expect(high.text()).toBe("High")
		expect(high.get("[data-testid=criticality-dot]").attributes("style")).toContain("var(--error-color)")
		expect(high.get("[data-testid=criticality-dot]").attributes("aria-hidden")).toBe("true")

		const notSet = render("not_set", "Not set")
		expect(notSet.text()).toBe("Not set")
		expect(notSet.get("[data-testid=criticality-dot]").attributes("style")).toContain("transparent")
	})
})
