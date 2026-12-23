/**
 * Backspace on the Apps page never deletes a block in the hidden editor (D05 review). Vue Flow listens for
 * its delete key on the whole document, which `inert` and `visibility: hidden` on the editor don't stop. The builder
 * turned that key off while the Apps page or the approvals queue (D38) covered the editor, and (RB-41) while a sheet or
 * the maximized Data pane hid the canvas.
 *
 * Changed 2026-12-09 (PB-11): Vue Flow's key is now always off (`:delete-key-code="null"`). Even with the editor shown it
 * deleted a selected block while a side-panel or modal button had the focus, skipping the builder's delete path. The
 * builder's own handler (useBuilder.ts onKeydown) is the only delete path, and stays off under the same covers.
 *
 * The covers now: a page over the editor (Apps, or the library), the approvals panel beside it, a sheet or the maximized
 * Data pane over the canvas; and Run mode, where the graph is read, never edited.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { VueFlow } from "@vue-flow/core"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"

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

const BUILDER = join(__dirname, "../../../views/responseBuilder/ResponseBuilder.vue")

function harness() {
	const appsView = ref(true)
	// PB-11: the key the harness hands Vue Flow while the Editor is shown (the builder's is always null)
	const deleteKey = ref<string | null>("Backspace")
	// a block selected in the editor (the shape Vue Flow keeps; typed loosely: its Node type is too deep here)
	interface FlowItem {
		id: string
		position: { x: number; y: number }
		data: Record<string, unknown>
		selected?: boolean
	}
	const nodes = ref<FlowItem[]>([{ id: "a", position: { x: 0, y: 0 }, data: { label: "A" }, selected: true }])
	const Host = defineComponent({
		setup() {
			return () =>
				h("div", { style: "width: 800px; height: 600px" }, [
					h(VueFlow as unknown as string, {
						nodes: nodes.value,
						"onUpdate:nodes": (v: FlowItem[]) => {
							nodes.value = v
						},
						deleteKeyCode: appsView.value ? null : deleteKey.value
					}),
					// a focusable action row on the Apps page (a div with tabindex, as CatalogRow renders)
					h("div", { class: "row", tabindex: 0 }, "Pslist")
				])
		}
	})
	return { appsView, deleteKey, nodes, Host }
}

async function backspaceOnRow(row: HTMLElement) {
	row.focus()
	row.dispatchEvent(new KeyboardEvent("keydown", { key: "Backspace", code: "Backspace", bubbles: true }))
	// a real key is released later: Vue Flow's watcher must see it pressed before the keyup
	await flushPromises()
	row.dispatchEvent(new KeyboardEvent("keyup", { key: "Backspace", code: "Backspace", bubbles: true }))
	await flushPromises()
}

describe("the editor's delete key while the Apps page is shown", () => {
	it("responseBuilder.vue turns Vue Flow's delete key off, and the builder's own stays off under a page, the approvals queue and in Run", () => {
		const src = readFileSync(BUILDER, "utf-8")
		const flow = src.match(/<VueFlow\b[\s\S]*?>/)
		expect(flow?.[0]).toContain(':delete-key-code="null"')
		const builder = readFileSync(join(__dirname, "../../../views/responseBuilder/useBuilder.ts"), "utf-8")
		// a page over the editor is the Apps page or the library; editorCovered adds the approvals queue (useBuilder.ts)
		expect(builder).toContain("const pageCovered = computed(() => appsView.value || libraryOpen.value)")
		expect(builder).toContain("const editorCovered = computed(() => pageCovered.value || approvalsView.value)")
		// RB-41: canvasCovered is a sheet or the maximized Data pane (workspace.ts:floatCover)
		expect(builder).toContain("const canvasCovered = computed(() => floatCover(ws.leftState.value, ws.rightState.value).canvas)")
		// in Run the graph is read, never edited
		expect(builder).toContain('const canvasReadOnly = computed(() => mode.value === "run")')
		// the builder's delete handler leaves before it reads the key, under any of them
		const at = builder.indexOf("function onKeydown(e: KeyboardEvent) {")
		expect(at).toBeGreaterThan(-1)
		const body = builder.slice(at, builder.indexOf("\n\t}", at))
		const guard = body.indexOf("if (editorCovered.value || canvasCovered.value || canvasReadOnly.value) return")
		expect(guard).toBeGreaterThan(-1)
		expect(guard).toBeLessThan(body.indexOf('e.key !== "Delete"'))
	})

	it("backspace on an Apps-page row leaves a selected block alone, and so does Vue Flow with its key off in the Editor", async () => {
		const { appsView, deleteKey, nodes, Host } = harness()
		const w = mount(Host, { attachTo: document.body })
		await flushPromises()
		const row = w.find(".row").element as HTMLElement
		await backspaceOnRow(row)
		expect(nodes.value.map(n => n.id)).toEqual(["a"])
		// PB-11: the Editor shown, Vue Flow's key is still null, so it deletes nothing either (the builder's handler deletes)
		appsView.value = false
		deleteKey.value = null
		await flushPromises()
		await backspaceOnRow(row)
		expect(nodes.value.map(n => n.id)).toEqual(["a"])
		// the control: the harness does see the key (the old 'Backspace' deleted the selected block)
		deleteKey.value = "Backspace"
		await flushPromises()
		await backspaceOnRow(row)
		expect(nodes.value.map(n => n.id)).toEqual([])
		w.unmount()
	})
})
