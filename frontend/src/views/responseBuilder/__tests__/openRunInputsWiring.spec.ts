/**
 * SH11, "Open Start · run inputs" through the builder itself (createBuilder.openRunInputs): from the Apps page it goes
 * back to the editor, switches to Run with the run inputs unfolded (the Run pane's "Runs on", the left pane; Start is
 * no longer selected for it), and focuses the customer field only once the editor is uncovered. Leaving the Apps page
 * is a router navigation, and until it lands the editor body is `inert` (focus() inside it does nothing): the host here
 * renders the field disabled while covered, which the focus skips the same way, so a focus taken before the route
 * changed would be lost.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { resetCatalog } from "@/components/responseBuilder/useCatalog"
import { createBuilder } from "../useBuilder"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	libraryItem: vi.fn(),
	validateGraph: vi.fn(),
	run: vi.fn(),
	runStatus: vi.fn(),
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	deleteLibrary: vi.fn(),
	alertContext: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
const nav = vi.hoisted(() => ({
	route: null as null | { query: Record<string, unknown> },
	/** Whether router.replace lands the navigation (false: a guard blocked it). */
	lands: true,
	replace: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] as string[] } })
}))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({
		options: { value: [] },
		loading: { value: false },
		load: () => Promise.resolve(),
		reload: () => Promise.resolve()
	})
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => ui.message,
	useDialog: () => ui.dialog
}))
vi.mock("vue-router", async () => {
	const { reactive: r } = await import("vue")
	const route = r({ query: {} as Record<string, unknown>, params: {}, path: "/response-builder", name: "ResponseBuilder", hash: "" })
	nav.route = route
	return {
		useRoute: () => route,
		useRouter: () => ({ replace: nav.replace, push: vi.fn(async () => {}), back: vi.fn() }),
		onBeforeRouteLeave: () => {}
	}
})

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null

/**
 * A host standing in for ResponseBuilder: the Run pane's run inputs (shown as RunPane shows them: in Run, unfolded when
 * `runInputsOpen` says so, else while there is no alert and no run to summarize) with the customer field, unusable
 * while the editor is covered.
 */
async function makeBuilder(opts: { lockedCustomer?: boolean } = {}): Promise<Builder> {
	const holder: { b: Builder | null } = { b: null }
	const Host = defineComponent({
		setup() {
			const b = createBuilder({ bodyRef: ref(null) })
			holder.b = b
			const inputsShown = () => b.mode.value === "run" && (b.runInputsOpen.value ?? (!b.alertSummary.value && !b.runId.value))
			return () =>
				h("div", { class: "rb-body", "data-covered": b.editorCovered.value ? "1" : "0" }, [
					inputsShown()
						? h("section", { class: "rb-run-inputs" }, [
								h("div", { "data-run-input": "customer" }, [
									h("input", { "data-test": "customer", disabled: b.editorCovered.value || !!opts.lockedCustomer })
								]),
								h("button", { "data-test": "first-button", disabled: b.editorCovered.value }, "Back")
							])
						: h("p", { "data-test": "no-inputs" }, b.mode.value === "run" ? "Runs on: one line" : "Add")
				])
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("no builder")
	return holder.b
}

async function settle() {
	await flushPromises()
	await nextTick()
	await nextTick()
	await nextTick()
}

beforeEach(() => {
	resetCatalog()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
	nav.lands = true
	nav.replace.mockReset()
	// a real router lands the navigation later (asynchronously), not inside replace()
	nav.replace.mockImplementation(({ query }: { query: Record<string, unknown> }) => {
		if (!nav.lands) return Promise.resolve()
		return new Promise<void>(resolve =>
			setTimeout(() => {
				if (nav.route) nav.route.query = query
				resolve()
			}, 20)
		)
	})
	if (nav.route) nav.route.query = {}
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	resetCatalog()
	vi.useRealTimers()
})

describe("openRunInputs (SH11)", () => {
	it("from the Apps page: leaves it, opens Run on its run inputs and focuses the customer field once the editor is uncovered", async () => {
		const b = await makeBuilder()
		if (nav.route) nav.route.query = { view: "apps", app: "shuffle" }
		await settle()
		expect(b.appsView.value).toBe(true)
		expect(b.editorCovered.value).toBe(true)
		expect(b.mode.value).toBe("build")

		b.openRunInputs()
		expect(b.mode.value).toBe("run")
		expect(b.runInputsOpen.value).toBe(true)
		// the inputs are the Run pane's now: Start isn't selected for them
		expect(b.selectedId.value).toBeNull()
		expect(nav.replace).toHaveBeenCalledTimes(1)
		// the route hasn't changed yet: the editor is still covered and nothing is focused
		await nextTick()
		await nextTick()
		expect(b.editorCovered.value).toBe(true)
		expect(document.activeElement?.getAttribute("data-test")).not.toBe("customer")

		await new Promise(r => setTimeout(r, 40))
		await settle()
		expect(b.appsView.value).toBe(false)
		expect(b.editorCovered.value).toBe(false)
		expect(b.mode.value).toBe("run")
		expect(b.ws.leftState.value).not.toBe("rail")
		expect(wrapper?.find("[data-test=customer]").exists()).toBe(true)
		expect(document.activeElement?.getAttribute("data-test")).toBe("customer")
	})

	it("from the editor: opens Run on its run inputs and focuses the customer field without navigating", async () => {
		const b = await makeBuilder()
		expect(b.editorCovered.value).toBe(false)
		expect(wrapper?.find("[data-test=customer]").exists()).toBe(false)
		b.openRunInputs()
		await settle()
		expect(nav.replace).not.toHaveBeenCalled()
		expect(b.mode.value).toBe("run")
		expect(b.runInputsOpen.value).toBe(true)
		expect(b.selectedId.value).toBeNull()
		expect(b.ws.leftState.value).not.toBe("rail")
		expect(document.activeElement?.getAttribute("data-test")).toBe("customer")
	})

	it("in Run with the inputs folded to their line (as after a launch): unfolds them and focuses the customer field", async () => {
		const b = await makeBuilder()
		b.setMode("run")
		b.runInputsOpen.value = false
		b.ws.collapse("left")
		await settle()
		expect(wrapper?.find("[data-test=customer]").exists()).toBe(false)
		expect(wrapper?.find("[data-test=no-inputs]").text()).toBe("Runs on: one line")
		b.openRunInputs()
		await settle()
		expect(b.mode.value).toBe("run")
		expect(b.runInputsOpen.value).toBe(true)
		expect(b.ws.leftState.value).not.toBe("rail")
		expect(document.activeElement?.getAttribute("data-test")).toBe("customer")
	})

	it("leaves the selection alone: Start is not selected for the inputs", async () => {
		const b = await makeBuilder()
		b.selectedId.value = b.END_ID
		b.openRunInputs()
		await settle()
		expect(b.selectedId.value).toBe(b.END_ID)
		expect(b.runInputsOpen.value).toBe(true)
	})

	it("a locked customer field: focus goes to the run inputs' first control, never left on <body>", async () => {
		const b = await makeBuilder({ lockedCustomer: true })
		b.openRunInputs()
		await settle()
		expect(document.activeElement?.getAttribute("data-test")).toBe("first-button")
	})

	it("a navigation that never lands leaves no watcher behind: a later uncover doesn't steal focus", async () => {
		nav.lands = false
		const b = await makeBuilder()
		vi.useFakeTimers()
		if (nav.route) nav.route.query = { view: "apps" }
		await nextTick()
		b.openRunInputs()
		await nextTick()
		expect(b.editorCovered.value).toBe(true)
		vi.advanceTimersByTime(6000)
		if (nav.route) nav.route.query = {}
		await nextTick()
		await nextTick()
		await nextTick()
		expect(b.editorCovered.value).toBe(false)
		expect(document.activeElement?.getAttribute("data-test")).not.toBe("customer")
	})
})
