/**
 * RB-20 in the Debugger: the log's All/Selected/Problems filters and its Wrap/Follow toggles say their state with
 * aria-pressed (not only the "on" class); the "Recent runs" label names its select (aria-labelledby) and the
 * "Test against alert #" label names its input (for/id), with ids unique per panel instance.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

function ctx() {
	return {
		runId: ref(null),
		runStatus: ref(null),
		runNodes: ref([]),
		nodeLabels: ref({}),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref([{ id: "a" }]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref<number | null>(null),
		runLog: ref([]),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		launchGuarded: vi.fn(),
		running: ref(false),
		testAgainstAlert: vi.fn(),
		clearAlert: vi.fn(),
		alertLoading: ref(false),
		alertLoadingId: ref<number | null>(null),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref(null)
	}
}

const mounted: VueWrapper[] = []
async function render() {
	const w = mount(DebuggerPanel, { props: { variant: "runlog" }, global: { provide: { [BuilderKey]: ctx() } }, attachTo: document.body })
	mounted.push(w)
	await flushPromises()
	return w
}
afterAll(() => mounted.forEach(w => w.unmount()))

function toolButton(w: VueWrapper, label: string) {
	const b = w.findAll(".rb-log-tools button").find(x => x.text() === label)
	if (!b) throw new Error(`no ${label} button`)
	return b
}

describe("debuggerPanel accessibility (RB-20)", () => {
	it("the log filters say which one is pressed, and follow the pick", async () => {
		const w = await render()
		const group = w.find(".rb-log-filters")
		expect(group.attributes("role")).toBe("group")
		expect(group.attributes("aria-label")).toBe("Show in the log")
		const filters = group.findAll(".rb-log-fbtn")
		expect(filters.map(f => f.text())).toEqual(["All", "Problems"])
		expect(filters.map(f => f.attributes("aria-pressed"))).toEqual(filters.map((_, i) => (i === 0 ? "true" : "false")))
		await filters[1].trigger("click")
		expect(filters.map(f => f.attributes("aria-pressed"))).toEqual(filters.map((_, i) => (i === 1 ? "true" : "false")))
		expect(filters[1].classes()).toContain("on")
	})

	it("wrap and Follow say whether they are on, and flip when clicked", async () => {
		const w = await render()
		for (const label of ["Wrap", "Follow"]) {
			const b = toolButton(w, label)
			expect(b.attributes("aria-pressed")).toBe("true")
			await b.trigger("click")
			expect(toolButton(w, label).attributes("aria-pressed")).toBe("false")
			await toolButton(w, label).trigger("click")
			expect(toolButton(w, label).attributes("aria-pressed")).toBe("true")
		}
	})

	it("the alert number's label names its field, with ids unique per panel", async () => {
		// two panels in one app (useId is unique per app, as in the builder)
		const Two = defineComponent({ setup: () => () => h("div", [h(DebuggerPanel, { variant: "run" }), h(DebuggerPanel, { variant: "run" })]) })
		const w = mount(Two, { global: { provide: { [BuilderKey]: ctx() } }, attachTo: document.body })
		mounted.push(w)
		await flushPromises()
		const panels = w.findAllComponents(DebuggerPanel)
		expect(panels).toHaveLength(2)
		const ids = panels.map(p => {
			const forId = p.findAll("label.rb-dbg-lbl").find(l => l.text() === "Run on alert #")?.attributes("for")
			expect(forId).toBeTruthy()
			expect(p.find(".rb-dbg-test-id input").attributes("id")).toBe(forId)
			expect(w.element.querySelectorAll(`[id="${forId}"]`)).toHaveLength(1)
			return forId
		})
		expect(new Set(ids).size).toBe(ids.length)
	})
})
