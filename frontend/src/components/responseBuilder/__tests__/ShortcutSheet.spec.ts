/**
 * The shortcut sheet (D19): every row of SHORTCUTS is listed, grouped by section, as plain text.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { SHORTCUTS } from "../shortcuts"
import ShortcutSheet from "../ShortcutSheet.vue"

vi.mock("naive-ui", () => ({
	NModal: defineComponent({
		name: "NModal",
		props: { show: Boolean, title: String },
		setup: (p, { slots }) => () => (p.show ? h("div", { class: "n-modal" }, [h("h3", p.title), slots["header-extra"]?.(), slots.default?.()]) : null)
	})
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: defineComponent({ name: "Icon", setup: () => () => h("i") }) }))

describe("shortcutSheet", () => {
	it("lists every shortcut once, with its keys and label as text", () => {
		const w = mount(ShortcutSheet, { props: { show: true } })
		const rows = w.findAll(".rb-ks-row")
		expect(rows).toHaveLength(SHORTCUTS.length)
		for (const s of SHORTCUTS) {
			expect(w.text()).toContain(s.label)
		}
		expect(w.html()).not.toContain("v-html")
	})

	it("joins chord keys with + and shows a single key alone", () => {
		const w = mount(ShortcutSheet, { props: { show: true } })
		const del = w.findAll(".rb-ks-row").find(r => r.text().includes("Delete the selected blocks"))
		expect(del?.findAll(".rb-ks-cap").map(c => c.text())).toEqual(["Delete"])
		expect(del?.find(".rb-ks-plus").exists()).toBe(false)
		const undo = w.findAll(".rb-ks-row").find(r => r.text().includes("Undo"))
		expect(undo?.findAll(".rb-ks-cap").map(c => c.text())).toEqual(["Ctrl / Cmd", "Z"])
	})

	it("closing emits update:show", async () => {
		const w = mount(ShortcutSheet, { props: { show: true } })
		await w.findComponent({ name: "NModal" }).vm.$emit("update:show", false)
		expect(w.emitted("update:show")?.[0]).toEqual([false])
	})
})
