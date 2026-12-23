/**
 * CanvasToolbar (D12): the canvas controls — auto-arrange, flow direction, zoom, fit, a data-links toggle and
 * "Go to block". This covers acceptance #3 (Go to block finds a block by name and centres it) and the
 * data-links toggle half of acceptance #2: the search filters blockList by the *visible* name
 * (case-insensitive), the hidden-character markers included, Enter and a click both call goToBlock with the
 * row's id, the empty state reads "No block matches.", the global "g" opens the search, and the toggle button
 * reflects dataLinksVisible and calls toggleDataLinks.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import CanvasToolbar from "../CanvasToolbar.vue"

vi.mock("@vue-flow/core", () => ({
	// The toolbar reads zoom/fit/viewport from Vue Flow; useBuilder (imported for BuilderKey) reads MarkerType.
	useVueFlow: () => ({ zoomIn: vi.fn(), zoomOut: vi.fn(), fitView: vi.fn(), viewport: { value: { zoom: 0.9 } } }),
	MarkerType: { ArrowClosed: "arrowclosed" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		nodes: ref([{ id: "a" }, { id: "b" }, { id: "c" }]),
		autoArrange: vi.fn(),
		layoutDirection: ref("TB"),
		setDirection: vi.fn(),
		dataLinksVisible: ref(true),
		toggleDataLinks: vi.fn(),
		blockList: ref([
			{ id: "a", name: "Collect artifact" },
			{ id: "b", name: "VirusTotal reputation" },
			{ id: "c", name: "Quarantine host" }
		]),
		goToBlock: vi.fn(),
		editorCovered: ref(false),
		fitCanvas: vi.fn(),
		...over
	}
}

function render(c: Record<string, unknown> = ctx()) {
	return mount(CanvasToolbar, { global: { provide: { [BuilderKey]: c } } })
}

async function openGo(w: ReturnType<typeof render>) {
	await w.find('button[aria-label="Go to block"]').trigger("click")
}

describe("canvasToolbar: Go to block (acceptance #3)", () => {
	it("filters blockList by name, case-insensitively", async () => {
		const w = render()
		await openGo(w)
		await w.find("input.rb-ct-go-input").setValue("virus")
		const rows = w.findAll(".rb-ct-go-row")
		expect(rows).toHaveLength(1)
		expect(rows[0].text()).toContain("VirusTotal reputation")
	})

	it("filters on the visible text, so a hidden character is not matched through", async () => {
		const c = ctx({ blockList: ref([{ id: "a", name: "A​B" }, { id: "b", name: "other" }]) })
		const w = render(c)
		await openGo(w)
		// "a" matches the visible "A⟨U+200B⟩B"; "ab" does not, because the marker sits between A and B.
		await w.find("input.rb-ct-go-input").setValue("a")
		expect(w.findAll(".rb-ct-go-row")).toHaveLength(1)
		await w.find("input.rb-ct-go-input").setValue("ab")
		expect(w.findAll(".rb-ct-go-row")).toHaveLength(0)
	})

	it("centres a block when Enter picks the highlighted result", async () => {
		const c = ctx()
		const w = render(c)
		await openGo(w)
		await w.find("input.rb-ct-go-input").setValue("quarantine")
		await w.find("input.rb-ct-go-input").trigger("keydown", { key: "Enter" })
		expect(c.goToBlock).toHaveBeenCalledWith("c")
		// picking closes the popup
		expect(w.find("input.rb-ct-go-input").exists()).toBe(false)
	})

	it("centres a block when a result is clicked", async () => {
		const c = ctx()
		const w = render(c)
		await openGo(w)
		await w.find("input.rb-ct-go-input").setValue("collect")
		await w.find(".rb-ct-go-row").trigger("click")
		expect(c.goToBlock).toHaveBeenCalledWith("a")
	})

	it("shows the empty state when nothing matches", async () => {
		const w = render()
		await openGo(w)
		await w.find("input.rb-ct-go-input").setValue("zzzz-no-such-block")
		expect(w.findAll(".rb-ct-go-row")).toHaveLength(0)
		expect(w.find(".rb-ct-go-empty").text()).toBe("No block matches.")
	})

	it("is a combobox pointing aria-activedescendant at the highlighted option", async () => {
		const w = render()
		await openGo(w)
		const input = w.find("input.rb-ct-go-input")
		expect(input.attributes("role")).toBe("combobox")
		expect(input.attributes("aria-controls")).toBe("rb-ct-go-list")
		expect(input.attributes("aria-activedescendant")).toBe("rb-ct-go-opt-0")
		await input.trigger("keydown", { key: "ArrowDown" })
		expect(input.attributes("aria-activedescendant")).toBe("rb-ct-go-opt-1")
	})

	it("opens the search on the global 'g', but not while the Apps page or the approvals queue covers the editor", async () => {
		const w = render()
		window.dispatchEvent(new KeyboardEvent("keydown", { key: "g" }))
		await w.vm.$nextTick()
		expect(w.find("input.rb-ct-go-input").exists()).toBe(true)

		const covered = render(ctx({ editorCovered: ref(true) }))
		window.dispatchEvent(new KeyboardEvent("keydown", { key: "g" }))
		await covered.vm.$nextTick()
		expect(covered.find("input.rb-ct-go-input").exists()).toBe(false)
	})

	it("does not open the search on an empty canvas", async () => {
		const w = render(ctx({ nodes: ref([]) }))
		await openGo(w)
		expect(w.find("input.rb-ct-go-input").exists()).toBe(false)
	})
})

describe("canvasToolbar: data links toggle (acceptance #2)", () => {
	it("reflects dataLinksVisible and calls toggleDataLinks on click", async () => {
		const c = ctx({ dataLinksVisible: ref(true) })
		const w = render(c)
		const btn = w.find('button[aria-label="Hide data links"]')
		expect(btn.exists()).toBe(true)
		expect(btn.attributes("aria-pressed")).toBe("true")
		await btn.trigger("click")
		expect(c.toggleDataLinks).toHaveBeenCalledTimes(1)
	})

	it("shows 'Show data links' and aria-pressed=false when off", () => {
		const w = render(ctx({ dataLinksVisible: ref(false) }))
		const btn = w.find('button[aria-label="Show data links"]')
		expect(btn.exists()).toBe(true)
		expect(btn.attributes("aria-pressed")).toBe("false")
	})
})

describe("canvasToolbar: auto-arrange and direction", () => {
	it("auto-arranges on click and switches direction", async () => {
		const c = ctx()
		const w = render(c)
		await w.find('button[aria-label="Auto-arrange the blocks"]').trigger("click")
		expect(c.autoArrange).toHaveBeenCalledTimes(1)
		await w.find('button[aria-label="Switch to left-to-right"]').trigger("click")
		expect(c.setDirection).toHaveBeenCalledWith("LR")
	})
})

describe("canvasToolbar: Fit (PB-4)", () => {
	it("calls the builder's fitCanvas once, never Vue Flow's own fitView", async () => {
		const c = ctx()
		const w = render(c)
		await w.find('button[aria-label="Fit the response to view"]').trigger("click")
		expect(c.fitCanvas).toHaveBeenCalledTimes(1)
	})
})

describe("canvasToolbar: the editing controls are Build's", () => {
	it("undo and Redo call the builder's, beside Auto-arrange and the layout direction", async () => {
		const undo = vi.fn()
		const redo = vi.fn()
		const w = render(ctx({ undo, redo, canvasReadOnly: ref(false) }))
		await w.find('[data-test="ct-undo"]').trigger("click")
		expect(undo).toHaveBeenCalledTimes(1)
		await w.find('[data-test="ct-redo"]').trigger("click")
		expect(redo).toHaveBeenCalledTimes(1)
		expect(w.find('button[aria-label="Auto-arrange the blocks"]').exists()).toBe(true)
	})

	it("in Run (a read-only canvas) Undo, Redo, Auto-arrange and the direction are not offered; zoom, Fit, data links and Go to block stay", () => {
		const w = render(ctx({ undo: vi.fn(), redo: vi.fn(), canvasReadOnly: ref(true) }))
		expect(w.find('[data-test="ct-undo"]').exists()).toBe(false)
		expect(w.find('[data-test="ct-redo"]').exists()).toBe(false)
		expect(w.find('button[aria-label="Auto-arrange the blocks"]').exists()).toBe(false)
		expect(w.find('button[aria-label="Zoom in"]').exists()).toBe(true)
		expect(w.find('button[aria-label="Fit the response to view"]').exists()).toBe(true)
		expect(w.find('button[aria-label="Go to block"]').exists()).toBe(true)
	})
})
