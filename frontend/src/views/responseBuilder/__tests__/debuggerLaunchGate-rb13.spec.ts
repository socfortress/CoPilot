/**
 * RB-13 end to end: the Debugger's Run, mounted on a real builder (createBuilder, not a mocked context), goes through
 * the very launch gate the top bar's Launch uses. A live server error opens "The server will refuse this launch" and
 * launches nothing; unresolved warnings open "Launch with unresolved issues?" and launch only once confirmed; a clean
 * canvas launches at once. Dry run keeps no issue gate (it executes nothing).
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookDetail } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, provide, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import DebuggerPanel from "@/components/responseBuilder/DebuggerPanel.vue"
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

/** A saved playbook of two blocks this CoPilot offers (case_from_alert -> alert_comment), put on the canvas by a load. */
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

function answer(severity: "error" | "warning") {
	return {
		valid: severity !== "error",
		message: "The playbook has 1 issue.",
		issues: [{ code: "query_too_long", message: "This query is too long.", severity, node_id: "cm", input: "body" }]
	}
}

interface WarnOpts {
	title: string
	positiveText?: string
	negativeText?: string
	onPositiveClick?: () => void
}

let wrapper: VueWrapper | null = null

async function mountDebugger(): Promise<{ b: Builder; w: VueWrapper }> {
	const holder: { b?: Builder } = {}
	const Host = defineComponent({
		setup() {
			const b = createBuilder({ bodyRef: ref(null) })
			holder.b = b
			provide(BuilderKey, b)
			return () => h(DebuggerPanel, { variant: "debugger" })
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("the builder did not mount")
	const b = holder.b
	await b.loadPlaybook("12")
	await flushPromises()
	expect(b.nodes.value.length).toBe(2)
	return { b, w: wrapper }
}

function lastWarning(): WarnOpts {
	const calls = ui.dialog.warning.mock.calls
	return calls[calls.length - 1][0] as WarnOpts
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
	// a launch that never answers: nothing here may reach a real endpoint, and the run stays in flight
	api.run.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe("the Debugger's Run through the real launch gate (RB-13)", () => {
	it("a live server error says the server will refuse it, offers Validate / Review, and launches nothing", async () => {
		const { b, w } = await mountDebugger()
		api.validateGraph.mockResolvedValue({ data: answer("error") })
		await b.validateNow()
		ui.dialog.warning.mockClear()
		await w.find('[data-test="run"]').trigger("click")
		await flushPromises()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		const d = lastWarning()
		expect(d.title).toBe("The server will refuse this launch")
		expect(d.positiveText).toBe("Validate again")
		expect(d.negativeText).toBe("Review")
		expect(api.run).not.toHaveBeenCalled()
	})

	it("unresolved warnings ask 'Launch with unresolved issues?' and launch only once confirmed", async () => {
		const { b, w } = await mountDebugger()
		api.validateGraph.mockResolvedValue({ data: answer("warning") })
		await b.validateNow()
		expect(b.issueCount.value).toBeGreaterThan(0)
		ui.dialog.warning.mockClear()
		await w.find('[data-test="run"]').trigger("click")
		await flushPromises()
		const d = lastWarning()
		expect(d.title).toBe("Launch with unresolved issues?")
		expect(d.positiveText).toBe("Launch anyway")
		expect(api.run).not.toHaveBeenCalled()
		d.onPositiveClick?.()
		await flushPromises()
		expect(api.run).toHaveBeenCalledTimes(1)
	})

	it("dry run keeps no issue gate: it asks nothing and starts a dry run", async () => {
		const { b, w } = await mountDebugger()
		api.validateGraph.mockResolvedValue({ data: answer("error") })
		await b.validateNow()
		ui.dialog.warning.mockClear()
		await w.find('[data-test="dry-run"]').trigger("click")
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.run).toHaveBeenCalledTimes(1)
	})
})
