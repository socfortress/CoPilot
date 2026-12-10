/**
 * D32: the three-choice bool control. Default is pressed while unset (and says what the default is), On / Off write
 * 'true' / 'false', Default writes '' (unset), and a custom value is shown as text, never as markup.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import BoolParamField from "../BoolParamField.vue"

function pressed(w: ReturnType<typeof mount>): string[] {
	return w.findAll("button").filter(b => b.attributes("aria-pressed") === "true").map(b => b.text())
}

describe("boolParamField", () => {
	it("unset with default Y: Default (On) is pressed and the state reads On (default)", () => {
		const w = mount(BoolParamField, { props: { value: "", defaultValue: "Y", label: "Upload" } })
		expect(pressed(w)).toEqual(["Default (On)"])
		expect(w.find(".rb-boolp-state").text()).toBe("On (default)")
		expect(w.find("[role=group]").attributes("aria-label")).toBe("Upload")
	})

	it("emits 'true' for On, 'false' for Off and '' for Default", async () => {
		const w = mount(BoolParamField, { props: { value: "", defaultValue: "Y", label: "Upload" } })
		const byText = (t: string) => w.findAll("button").find(b => b.text() === t)
		await byText("On")?.trigger("click")
		await byText("Off")?.trigger("click")
		await byText("Default (On)")?.trigger("click")
		expect(w.emitted("update:value")).toEqual([["true"], ["false"], [""]])
	})

	it("an explicit false presses Off", () => {
		const w = mount(BoolParamField, { props: { value: "false", defaultValue: "Y", label: "Upload" } })
		expect(pressed(w)).toEqual(["Off"])
	})

	it("a custom value is shown literally, with nothing pressed", () => {
		const w = mount(BoolParamField, { props: { value: "<b>x</b>", defaultValue: "Y", label: "Upload" } })
		expect(pressed(w)).toEqual([])
		expect(w.find(".rb-boolp-state").text()).toContain("<b>x</b>")
		expect(w.find(".rb-boolp-state b").exists()).toBe(false)
	})
})
