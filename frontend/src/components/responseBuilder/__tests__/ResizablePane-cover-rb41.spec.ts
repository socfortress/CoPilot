/**
 * RB-41: a floating pane is named and has a role (a sheet is a dialog, the overlay and the maximized pane regions), a
 * rail a sheet covers is inert, and focus a cover strands moves into the pane as it covers the canvas and back out to
 * the rail or the docked pane's own control as it stops. Focus that is somewhere is never taken; an overlay never takes it.
 */
import type { Component } from "vue"
import type { PaneState } from "../workspace"
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import ResizablePane from "../ResizablePane.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../PaneResizeHandle.vue", () => ({
	default: defineComponent({ name: "PaneResizeHandle", props: { pane: Object, label: String }, setup: () => () => h("div", { class: "resize-stub" }) })
}))

// the right pane's content (DataPanel) carries its own Close while it floats, after Maximize
const Content = defineComponent({
	name: "Content",
	props: { close: Boolean },
	setup: p => () =>
		h("div", { class: "content" }, [
			h("button", { class: "maximize", "data-rb-cover-focus": "" }, "Maximize"),
			h("button", { class: "other" }, "Other"),
			p.close ? h("button", { class: "rb-float-close" }, "Close") : null
		])
})

const mounted: { unmount: () => void }[] = []
afterEach(() => {
	while (mounted.length) mounted.pop()?.unmount()
	document.body.innerHTML = ""
})

function pane(initial: PaneState, opts: { side?: "left" | "right"; covered?: boolean } = {}) {
	const state = ref<PaneState>(initial)
	const covered = ref(opts.covered ?? false)
	const side = opts.side ?? "right"
	const ws = { collapse: vi.fn(), expand: vi.fn(), leftOccupied: ref(0) }
	const Host = defineComponent({
		setup: () => () =>
			h(
				ResizablePane as Component,
				{ side, state: state.value, covered: covered.value, label: side === "left" ? "Build" : "Data", icon: "carbon:add-alt", ws, pane: { effectiveWidth: ref(380) } },
				{ default: () => h(Content, { close: side === "right" && (state.value === "sheet" || state.value === "overlay") }) }
			)
	})
	const w = mount(Host, { attachTo: document.body })
	mounted.push(w)
	return { w, state, covered }
}

function focusOn(el: Element) {
	if (el instanceof HTMLElement) el.focus()
}
function blurAll() {
	const a = document.activeElement
	if (a instanceof HTMLElement) a.blur()
}

async function settle() {
	await nextTick()
	await nextTick()
	await nextTick()
}

describe("resizablePane: a floating pane's role and name (RB-41)", () => {
	it("a sheet is a dialog named by the pane's label, focusable as a whole", () => {
		const { w } = pane("sheet", { side: "left" })
		const float = w.find(".rb-pane-float")
		expect(float.attributes("role")).toBe("dialog")
		expect(float.attributes("aria-label")).toBe("Build")
		expect(float.attributes("tabindex")).toBe("-1")
		expect(float.attributes("aria-modal")).toBeUndefined()
	})

	it("an overlay and the maximized pane are named regions", () => {
		const overlay = pane("overlay").w.find(".rb-pane-float")
		expect(overlay.attributes("role")).toBe("region")
		expect(overlay.attributes("aria-label")).toBe("Data")
		const max = pane("maximized").w.find(".rb-pane-float")
		expect(max.attributes("role")).toBe("region")
		expect(max.attributes("aria-label")).toBe("Data")
	})

	it("a rail a sheet covers is inert; otherwise it is not", async () => {
		const { w, covered } = pane("rail", { covered: true })
		expect(w.find(".rb-rail").attributes("inert")).toBeDefined()
		covered.value = false
		await nextTick()
		expect(w.find(".rb-rail").attributes("inert")).toBeUndefined()
	})
})

describe("resizablePane: focus a cover strands (RB-41)", () => {
	it("closing a sheet with its Close gone returns focus to the rail's Show", async () => {
		const { w, state } = pane("sheet")
		focusOn(w.find(".rb-float-close").element)
		expect(document.activeElement?.classList.contains("rb-float-close")).toBe(true)
		state.value = "rail"
		await settle()
		expect(document.activeElement).toBe(w.find(".rb-rail-icon").element)
	})

	it("opening a sheet with focus nowhere puts it on the sheet's Close", async () => {
		const { w, state } = pane("rail")
		blurAll()
		state.value = "sheet"
		await settle()
		expect(document.activeElement).toBe(w.find(".rb-pane-float .rb-float-close").element)
	})

	it("maximizing moves stranded focus to the pane's Restore; restoring brings it back to the docked one", async () => {
		const { w, state } = pane("docked")
		focusOn(w.find(".rb-pane-docked [data-rb-cover-focus]").element)
		state.value = "maximized"
		await settle()
		expect(document.activeElement).toBe(w.find(".rb-pane-float [data-rb-cover-focus]").element)
		state.value = "docked"
		await settle()
		expect(document.activeElement).toBe(w.find(".rb-pane-docked [data-rb-cover-focus]").element)
	})

	it("never takes focus that is somewhere else", async () => {
		const input = document.createElement("input")
		document.body.appendChild(input)
		const { state } = pane("rail")
		input.focus()
		state.value = "sheet"
		await settle()
		expect(document.activeElement).toBe(input)
	})

	it("an overlay never takes focus (the canvas stays live beside it)", async () => {
		const { w, state } = pane("rail")
		blurAll()
		state.value = "overlay"
		await settle()
		expect(w.find(".rb-pane-float").element.contains(document.activeElement)).toBe(false)
	})

	it("esc's own focus step wins: an opener focused in the same tick as the close keeps focus (closeOverlayByEscape)", async () => {
		// closeOverlayByEscape folds the pane, then queues a nextTick that focuses the card that opened it; the watcher's
		// own step comes after, finds focus set, and leaves it
		const opener = document.createElement("button")
		opener.textContent = "Open config"
		document.body.appendChild(opener)
		const { w, state } = pane("sheet", { side: "left" })
		focusOn(w.find(".rb-float-close").element)
		state.value = "rail"
		void nextTick(() => opener.focus())
		await settle()
		expect(document.activeElement).toBe(opener)
	})
})
