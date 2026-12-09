/**
 * RB-14: AlertLink turns an alert id into a real link to CoPilot's alert page (useNavigation's alert route): its href is
 * the router's own, a plain click navigates in the app (router.push, the default prevented), a modified or middle click
 * is left to the browser (a new tab). Without a router, with a router that has no alert page, or with an id that is not
 * a positive whole number, it is plain text.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import AlertLink from "../AlertLink.vue"

const Blank = defineComponent({ setup: () => () => h("div") })

function makeRouter(withAlertPage = true) {
	return createRouter({
		history: createMemoryHistory(),
		routes: [
			{ path: "/", name: "Home", component: Blank },
			...(withAlertPage ? [{ path: "/incident-management/alerts/:id", name: "IncidentManagement-Alert", component: Blank }] : [])
		]
	})
}

function click(el: Element, init: MouseEventInit = {}): boolean {
	// true when the default was NOT prevented by the link (the browser would follow it itself); read after the link's own
	// handler, then prevented here so jsdom never tries to navigate the test document
	let followed = false
	const read = (e: Event) => {
		followed = !e.defaultPrevented
		e.preventDefault()
	}
	document.addEventListener("click", read, { once: true })
	el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, ...init }))
	return followed
}

describe("alertLink (RB-14)", () => {
	it("renders a real link to the alert page, with the router's own href", async () => {
		const router = makeRouter()
		await router.push("/")
		const w = mount(AlertLink, { props: { alertId: 42 }, global: { plugins: [router] } })
		const a = w.find("a[data-test=alert-link]")
		expect(a.exists()).toBe(true)
		expect(a.attributes("href")).toBe(router.resolve({ name: "IncidentManagement-Alert", params: { id: "42" } }).href)
		expect(a.text()).toBe("Alert #42")
		expect(a.attributes("aria-label")).toBe("Open alert #42")
		w.unmount()
	})

	it("shows its slot as the link text", async () => {
		const router = makeRouter()
		const w = mount(AlertLink, { props: { alertId: 7 }, slots: { default: "#7" }, global: { plugins: [router] } })
		expect(w.find("a").text()).toBe("#7")
		w.unmount()
	})

	it("a plain click navigates in the app and prevents the default; ctrl, meta, shift and middle clicks don't", async () => {
		const router = makeRouter()
		await router.push("/")
		const push = vi.spyOn(router, "push")
		const w = mount(AlertLink, { props: { alertId: 42 }, global: { plugins: [router] }, attachTo: document.body })
		const a = w.find("a").element
		expect(click(a, { ctrlKey: true })).toBe(true)
		expect(click(a, { metaKey: true })).toBe(true)
		expect(click(a, { shiftKey: true })).toBe(true)
		expect(click(a, { button: 1 })).toBe(true)
		expect(push).not.toHaveBeenCalled()
		expect(click(a)).toBe(false)
		expect(push).toHaveBeenCalledTimes(1)
		await flushPromises()
		expect(router.currentRoute.value.name).toBe("IncidentManagement-Alert")
		expect(router.currentRoute.value.params.id).toBe("42")
		w.unmount()
	})

	it("is plain text without a router", () => {
		const w = mount(AlertLink, { props: { alertId: 42 } })
		expect(w.find("a").exists()).toBe(false)
		expect(w.text()).toBe("Alert #42")
		w.unmount()
	})

	it("is plain text when the router has no alert page", () => {
		const warn = vi.spyOn(console, "warn").mockImplementation(() => {})
		const w = mount(AlertLink, { props: { alertId: 42 }, global: { plugins: [makeRouter(false)] } })
		expect(w.find("a").exists()).toBe(false)
		expect(w.text()).toBe("Alert #42")
		w.unmount()
		warn.mockRestore()
	})

	it("is plain text for an id that is not a positive whole number", () => {
		const router = makeRouter()
		for (const id of [1.5, 0, -3, Number.NaN]) {
			const w = mount(AlertLink, { props: { alertId: id }, global: { plugins: [router] } })
			expect(w.find("a").exists()).toBe(false)
			w.unmount()
		}
	})
})
