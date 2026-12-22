/**
 * What a scanned host or a person wrote, shown (#1468): inside <bdi>, as text, never markup, and its invisible
 * or direction-changing characters as ⟨U+202E⟩, so `txt.exe` can't be turned around into `exe.txt`.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import AttackSurfaceSegments from "../AttackSurfaceSegments.vue"
import AttackSurfaceText from "../AttackSurfaceText.vue"
import { HOSTILE_TITLE } from "./fixtures"

describe("untrusted text", () => {
	it("is text in an isolated <bdi>, its markup never rendered", () => {
		const wrapper = mount(AttackSurfaceText, { props: { text: HOSTILE_TITLE } })
		const bdi = wrapper.find("bdi")
		expect(bdi.exists()).toBe(true)
		expect(bdi.attributes("style")).toContain("unicode-bidi: isolate")
		expect(wrapper.find("img").exists()).toBe(false)
		expect(wrapper.text()).toContain("<img src=x onerror=alert(1)> Welcome")
	})

	it("shows a right-to-left override instead of applying it", () => {
		const wrapper = mount(AttackSurfaceText, { props: { text: HOSTILE_TITLE } })
		const shown = wrapper.findAll("[data-testid=attack-surface-hidden-char]")
		expect(shown.map(span => span.text())).toEqual(["⟨U+202E⟩"])
		expect(shown[0].attributes("title")).toBe("An invisible or direction-changing character")
		expect(wrapper.text()).toContain("⟨U+202E⟩txt.exe")
		expect(wrapper.element.textContent).not.toContain("\u202E")
	})

	it("shows nothing for no text", () => {
		expect(mount(AttackSurfaceText, { props: { text: null } }).text()).toBe("")
	})

	it("keeps CoPilot's words plain and puts each untrusted piece in its own <bdi>", () => {
		const wrapper = mount(AttackSurfaceSegments, {
			props: {
				segments: [
					{ text: "Assigned to " },
					{ text: "ana\u200B", untrusted: true },
					{ text: ". Note: " },
					{ text: "<b>call</b>", untrusted: true }
				]
			}
		})
		expect(wrapper.findAll("bdi").map(bdi => bdi.text())).toEqual(["ana⟨U+200B⟩", "<b>call</b>"])
		expect(wrapper.find("b").exists()).toBe(false)
		expect(wrapper.text()).toBe("Assigned to ana⟨U+200B⟩. Note: <b>call</b>")
	})
})
