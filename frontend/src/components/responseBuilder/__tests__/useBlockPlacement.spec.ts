/**
 * Putting a block on the canvas (D04): "+" on a CoPilot Action places a block already set to it, with its
 * defaults and the run's host, chained after the selected block and selected; a dropped artifact lands at
 * the drop point, set to that artifact, never chained; an unavailable entry, an unknown key or a drag that
 * isn't the builder's own adds nothing.
 */
import type { CatalogEntry } from "../catalog"
import type { BuilderNode, Point } from "../useBlockPlacement"
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { describe, expect, it, vi } from "vitest"
import { ref } from "vue"
import { CARD_BOX } from "../blockView"
import { buildCatalog, ENTRY_MIME } from "../catalog"
import { DROP_OFFSET, FALLBACK_DROP, outsideView, useBlockPlacement } from "../useBlockPlacement"
import { fixtureSources, nodeTypesData } from "./fixtures/catalogSources"

const IP_BLOCK = "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"
const PSLIST = "velociraptor:collect:Windows.System.Pslist"

function setup(opts: { toFlow?: (p: Point) => Point | null; model?: ReturnType<typeof buildCatalog> } = {}) {
	const model = opts.model ?? buildCatalog(fixtureSources())
	const defs = Object.fromEntries(nodeTypesData().node_types.map(t => [t.type, t])) as Record<string, PlaybookNodeType>
	const nodes = ref<BuilderNode[]>([])
	const selectedId = ref<string | null>(null)
	const edges: { source: string; target: string }[] = []
	const warn = vi.fn()
	const noteUsed = vi.fn()
	const onAdded = vi.fn()
	let n = 0
	const toFlow = vi.fn(opts.toFlow ?? ((p: Point) => ({ x: p.x * 2, y: p.y * 2 })))
	const placement = useBlockPlacement({
		nodes,
		selectedId,
		defByType: () => defs,
		byKey: () => model.byKey,
		connect: (source, target) => edges.push({ source, target }),
		toFlow,
		warn,
		onAdded,
		noteUsed,
		newId: () => `b${++n}`
	})
	return { model, nodes, selectedId, edges, warn, noteUsed, onAdded, toFlow, placement }
}

function entryOf(model: ReturnType<typeof buildCatalog>, key: string): CatalogEntry {
	const e = model.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

/** A drag event as the canvas receives it, carrying `types` and answering `getData` for the builder's type. */
function dragEvent(types: string[], data: Record<string, string>, at: Point = { x: 300, y: 200 }) {
	const preventDefault = vi.fn()
	const dataTransfer = { types, dropEffect: "none", getData: (t: string) => data[t] ?? "" }
	return { event: { dataTransfer, clientX: at.x, clientY: at.y, preventDefault } as unknown as DragEvent, preventDefault, dataTransfer }
}

describe("useBlockPlacement: adding an entry", () => {
	it("places Firewall IP block set to its action, with its defaults and the run's host, and selects it", () => {
		const { model, nodes, selectedId, edges, noteUsed, onAdded, placement } = setup()
		const id = placement.addEntry(entryOf(model, IP_BLOCK))
		expect(id).toBe("b1")
		expect(nodes.value).toHaveLength(1)
		const node = nodes.value[0]
		expect(node.data.def.type).toBe("copilot_action")
		expect(node.data.bindings.action_name).toBe("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(node.data.bindings.parameters).toBe("{\"Direction\":\"Inbound\"}")
		expect(node.data.bindings.hostname).toEqual({ entity: "host" })
		// the form reads params: the default shows there too
		expect(node.data.params.Direction).toBe("Inbound")
		expect(node.data.result).toBeNull()
		expect(node.data.foreach).toBeNull()
		expect(selectedId.value).toBe("b1")
		expect(edges).toEqual([])
		expect(noteUsed).toHaveBeenCalledWith(IP_BLOCK)
		expect(onAdded).toHaveBeenCalledWith(expect.objectContaining({ type: "copilot_action" }))
	})

	it("chains a new block below the selected one with exactly one edge, then selects the new one", () => {
		const { model, nodes, selectedId, edges, placement } = setup()
		placement.addEntry(entryOf(model, "node:epss_cve"))
		const first = nodes.value[0]
		expect(selectedId.value).toBe(first.id)
		placement.addEntry(entryOf(model, IP_BLOCK))
		expect(nodes.value).toHaveLength(2)
		const second = nodes.value[1]
		expect(edges).toEqual([{ source: first.id, target: second.id }])
		expect(second.position.x).toBe(first.position.x)
		expect(second.position.y).toBeGreaterThanOrEqual(first.position.y + CARD_BOX.h)
		expect(selectedId.value).toBe(second.id)
	})

	it("adds a root block in the next free spot when nothing is selected", () => {
		const { model, nodes, selectedId, edges, placement } = setup()
		placement.addEntry(entryOf(model, "node:epss_cve"))
		selectedId.value = null
		placement.addEntry(entryOf(model, "node:virustotal_ioc"))
		expect(edges).toEqual([])
		expect(nodes.value[1].position).toEqual({ x: 80 + CARD_BOX.w, y: 60 })
	})

	it("never lets the type's defaults overwrite the preset", () => {
		const { model, nodes, placement } = setup()
		placement.addEntry(entryOf(model, IP_BLOCK))
		const b = nodes.value[0].data.bindings
		expect(b.action_name).not.toBe("")
		expect(b.parameters).not.toBe("")
	})

	it("gives every block its own bindings, never the entry's preset object", () => {
		const { model, nodes, placement } = setup()
		const e = entryOf(model, IP_BLOCK)
		placement.addEntry(e)
		nodes.value[0].data.params.Direction = "Outbound"
		;(nodes.value[0].data.bindings.hostname as { entity: string }).entity = "ip"
		expect(e.preset.params.Direction).toBe("Inbound")
		expect(e.preset.bindings.hostname).toEqual({ entity: "host" })
	})

	it("refuses an unavailable entry, whatever asked for it, with its reason", () => {
		const { model, nodes, warn, noteUsed, placement } = setup()
		const e = { ...entryOf(model, "node:virustotal_ioc"), available: false, unavailableReason: "VirusTotal connector is not configured" }
		expect(placement.addEntry(e)).toBeNull()
		expect(nodes.value).toHaveLength(0)
		expect(warn).toHaveBeenCalledWith("VirusTotal connector is not configured")
		expect(noteUsed).not.toHaveBeenCalled()
	})

	it("refuses an entry whose block type is no longer offered", () => {
		const { model, nodes, warn, placement } = setup()
		const e = { ...entryOf(model, "node:epss_cve"), nodeType: "gone_type" }
		expect(placement.addEntry(e)).toBeNull()
		expect(nodes.value).toHaveLength(0)
		expect(warn).toHaveBeenCalledWith("This block type is no longer offered")
	})
})

describe("useBlockPlacement: dropping on the canvas", () => {
	it("places a dropped Pslist as a collect block set to that artifact at the drop point, never chained", () => {
		const { model, nodes, selectedId, edges, toFlow, placement } = setup()
		// a block is selected: a drop still lands where it was dropped, with no edge to it
		placement.addEntry(entryOf(model, "node:epss_cve"))
		expect(selectedId.value).toBe("b1")
		placement.dropDepth.value = 2
		const { event, preventDefault } = dragEvent([ENTRY_MIME], { [ENTRY_MIME]: PSLIST }, { x: 300, y: 200 })
		const id = placement.onCanvasDrop(event)
		expect(id).not.toBeNull()
		expect(preventDefault).toHaveBeenCalled()
		expect(toFlow).toHaveBeenCalledWith({ x: 300, y: 200 })
		const node = nodes.value.find(n => n.id === id)
		expect(node?.data.def.type).toBe("velociraptor_collect")
		expect(node?.data.bindings.artifact_name).toBe("Windows.System.Pslist")
		expect(node?.position).toEqual({ x: 600 - DROP_OFFSET.x, y: 400 - DROP_OFFSET.y })
		expect(edges).toEqual([])
		expect(selectedId.value).toBe(id)
		expect(placement.dropDepth.value).toBe(0)
	})

	it("lands at a fixed spot while the canvas hasn't reported its viewport", () => {
		const { nodes, placement } = setup({ toFlow: () => null })
		placement.onCanvasDrop(dragEvent([ENTRY_MIME], { [ENTRY_MIME]: PSLIST }).event)
		expect(nodes.value[0].position).toEqual({ x: FALLBACK_DROP.x - DROP_OFFSET.x, y: FALLBACK_DROP.y - DROP_OFFSET.y })
	})

	it("ignores an unknown or crafted key, a drag of another type, and an unavailable entry", () => {
		const model = buildCatalog(fixtureSources())
		const vt = model.byKey.get("node:virustotal_ioc")
		if (!vt) throw new Error("fixture")
		vt.available = false
		vt.unavailableReason = "VirusTotal connector is not configured"
		const { nodes, warn, placement } = setup({ model })
		placement.dropDepth.value = 1
		expect(placement.onCanvasDrop(dragEvent([ENTRY_MIME], { [ENTRY_MIME]: "copilot-actions:NOT-IN-THE-CATALOGUE" }).event)).toBeNull()
		expect(placement.dropDepth.value).toBe(0)
		expect(placement.onCanvasDrop(dragEvent([ENTRY_MIME], { [ENTRY_MIME]: "__proto__" }).event)).toBeNull()
		expect(placement.onCanvasDrop(dragEvent([ENTRY_MIME], {}).event)).toBeNull()
		const plain = dragEvent(["text/plain"], { "text/plain": PSLIST, [ENTRY_MIME]: PSLIST })
		expect(placement.onCanvasDrop(plain.event)).toBeNull()
		expect(plain.preventDefault).not.toHaveBeenCalled()
		expect(placement.onCanvasDrop(dragEvent([ENTRY_MIME], { [ENTRY_MIME]: "node:virustotal_ioc" }).event)).toBeNull()
		expect(warn).toHaveBeenCalledWith("VirusTotal connector is not configured")
		expect(nodes.value).toHaveLength(0)
	})

	it("outlines the canvas only for the builder's own drag, and clears it when a drag ends elsewhere", () => {
		const { placement } = setup()
		const own = dragEvent([ENTRY_MIME], {})
		const other = dragEvent(["Files"], {})
		placement.onCanvasDragEnter(own.event)
		placement.onCanvasDragEnter(own.event)
		placement.onCanvasDragEnter(other.event)
		expect(placement.dropDepth.value).toBe(2)
		placement.onCanvasDragLeave(own.event)
		expect(placement.dropDepth.value).toBe(1)
		placement.onCanvasDragOver(own.event)
		expect(own.preventDefault).toHaveBeenCalled()
		expect(own.dataTransfer.dropEffect).toBe("copy")
		placement.onCanvasDragOver(other.event)
		expect(other.preventDefault).not.toHaveBeenCalled()
		placement.endDrag()
		expect(placement.dropDepth.value).toBe(0)
	})
})

describe("useBlockPlacement: where an add from the documentation goes (D05)", () => {
	it("adds a new root, unconnected and selected, when told after: null with a block selected", () => {
		const { model, nodes, selectedId, edges, placement } = setup()
		const first = placement.addEntry(entryOf(model, IP_BLOCK))
		expect(selectedId.value).toBe(first)
		const root = placement.addEntry(entryOf(model, PSLIST), { after: null })
		expect(nodes.value).toHaveLength(2)
		expect(edges).toEqual([])
		expect(selectedId.value).toBe(root)
		// "Add after" names the block explicitly
		const after = placement.addEntry(entryOf(model, IP_BLOCK), { after: first })
		expect(edges).toEqual([{ source: first, target: after }])
		// left out, it still chains after the selected block
		const next = placement.addEntry(entryOf(model, PSLIST))
		expect(edges.at(-1)).toEqual({ source: after, target: next })
	})

	it("tells whether a block's box is outside the visible canvas", () => {
		const box = { w: 400, h: 260 }
		const dims = { width: 1000, height: 800 }
		expect(outsideView({ x: 0, y: 0 }, box, { x: 0, y: 0, zoom: 1 }, dims)).toBe(false)
		expect(outsideView({ x: 600, y: 540 }, box, { x: 0, y: 0, zoom: 1 }, dims)).toBe(false)
		expect(outsideView({ x: 601, y: 0 }, box, { x: 0, y: 0, zoom: 1 }, dims)).toBe(true)
		expect(outsideView({ x: 0, y: 541 }, box, { x: 0, y: 0, zoom: 1 }, dims)).toBe(true)
		expect(outsideView({ x: -1, y: 0 }, box, { x: 0, y: 0, zoom: 1 }, dims)).toBe(true)
		// panned and zoomed: 1200 * 0.5 - 100 = 500, plus 200 wide, fits
		expect(outsideView({ x: 1200, y: 0 }, box, { x: -100, y: 0, zoom: 0.5 }, dims)).toBe(false)
		expect(outsideView({ x: 1200, y: 0 }, box, { x: 0, y: 0, zoom: 1 }, dims)).toBe(true)
	})
})
