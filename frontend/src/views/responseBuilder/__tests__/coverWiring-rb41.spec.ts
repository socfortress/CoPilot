/**
 * RB-41 review, on a real builder (createBuilder, not a mocked context): while a sheet or the maximized Data pane hides
 * the canvas, no key changes it unseen. Backspace on the document deletes nothing (the builder's own handler; PB-11: Vue
 * Flow's key is always off, pinned by appsPageDeleteKey.spec.ts), and Ctrl+Z restores nothing; both work again
 * once the canvas shows. The shell's cover wiring (the inert canvas, the Build sheet's scrim closing it, focus back on
 * the rail) is mounted here as ResponseBuilder.vue writes it (pinned on its source by workspace-cover-rb41.spec.ts),
 * around the real ResizablePane and the real workspace.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { Component } from "vue"
import type { PlaybookDetail } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, provide, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import ResizablePane from "@/components/responseBuilder/ResizablePane.vue"
import { floatCover } from "@/components/responseBuilder/workspace"
import { BuilderKey, createBuilder } from "../useBuilder"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	libraryItem: vi.fn(),
	validateGraph: vi.fn(),
	run: vi.fn(),
	runStatus: vi.fn(),
	runs: vi.fn(),
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	alertContext: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", canRespond: true, isAdmin: true, $onAction: () => () => {} }) }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({ useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] } }) }))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({ options: { value: [] }, loading: { value: false }, load: () => Promise.resolve(), reload: () => Promise.resolve() })
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => ui.message,
	useDialog: () => ui.dialog
}))
vi.mock("vue-router", async () => {
	const { reactive: r } = await import("vue")
	const route = r({ query: {} as Record<string, unknown>, params: {}, path: "/response-builder", name: "ResponseBuilder", hash: "" })
	return {
		useRoute: () => route,
		useRouter: () => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}) }),
		onBeforeRouteLeave: () => {}
	}
})
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
	// a phone-sized window: the panes open as full-height sheets over the canvas
	vi.stubGlobal("innerWidth", 600)
})
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>

function saved(): PlaybookDetail {
	return {
		id: "12",
		name: "Mine",
		description: "",
		tags: [],
		customer_code: "acme",
		enabled: true,
		is_template: false,
		node_count: 2,
		created_by: "ana",
		updated_at: null,
		graph: {
			nodes: [
				{ id: "case", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} },
				{ id: "cm", type: "alert_comment", position: { x: 640, y: 150 }, inputs: { body: "Hello" } }
			],
			edges: [{ source: "case", target: "cm" }]
		}
	}
}

let wrapper: VueWrapper | null = null

/** The builder with ResponseBuilder.vue's cover wiring: the two panes, the canvas section and the Build sheet's scrim. */
async function mountShell(): Promise<{ b: Builder; w: VueWrapper }> {
	const holder: { b?: Builder } = {}
	const Host = defineComponent({
		setup() {
			const b = createBuilder({ bodyRef: ref(null) })
			holder.b = b
			provide(BuilderKey, b)
			const ws = b.ws
			const cover = computed(() => floatCover(ws.leftState.value, ws.rightState.value))
			function closeCoveringSheet() {
				const side = cover.value.scrim
				if (side) ws.collapse(side)
			}
			const content = (name: string) => () => h("div", { class: `content-${name}` }, [h("button", { class: `inside-${name}` }, name)])
			return () =>
				h("div", { class: "rb-body" }, [
					h(
						ResizablePane as Component,
						{ side: "left", pane: ws.left, state: ws.leftState.value, ws, covered: cover.value.coveredRail === "left", icon: "carbon:add-alt", label: "Build" },
						{ default: content("build") }
					),
					h("section", { class: "rb-canvas", inert: cover.value.canvas || undefined }, [h("button", { class: "canvas-button" }, "Fit")]),
					h(
						ResizablePane as Component,
						{
							side: "right",
							pane: ws.right,
							state: ws.rightState.value,
							ws,
							covered: cover.value.coveredRail === "right",
							icon: "carbon:data-view-alt",
							label: "Data"
						},
						{ default: content("data") }
					),
					cover.value.scrim
						? h("div", { class: "rb-scrim", "data-testid": "rb-scrim", style: { left: `${cover.value.scrimLeft}px` }, onClick: closeCoveringSheet })
						: null
				])
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("the builder did not mount")
	const b = holder.b
	await b.loadPlaybook("12")
	await flushPromises()
	expect(b.nodes.value.length).toBe(2)
	expect(b.ws.mode.value).toBe("sheet")
	return { b, w: wrapper }
}

function press(key: string, init: KeyboardEventInit = {}) {
	window.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init }))
}
function blurAll() {
	const a = document.activeElement
	if (a instanceof HTMLElement) a.blur()
}
async function settle() {
	await flushPromises()
	await nextTick()
	await nextTick()
}

beforeEach(() => {
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runs.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.libraryItem.mockImplementation(async () => ({ data: { success: true, playbook: saved() } }))
	// nothing here may reach a real endpoint
	api.run.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
})

describe("no key changes a canvas a sheet hides (RB-41 review)", () => {
	it("backspace with a block selected deletes nothing under the Data sheet, and deletes it once the sheet closes", async () => {
		const { b } = await mountShell()
		b.selectedId.value = "cm"
		b.ws.expand("right")
		await settle()
		expect(b.ws.rightState.value).toBe("sheet")
		expect(b.canvasCovered.value).toBe(true)
		// focus where a cover leaves it: on the sheet's own controls
		const inside = document.querySelector<HTMLElement>(".rb-pane-float .inside-data")
		inside?.focus()
		press("Backspace")
		blurAll()
		press("Backspace")
		press("Delete")
		await settle()
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["case", "cm"])
		// the control: the sheet closed, the same key deletes the selected block
		b.ws.collapse("right")
		await settle()
		expect(b.canvasCovered.value).toBe(false)
		blurAll()
		press("Backspace")
		await settle()
		expect(b.nodes.value.map(n => n.id)).toEqual(["case"])
	})

	it("ctrl+Z restores nothing while the Build sheet hides the canvas, and does once it closes", async () => {
		const { b } = await mountShell()
		b.selectedId.value = "cm"
		blurAll()
		press("Backspace")
		await settle()
		expect(b.nodes.value.map(n => n.id)).toEqual(["case"])
		b.ws.expand("left")
		await settle()
		expect(b.canvasCovered.value).toBe(true)
		blurAll()
		press("z", { ctrlKey: true })
		await settle()
		expect(b.nodes.value.map(n => n.id)).toEqual(["case"])
		b.ws.collapse("left")
		await settle()
		blurAll()
		press("z", { ctrlKey: true })
		await settle()
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["case", "cm"])
	})
})

describe("the shell's cover wiring (RB-41 review)", () => {
	it("the Build sheet makes the canvas and the Data rail inert; its scrim closes it and focus returns to the Build rail", async () => {
		const { b, w } = await mountShell()
		const canvas = () => w.find("section.rb-canvas")
		expect(canvas().attributes("inert")).toBeUndefined()
		expect(w.find("[data-testid=rb-scrim]").exists()).toBe(false)
		b.ws.expand("left")
		await settle()
		expect(b.ws.leftState.value).toBe("sheet")
		expect(canvas().attributes("inert")).toBeDefined()
		expect(w.find(".rb-rail.rb-rail-right").attributes("inert")).toBeDefined()
		const sheet = w.find(".rb-pane-float")
		expect(sheet.attributes("role")).toBe("dialog")
		// focus moved into the sheet as it covered the canvas (it was nowhere)
		expect(sheet.element.contains(document.activeElement)).toBe(true)
		const scrim = w.find("[data-testid=rb-scrim]")
		expect(scrim.exists()).toBe(true)
		expect((scrim.element as HTMLElement).style.left).toBe("0px")
		await scrim.trigger("click")
		await settle()
		expect(b.ws.leftState.value).toBe("rail")
		expect(canvas().attributes("inert")).toBeUndefined()
		expect(w.find("[data-testid=rb-scrim]").exists()).toBe(false)
		expect(document.activeElement).toBe(w.find(".rb-rail.rb-rail-left .rb-rail-icon").element)
	})

	it("the Data sheet makes the canvas inert, leaves the Build rail usable and has no scrim", async () => {
		const { b, w } = await mountShell()
		b.ws.expand("right")
		await settle()
		expect(w.find("section.rb-canvas").attributes("inert")).toBeDefined()
		expect(w.find(".rb-rail.rb-rail-left").attributes("inert")).toBeUndefined()
		expect(w.find("[data-testid=rb-scrim]").exists()).toBe(false)
	})
})
