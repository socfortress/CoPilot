/**
 * BlockMenu (D11): the floating "add a block" menu. These cover the keyboard affordances the review flagged —
 * the digit key caps are real shortcuts, and the Utility flyout is reachable (focusable) so its own keys fire.
 */
import type { BlockMenuItem } from "../blockMenu"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import BlockMenu from "../BlockMenu.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))

const ITEMS: BlockMenuItem[] = [
	{ id: "action", key: "1", kind: "picker", scope: "copilot_action", label: "Action", description: "Run an action.", icon: "carbon:play-filled-alt", hue: "investigate" },
	{
		id: "utility",
		key: "4",
		kind: "submenu",
		label: "Utility",
		description: "Extract, merge, join.",
		icon: "carbon:function",
		hue: "logic",
		children: [
			{ id: "extract", key: "1", kind: "type", type: "extract", label: "Extract indicator", description: "Pull an indicator.", icon: "carbon:string-text", hue: "logic" },
			{ id: "merge", key: "2", kind: "type", type: "merge", label: "Merge lists", description: "Combine lists.", icon: "carbon:merge", hue: "logic" }
		]
	},
	{ id: "decision", key: "6", kind: "type", type: "decision", label: "Decision", description: "Branch on a condition.", icon: "carbon:branch", hue: "logic" }
]

let wrapper: ReturnType<typeof mount> | null = null
function open() {
	wrapper = mount(BlockMenu, { props: { items: ITEMS, x: 20, y: 20 }, attachTo: document.body })
	return wrapper
}
function menuEl(): HTMLElement {
	return document.querySelector(".rb-bm") as HTMLElement
}
function press(el: HTMLElement, key: string) {
	el.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }))
}

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
})

describe("blockMenu keyboard", () => {
	it("a digit key activates the row it labels (Decision = 6)", () => {
		const w = open()
		press(menuEl(), "6")
		expect(w.emitted("select")?.[0]).toEqual([{ kind: "type", type: "decision" }])
	})

	it("a digit on a picker row opens the Add browser for that scope (Action = 1)", () => {
		const w = open()
		press(menuEl(), "1")
		expect(w.emitted("select")?.[0]).toEqual([{ kind: "picker", scope: "copilot_action" }])
	})

	it("the Utility flyout is focusable (tabindex) and its own digit keys pick a child", async () => {
		const w = open()
		// Utility's key cap is "4": pressing it opens the flyout rather than selecting a block.
		press(menuEl(), "4")
		await flushPromises()
		const flyout = document.querySelector(".rb-bm-flyout") as HTMLElement
		expect(flyout).not.toBeNull()
		// the fix: the flyout is focusable, so its keydown handler receives keys
		expect(flyout.getAttribute("tabindex")).toBe("-1")
		expect(w.emitted("select")).toBeUndefined()
		// the child key cap "2" picks Merge
		press(flyout, "2")
		expect(w.emitted("select")?.[0]).toEqual([{ kind: "type", type: "merge" }])
	})

	it("the active row is exposed to assistive tech via aria-activedescendant", async () => {
		open()
		const menu = menuEl()
		expect(menu.getAttribute("aria-activedescendant")).toBe("rb-bm-action")
		press(menu, "ArrowDown")
		await flushPromises()
		expect(menu.getAttribute("aria-activedescendant")).toBe("rb-bm-utility")
	})
})

// RB-32 (a): the menu keeps inside the window and scrolls inside itself; the arrows scroll the active row into view
describe("blockMenu placement and scrolling (RB-32)", () => {
	const SRC = readFileSync(join(__dirname, "..", "BlockMenu.vue"), "utf-8")
	const original = Element.prototype.scrollIntoView
	let scrolled: string[] = []

	beforeEach(() => {
		scrolled = []
		Element.prototype.scrollIntoView = vi.fn(function (this: Element) {
			scrolled.push(this.id)
		})
	})
	afterEach(() => {
		Element.prototype.scrollIntoView = original
	})

	it("arrow keys scroll the newly active row into view", async () => {
		open()
		press(menuEl(), "ArrowDown")
		await flushPromises()
		expect(scrolled).toContain("rb-bm-utility")
	})

	it("arrow keys in the flyout scroll its active row into view", async () => {
		open()
		press(menuEl(), "4")
		await flushPromises()
		const flyout = document.querySelector(".rb-bm-flyout") as HTMLElement
		scrolled = []
		press(flyout, "ArrowDown")
		await flushPromises()
		expect(scrolled).toContain("rb-bm-fly-merge")
	})

	it("hovering a row never scrolls the menu (only the keyboard does)", async () => {
		open()
		const row = document.getElementById("rb-bm-decision") as HTMLElement
		row.dispatchEvent(new MouseEvent("mouseenter"))
		await flushPromises()
		expect(menuEl().getAttribute("aria-activedescendant")).toBe("rb-bm-decision")
		expect(scrolled).toEqual([])
	})

	it(".rb-bm scrolls inside itself, capped at the window (rb-cap)", () => {
		const block = /\.rb-bm \{([^}]*)/.exec(SRC)?.[1] ?? ""
		expect(block).toMatch(/overflow-y: auto;/)
		expect(block).toMatch(/max-height: calc\(100vh - 16px\);[^\n]*rb-cap:/)
	})

	// the measured path: a menu taller than the estimate is placed from its own measured height (naturalHeight: the
	// scrollHeight plus borders), read on mount, never from the 320px estimate
	it("a measured 600px menu anchored at y=400 in a 768px window is pinned inside it, not placed from the estimate", async () => {
		const saved = ["scrollHeight", "offsetHeight", "clientHeight"].map(k => [k, Object.getOwnPropertyDescriptor(HTMLElement.prototype, k)] as const)
		const height = (this_: HTMLElement, h: number) => (this_.classList.contains("rb-bm") ? h : 0)
		const sizes: Record<string, number> = { scrollHeight: 598, offsetHeight: 202, clientHeight: 200 }
		for (const k of Object.keys(sizes)) {
			Object.defineProperty(HTMLElement.prototype, k, {
				configurable: true,
				get(this: HTMLElement) {
					return height(this, sizes[k])
				}
			})
		}
		const innerHeight = window.innerHeight
		Object.defineProperty(window, "innerHeight", { configurable: true, value: 768 })
		try {
			wrapper = mount(BlockMenu, { props: { items: ITEMS, x: 20, y: 400 }, attachTo: document.body })
			await flushPromises()
			const top = Number.parseFloat(menuEl().style.top)
			// 598 + 2 border = 600: neither below (400 + 600 > 760) nor above (400 - 600 < 8) fits, so it pins at 768 - 8 - 600
			expect(top).toBe(160)
			// the 320px estimate would have opened it below the anchor, at 400
			expect(top).not.toBe(400)
			expect(top + 600).toBeLessThanOrEqual(768 - 8)
		} finally {
			for (const [k, d] of saved) {
				if (d) Object.defineProperty(HTMLElement.prototype, k, d)
				else Reflect.deleteProperty(HTMLElement.prototype, k)
			}
			Object.defineProperty(window, "innerHeight", { configurable: true, value: innerHeight })
		}
	})

	it("a menu anchored near the bottom of the window opens inside it", () => {
		wrapper = mount(BlockMenu, { props: { items: ITEMS, x: 20, y: 700 }, attachTo: document.body })
		const top = Number.parseFloat(menuEl().style.top)
		// jsdom never measures, so the menu is placed from its 320px estimate
		expect(top).toBeGreaterThanOrEqual(8)
		expect(top + 320).toBeLessThanOrEqual(window.innerHeight - 8)
	})
})
