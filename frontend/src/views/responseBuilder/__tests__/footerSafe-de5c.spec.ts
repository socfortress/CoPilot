/**
 * DE-5c: the builder ends above CoPilot's page footer. footerSafe.ts measures the layout's footer (read only: the layout
 * and the footer are never edited or hidden) and ResponseBuilder.vue subtracts it, with the toolbar, from its height.
 * Also pins the owner's UI fixes this change must keep: `.rb-canvas--empty` three times, no edge-click listener (which
 * would make the spine and the data links clickable), and TerminalNode's 12px radius.
 */
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import terminalSrc from "@/components/responseBuilder/TerminalNode.vue?raw"
import { APP_FOOTER_SELECTOR, findAppFooter, footerHeight, useFooterSafeArea } from "../footerSafe"
import viewSrc from "../ResponseBuilder.vue?raw"

/** The vertical layout's shape: #app-main > (scroll content) > [#app-view > page root, footer.footer]. */
function layout(withFooter = true, withMain = true) {
	const main = document.createElement("div")
	if (withMain) main.id = "app-main"
	const content = document.createElement("div")
	const view = document.createElement("div")
	view.id = "app-view"
	const root = document.createElement("div")
	root.className = "rb"
	view.appendChild(root)
	content.appendChild(view)
	main.appendChild(content)
	let footer: HTMLElement | null = null
	if (withFooter) {
		footer = document.createElement("footer")
		footer.className = "footer py-4"
		content.appendChild(footer)
	}
	document.body.appendChild(main)
	return { main, content, view, root, footer }
}

function setHeight(el: HTMLElement, h: number) {
	Object.defineProperty(el, "offsetHeight", { configurable: true, get: () => h })
}

describe("footerHeight", () => {
	it("is 0 for no footer or no usable height, else the height rounded up", () => {
		expect(footerHeight(null)).toBe(0)
		expect(footerHeight(undefined)).toBe(0)
		expect(footerHeight({ offsetHeight: 0 })).toBe(0)
		expect(footerHeight({ offsetHeight: Number.NaN })).toBe(0)
		expect(footerHeight({ offsetHeight: -4 })).toBe(0)
		expect(footerHeight({ offsetHeight: 52.4 })).toBe(53)
		expect(footerHeight({ offsetHeight: 53 })).toBe(53)
	})
})

describe("findAppFooter", () => {
	afterEach(() => {
		document.body.innerHTML = ""
	})
	it("finds the layout's footer from the page root", () => {
		const { root, footer } = layout()
		expect(APP_FOOTER_SELECTOR).toBe("footer.footer")
		expect(findAppFooter(root)).toBe(footer)
	})
	it("is null outside the vertical layout (the blank layout has no #app-main) or with the footer off", () => {
		expect(findAppFooter(layout(true, false).root)).toBeNull()
		document.body.innerHTML = ""
		expect(findAppFooter(layout(false).root)).toBeNull()
		expect(findAppFooter(null)).toBeNull()
	})
})

describe("useFooterSafeArea", () => {
	let observers: { cb: () => void; observed: Element[]; disconnected: boolean }[] = []
	class FakeResizeObserver {
		rec: { cb: () => void; observed: Element[]; disconnected: boolean }
		constructor(cb: () => void) {
			this.rec = { cb, observed: [], disconnected: false }
			observers.push(this.rec)
		}

		observe(el: Element) {
			this.rec.observed.push(el)
		}

		unobserve(el: Element) {
			this.rec.observed = this.rec.observed.filter(x => x !== el)
		}

		disconnect() {
			this.rec.disconnected = true
			this.rec.observed = []
		}
	}
	beforeEach(() => {
		observers = []
		vi.stubGlobal("ResizeObserver", FakeResizeObserver)
	})
	afterEach(() => {
		vi.unstubAllGlobals()
		document.body.innerHTML = ""
	})

	function mountIn(root: HTMLElement) {
		const out: { px: { value: number } | null } = { px: null }
		const Host = defineComponent({
			setup() {
				const rootRef = ref<HTMLElement | null>(null)
				out.px = useFooterSafeArea(rootRef)
				return () => h("div", { ref: rootRef, class: "rb-host" })
			}
		})
		const wrapper = mount(Host, { attachTo: root })
		if (!out.px) throw new Error("no ref")
		return { wrapper, px: out.px }
	}

	it("reports the footer's height, follows its resize and its removal, and disconnects on unmount", async () => {
		const { root, content, footer } = layout()
		if (!footer) throw new Error("no footer")
		setHeight(footer, 52.4)
		const { wrapper, px } = mountIn(root)
		expect(px.value).toBe(53)
		expect(observers).toHaveLength(1)
		expect(observers[0].observed).toContain(footer)

		// the footer wraps on a narrow window
		setHeight(footer, 76)
		observers[0].cb()
		expect(px.value).toBe(76)

		// the footer is switched off (its v-if): the MutationObserver on its parent sees it go
		content.removeChild(footer)
		await nextTick()
		await new Promise(resolve => setTimeout(resolve, 0))
		expect(px.value).toBe(0)
		expect(observers[0].observed).not.toContain(footer)

		// and back on
		const again = document.createElement("footer")
		again.className = "footer"
		setHeight(again, 40)
		content.appendChild(again)
		await new Promise(resolve => setTimeout(resolve, 0))
		expect(px.value).toBe(40)
		expect(observers[0].observed).toContain(again)

		wrapper.unmount()
		expect(observers[0].disconnected).toBe(true)
	})

	it("is 0 with no footer and outside the vertical layout", () => {
		expect(mountIn(layout(false).root).px.value).toBe(0)
		document.body.innerHTML = ""
		expect(mountIn(layout(true, false).root).px.value).toBe(0)
	})
})

describe("responseBuilder.vue sizes itself above the footer (DE-5c)", () => {
	const rbBlock = viewSrc.match(/\n\.rb \{[\s\S]*?\n\}/)?.[0] ?? ""

	it("the page height subtracts the toolbar and the measured footer, never a fixed 120px", () => {
		expect(rbBlock).toContain("var(--toolbar-height")
		expect(rbBlock).toContain("var(--rb-footer-h")
		// a floor a 1280x720 laptop (about 460px left for the builder) still fits under
		expect(rbBlock).toContain("min-height: 400px")
		expect(viewSrc).not.toContain("100vh - 120px")
	})

	it("the root binds the measured footer height", () => {
		expect(viewSrc).toMatch(/<div ref="rootRef" class="rb rb-scope" :style="footerSafeStyle">/)
		expect(viewSrc).toContain("useFooterSafeArea(rootRef)")
		expect(viewSrc).toMatch(/"--rb-footer-h": `\$\{footerPx\.value\}px`/)
	})

	it("keeps the empty-canvas rule three times and adds no edge-click listener to VueFlow", () => {
		expect(viewSrc.split("rb-canvas--empty").length - 1).toBe(3)
		const vueFlowTag = viewSrc.match(/<VueFlow\b[^>]*>/)?.[0] ?? ""
		expect(vueFlowTag).not.toBe("")
		expect(vueFlowTag).not.toContain("edge-click")
	})

	it("terminalNode is the Console look's pill: 30px high with 15px corners (no dome)", () => {
		const block = terminalSrc.match(/\n\.tn-pill \{[\s\S]*?\n\}/)?.[0] ?? ""
		expect(block).toContain("min-height: 30px")
		expect(block).toContain("border-radius: 15px")
		expect(terminalSrc).not.toContain("999px")
	})
})
