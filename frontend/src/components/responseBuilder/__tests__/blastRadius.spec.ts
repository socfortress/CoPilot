/**
 * D23 + D31 review fixes: the egress destinations and kinds stay those of backend nodes.py, a for-each
 * comment counts against the run's comment cap, a sub-playbook block warns that its blocks are not
 * counted, and the chips keep their tone on the canvas End card; the palette row shows the egress line.
 */
import type { CatalogEntry } from "../catalog"
import type { EndView } from "../graphView"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { MAX_COMMENTS_PER_RUN, MAX_WRITES_PER_RUN } from "../actionDoc"
import { egressOf } from "../blockView"
import { buildCatalog } from "../catalog"
import CatalogRow from "../CatalogRow.vue"
import TerminalNode from "../TerminalNode.vue"
import { blastChips, COMMENT_TYPES } from "../workspace"
import { fixtureSources, loaded, nodeTypesData } from "./fixtures/catalogSources"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String }, setup: () => () => h("span", { class: "handle-stub" }) }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")

/** Each registered node type's `egress` and `egress_to`, read from nodes.py's `_register(NodeType(...))` blocks. */
function backendEgress(): Map<string, { egress: string | null; to: string[] }> {
	const src = readFileSync(join(BACKEND, "domain/nodes.py"), "utf8").replace(/\r\n/g, "\n")
	const out = new Map<string, { egress: string | null; to: string[] }>()
	// whitespace-tolerant: black may wrap `_register(NodeType(` over two lines
	for (const block of src.split(/_register\(\s*NodeType\(/).slice(1)) {
		const type = /^\s*type="([^"]+)"/m.exec(block)?.[1]
		if (!type) continue
		const egress = /^\s*egress="([^"]*)"/m.exec(block)?.[1] ?? null
		const toRaw = /^\s*egress_to=\(([^)]*)\)/m.exec(block)?.[1] ?? ""
		const to = [...toRaw.matchAll(/"([^"]*)"/g)].map(m => m[1])
		out.set(type, { egress, to })
	}
	return out
}

describe("egress: drift from the backend (D23)", () => {
	it("names VirusTotal and OpenCTI exactly as nodes.py does, and the canvas chip lists them so", () => {
		const be = backendEgress()
		expect(be.get("virustotal_ioc")).toEqual({ egress: "indicator", to: ["VirusTotal"] })
		expect(be.get("opencti_ioc")).toEqual({ egress: "indicator", to: ["OpenCTI"] })
		const def = (type: string) => {
			const e = be.get(type)
			return { data: { def: { type, risk: "read", egress: e?.egress ?? null, egress_to: e?.to ?? [] } } }
		}
		const chip = blastChips([def("virustotal_ioc"), def("opencti_ioc")]).find(c => c.key === "egress-indicators")
		expect(chip?.text).toBe("Sends indicators to: VirusTotal, OpenCTI")
	})

	it("knows every egress kind nodes.py declares (none falls back to 'data')", () => {
		const kinds = new Set([...backendEgress().values()].map(e => e.egress).filter((k): k is string => k !== null))
		expect(kinds.size).toBeGreaterThan(0)
		for (const kind of kinds) expect(egressOf({ egress: kind, egress_to: ["X"] })?.what, kind).not.toBe("data")
	})

	it("keeps COMMENT_TYPES equal to executor.py COMMENT_NODE_TYPES", () => {
		const src = readFileSync(join(BACKEND, "services/executor.py"), "utf8").replace(/\r\n/g, "\n")
		const body = /^COMMENT_NODE_TYPES\s*=\s*frozenset\(\{([^}]*)\}\)/m.exec(src)?.[1] ?? ""
		const names = [...body.matchAll(/"([^"]+)"/g)].map(m => m[1]).sort()
		expect(names.length).toBeGreaterThan(0)
		expect([...COMMENT_TYPES].sort()).toEqual(names)
	})
})

describe("blastChips: comment cap and sub-playbooks (D31)", () => {
	const block = (type: string, risk: string, foreach = false) => ({
		data: { def: { type, risk }, foreach: foreach ? { node: "ex", path: "items" } : null }
	})
	const times = (nodes: ReturnType<typeof block>[]) => blastChips(nodes).find(c => c.key === "write-times")?.text

	it("caps a for-each comment at the run's comment limit, not the write limit", () => {
		expect(MAX_COMMENTS_PER_RUN).toBe(10)
		expect(times([block("alert_comment", "write", true)])).toBe("Writes up to 10 times")
		expect(times([block("case_comment", "write", true), block("alert_comment", "write", true)])).toBe("Writes up to 10 times")
		expect(times([block("alert_comment", "write", true), block("alert_add_ioc", "write", true)])).toBe(`Writes up to ${MAX_WRITES_PER_RUN} times`)
		expect(times([block("alert_comment", "write", true), block("alert_tag", "write")])).toBe("Writes up to 11 times")
	})

	it("warns that a sub-playbook's writes, closes and egress are not counted", () => {
		const one = blastChips([block("subplaybook", "read")])
		expect(one.map(c => c.key)).toEqual(["blocks", "subplaybook"])
		expect(one[1]).toEqual({
			key: "subplaybook",
			icon: "carbon:flow",
			text: "Runs a sub-playbook: its writes, closes and data sent out are not counted here",
			tone: "warning"
		})
		const two = blastChips([block("subplaybook", "read"), block("subplaybook", "read")]).find(c => c.key === "subplaybook")
		expect(two?.text).toBe("Runs 2 sub-playbooks: their writes, closes and data sent out are not counted here")
		expect(blastChips([block("virustotal_ioc", "read")]).some(c => c.key === "subplaybook")).toBe(false)
	})
})

describe("canvas End card: chips keep their tone (D31)", () => {
	it("renders a close in red and egress in amber, every word shown", () => {
		const chips = blastChips([
			{ data: { def: { type: "alert_status", risk: "write" }, bindings: { status: "CLOSED" } } },
			{ data: { def: { type: "virustotal_ioc", risk: "read", egress: "indicator", egress_to: ["VirusTotal"] } } }
		])
		const view: EndView = { kind: "end", phase: "pre", chips, progress: null, outcome: null }
		const w = mount(TerminalNode, { props: { id: "__end__", data: { kind: "end" }, view } })
		const close = w.findAll(".tn-chip").find(c => c.text() === "Closes the alert")
		expect(close?.classes()).toContain("tone-error")
		const egress = w.findAll(".tn-chip").find(c => c.text() === "Sends indicators to: VirusTotal")
		expect(egress?.classes()).toContain("tone-warning")
		expect(w.find(".tn-chip.tone-primary").text()).toBe("1 writes to CoPilot")
	})
})

describe("palette row: the egress line (D23)", () => {
	it("a VirusTotal action's row shows 'Sends indicators to: VirusTotal'", () => {
		const nt = nodeTypesData()
		const vt = nt.node_types.find(t => t.type === "virustotal_ioc")
		if (!vt) throw new Error("virustotal_ioc missing from the fixture")
		vt.egress = "indicator"
		vt.egress_to = ["VirusTotal"]
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		const entry: CatalogEntry | undefined = m.byKey.get("node:virustotal_ioc")
		if (!entry) throw new Error("no VirusTotal entry")
		const w = mount(CatalogRow, { props: { row: { kind: "entry", key: entry.key, entry, appId: entry.appId, pinned: false } } })
		const badge = w.findAll(".rb-cat-badge").find(b => b.text() === "Sends indicators to: VirusTotal")
		expect(badge?.classes()).toContain("tone-warning")
		expect(badge?.find(".icon-stub").attributes("data-icon")).toBe("carbon:data-share")
	})
})
