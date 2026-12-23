import type { LayoutEdge, LayoutNode } from "../layout"
/**
 * layout (D12): auto-arrange from the engine's run order, as pure functions. The acceptance criteria live
 * here — a block always ranks after every block it depends on (an edge OR a binding to another block's
 * output), so the drawn layout never implies a run order the engine won't follow; a diamond orders without a
 * crossing; a cycle is guarded; and neither direction overlaps two cards.
 *
 * Parity: `rankNodes` is asserted equal to a LOCAL re-implementation of the backend executor's wave peel
 * (executor.py `_dependency_map` + the `while remaining` loop) for every starter template — and, so a shared
 * bug cannot hide behind the shared code, against hand-derived wave numbers for five representative graphs.
 */
import { describe, expect, it } from "vitest"
import { arrange, DEFAULT_NODE_SIZE, dependencies, orderRanks, place, rankNodes } from "../layout"

/** Whether any two cards placed at these points overlap, each `box` in size. */
function anyOverlap(points: { x: number; y: number }[], box: { w: number; h: number }): boolean {
	return points.some((a, i) => points.slice(i + 1).some(b => Math.abs(a.x - b.x) < box.w && Math.abs(a.y - b.y) < box.h))
}

// --- the starter-template graphs, copied from backend/app/playbooks/services/library.py STARTER_TEMPLATES ---
interface TemplateNode {
	id: string
	inputs?: Record<string, unknown>
	foreach?: { node: string; path?: string } | null
}
interface TemplateGraph {
	nodes: TemplateNode[]
	edges: { source: string; target: string; branch?: string }[]
}
const ENT = (t: string) => ({ entity: t })
const REF = (node: string, path?: string) => (path === undefined ? { node } : { node, path })

const TEMPLATES: { slug: string; graph: TemplateGraph }[] = [
	{
		slug: "ioc-triage",
		graph: {
			nodes: [
				{ id: "vt", inputs: { ioc: ENT("ip") } },
				{ id: "octi", inputs: { ioc: ENT("domain") } },
				{ id: "epss", inputs: { cve: ENT("cve") } }
			],
			edges: []
		}
	},
	{
		slug: "subplaybook-full-triage",
		graph: {
			nodes: [
				{ id: "sub", inputs: { playbook: "template:ioc-triage" } },
				{ id: "cm", inputs: { body: "IOC enrichment sub-playbook complete." } }
			],
			edges: [{ source: "sub", target: "cm" }]
		}
	},
	{
		slug: "branch-and-rejoin",
		graph: {
			nodes: [
				{ id: "dec", inputs: { value: ENT("ip"), operator: "is_present", compare: "" } },
				{ id: "ta", inputs: { tag: "has-ip" } },
				{ id: "tb", inputs: { tag: "no-ip" } },
				{ id: "jn", inputs: {} },
				{ id: "cm", inputs: { body: "Branches reconverged via a Join." } }
			],
			edges: [
				{ source: "dec", target: "ta", branch: "true" },
				{ source: "dec", target: "tb", branch: "false" },
				{ source: "ta", target: "jn" },
				{ source: "tb", target: "jn" },
				{ source: "jn", target: "cm" }
			]
		}
	},
	{
		slug: "merge-alert-entities",
		graph: {
			nodes: [
				{ id: "ad", inputs: {} },
				{ id: "mg", inputs: { source1: REF("ad", "ioc_list"), source2: REF("ad", "asset_list"), dedup: "on" } },
				{ id: "cm", inputs: { body: REF("mg", "count") } }
			],
			edges: [
				{ source: "ad", target: "mg" },
				{ source: "mg", target: "cm" }
			]
		}
	},
	{
		slug: "summarize-prior-notes",
		graph: {
			nodes: [
				{ id: "ac", inputs: {} },
				{ id: "fmt", inputs: { template: "This alert already has {{1}} analyst comment(s).", value1: REF("ac", "count") } },
				{ id: "cm", inputs: { body: REF("fmt", "text") } }
			],
			edges: [
				{ source: "ac", target: "fmt" },
				{ source: "fmt", target: "cm" }
			]
		}
	},
	{
		slug: "triage-and-tag",
		graph: {
			nodes: [
				{ id: "st", inputs: { status: "IN_PROGRESS" } },
				{ id: "tg", inputs: { tag: "triaged" } },
				{ id: "cm", inputs: { body: "Triaged via Response Builder." } }
			],
			edges: []
		}
	},
	{
		slug: "ip-reputation-triage",
		graph: {
			nodes: [
				{ id: "dec", inputs: { value: ENT("ip"), operator: "is_present", compare: "" } },
				{ id: "vt", inputs: { ioc: ENT("ip") } },
				{ id: "cm", inputs: { body: "IP reputation checked." } }
			],
			edges: [
				{ source: "dec", target: "vt" },
				{ source: "vt", target: "cm" }
			]
		}
	},
	{
		slug: "collect-and-isolate",
		graph: {
			nodes: [
				{ id: "col", inputs: { hostname: ENT("host"), artifact_name: "Windows.System.Pslist", parameters: "" } },
				{ id: "q", inputs: { hostname: ENT("host"), action: "quarantine" } }
			],
			edges: [{ source: "col", target: "q" }]
		}
	},
	{
		slug: "enrich-and-escalate",
		graph: {
			nodes: [
				{ id: "vt", inputs: { ioc: ENT("ip") } },
				{ id: "intel", inputs: { ioc: ENT("ip") } },
				{ id: "dec", inputs: { value: ENT("ip"), operator: "is_present", compare: "" } },
				{ id: "case", inputs: {} },
				{ id: "cm", inputs: { body: "Escalated to a case." } }
			],
			edges: [
				{ source: "dec", target: "case" },
				{ source: "dec", target: "cm" }
			]
		}
	},
	{
		slug: "host-triage",
		graph: {
			nodes: [
				{ id: "info", inputs: { hostname: ENT("host") } },
				{ id: "vuln", inputs: { hostname: ENT("host"), severity: "Critical" } },
				{ id: "sca", inputs: { hostname: ENT("host") } },
				{ id: "col", inputs: { hostname: ENT("host"), artifact_name: "Windows.System.Pslist", parameters: "" } }
			],
			edges: []
		}
	},
	{
		slug: "contain-with-copilot-action",
		graph: {
			nodes: [
				{ id: "dec", inputs: { value: ENT("host"), operator: "is_present", compare: "" } },
				{ id: "act", inputs: { hostname: ENT("host"), action_name: "", parameters: "" } },
				{ id: "cm", inputs: { body: "A containment step ran." } }
			],
			edges: [
				{ source: "dec", target: "act" },
				{ source: "act", target: "cm", branch: "true" }
			]
		}
	},
	{
		slug: "severity-gated-containment",
		graph: {
			nodes: [
				{ id: "ad", inputs: {} },
				{ id: "dec", inputs: { value: REF("ad", "severity"), operator: "equals", compare: "Critical" } },
				{ id: "act", inputs: { hostname: ENT("host"), action_name: "", parameters: "" } },
				{ id: "cm", inputs: { body: "A containment step ran." } }
			],
			edges: [
				{ source: "ad", target: "dec" },
				{ source: "dec", target: "act" },
				{ source: "act", target: "cm", branch: "true" }
			]
		}
	},
	{
		slug: "phishing-triage",
		graph: {
			nodes: [
				{ id: "vt", inputs: { ioc: ENT("domain") } },
				{ id: "intel", inputs: { ioc: ENT("domain") } },
				{ id: "octi", inputs: { ioc: ENT("url") } },
				{ id: "tag", inputs: { tag: "phishing-reviewed" } }
			],
			edges: []
		}
	},
	{
		slug: "pivot-ip-from-events",
		graph: {
			nodes: [
				{ id: "es", inputs: { source_name: "", query: "", timerange: "24h" } },
				{ id: "ex", inputs: { value: REF("es"), kind: "ipv4" } },
				{ id: "vt", inputs: { ioc: REF("ex", "match") } },
				{ id: "intel", inputs: { ioc: REF("ex", "match") } }
			],
			edges: [
				{ source: "es", target: "ex" },
				{ source: "ex", target: "vt" },
				{ source: "ex", target: "intel" }
			]
		}
	},
	{
		slug: "malware-response",
		graph: {
			nodes: [
				{ id: "info", inputs: { hostname: ENT("host") } },
				{ id: "hist", inputs: { hostname: ENT("host") } },
				{ id: "col", inputs: { hostname: ENT("host"), artifact_name: "Windows.System.Pslist", parameters: "" } },
				{ id: "case", inputs: {} },
				{ id: "doc", inputs: { case_id: REF("case", "case_id"), body: "Case opened and host triaged." } }
			],
			edges: [{ source: "case", target: "doc" }]
		}
	},
	{
		slug: "prompt-gated-containment",
		graph: {
			nodes: [
				{ id: "ask", inputs: { question: "Contain this host?", options: "Quarantine, Skip" } },
				{ id: "dec", inputs: { value: REF("ask", "answer"), operator: "equals", compare: "Quarantine" } },
				{ id: "q", inputs: { hostname: ENT("host"), action: "quarantine" } },
				{ id: "note", inputs: { body: "Containment decision recorded." } }
			],
			edges: [
				{ source: "ask", target: "dec" },
				{ source: "dec", target: "q", branch: "true" },
				{ source: "ask", target: "note" }
			]
		}
	},
	{
		slug: "c2-beacon-triage",
		graph: {
			nodes: [
				{ id: "vt", inputs: { ioc: ENT("ip") } },
				{ id: "octi", inputs: { ioc: ENT("ip") } },
				{ id: "intel", inputs: { ioc: ENT("ip") } },
				{ id: "dec", inputs: { value: REF("vt", "last_analysis_stats.malicious"), operator: "greater_than", compare: "0" } },
				{ id: "cm", inputs: { body: "Outbound IP flagged malicious." } }
			],
			edges: [
				{ source: "vt", target: "dec" },
				{ source: "dec", target: "cm" }
			]
		}
	}
]

function toLayout(g: TemplateGraph): { nodes: LayoutNode[]; edges: LayoutEdge[] } {
	return {
		nodes: g.nodes.map(n => ({ id: n.id, data: { bindings: n.inputs ?? {}, foreach: n.foreach ?? null } })),
		edges: g.edges.map(e => ({ source: e.source, target: e.target }))
	}
}

// --- an independent re-implementation of the executor's dependency map + wave peel (no import from layout) ---
function depsIndependent(nodes: LayoutNode[], edges: LayoutEdge[]): Map<string, Set<string>> {
	const ids = new Set(nodes.map(n => n.id))
	const d = new Map<string, Set<string>>(nodes.map(n => [n.id, new Set<string>()]))
	for (const n of nodes) {
		const b = n.data?.bindings ?? {}
		for (const v of Object.values(b)) {
			if (v && typeof v === "object" && "node" in v) {
				const id = (v as { node?: unknown }).node
				if (typeof id === "string" && id !== n.id && ids.has(id)) d.get(n.id)?.add(id)
			}
		}
		const fe = n.data?.foreach
		if (fe && typeof fe.node === "string" && fe.node !== n.id && ids.has(fe.node)) d.get(n.id)?.add(fe.node)
	}
	for (const e of edges) {
		if (d.has(e.target) && ids.has(e.source) && e.source !== e.target) d.get(e.target)?.add(e.source)
	}
	return d
}
function waveRanks(nodes: LayoutNode[], edges: LayoutEdge[]): Record<string, number> {
	const deps = depsIndependent(nodes, edges)
	const done = new Set<string>()
	let remaining = nodes.map(n => n.id)
	const ranks: Record<string, number> = {}
	let wave = 0
	while (remaining.length) {
		const ready = remaining.filter(id => [...(deps.get(id) ?? [])].every(x => done.has(x)))
		if (!ready.length) {
			for (const id of remaining) ranks[id] = wave
			break
		}
		for (const id of ready) {
			ranks[id] = wave
			done.add(id)
		}
		remaining = remaining.filter(id => !done.has(id))
		wave++
	}
	return ranks
}
function ranksObject(ranks: Map<string, number>): Record<string, number> {
	return Object.fromEntries([...ranks.entries()])
}

describe("rankNodes parity with the executor's waves", () => {
	it.each(TEMPLATES.map(t => [t.slug, t.graph] as const))("%s: ranks equal the wave peel", (_slug, graph) => {
		const { nodes, edges } = toLayout(graph)
		expect(ranksObject(rankNodes(nodes, edges).ranks)).toEqual(waveRanks(nodes, edges))
	})

	const HAND: Record<string, Record<string, number>> = {
		"branch-and-rejoin": { dec: 0, ta: 1, tb: 1, jn: 2, cm: 3 },
		"severity-gated-containment": { ad: 0, dec: 1, act: 2, cm: 3 },
		"merge-alert-entities": { ad: 0, mg: 1, cm: 2 },
		"pivot-ip-from-events": { es: 0, ex: 1, vt: 2, intel: 2 },
		"ioc-triage": { vt: 0, octi: 0, epss: 0 }
	}
	it.each(Object.entries(HAND))("%s: ranks match the hand-derived waves", (slug, expected) => {
		const t = TEMPLATES.find(x => x.slug === slug)
		expect(t).toBeDefined()
		const { nodes, edges } = toLayout((t as { graph: TemplateGraph }).graph)
		expect(ranksObject(rankNodes(nodes, edges).ranks)).toEqual(expected)
	})
})

describe("every block ranks after each of its dependencies, bracketed by Start (-1) and End (maxRank+1)", () => {
	it.each(TEMPLATES.map(t => [t.slug, t.graph] as const))("%s", (_slug, graph) => {
		const { nodes, edges } = toLayout(graph)
		const { ranks, cyclic, maxRank } = rankNodes(nodes, edges)
		expect(cyclic.size).toBe(0) // the starter templates are acyclic
		const deps = dependencies(nodes, edges)
		const START = -1
		const END = maxRank + 1
		for (const n of nodes) {
			const r = ranks.get(n.id) as number
			expect(r).toBeGreaterThan(START)
			expect(r).toBeLessThan(END)
			for (const d of deps.get(n.id) ?? []) {
				expect(r).toBeGreaterThan(ranks.get(d) as number)
			}
		}
	})
})

describe("acceptance 1: no edge is drawn over a card (every dependency spans exactly one rank)", () => {
	// The pure layout has no skip-rank edge routing, so a straight edge spanning two ranks could cross an
	// intervening card. For the starter templates every dependency (a drawn edge OR a NodeRef / for-each
	// binding) connects adjacent ranks, so no straight edge passes through a card between its ends.
	it.each(TEMPLATES.map(t => [t.slug, t.graph] as const))("%s: no edge spans more than one rank", (_slug, graph) => {
		const { nodes, edges } = toLayout(graph)
		const { ranks } = rankNodes(nodes, edges)
		const deps = dependencies(nodes, edges)
		for (const n of nodes) {
			for (const d of deps.get(n.id) ?? []) {
				expect((ranks.get(n.id) as number) - (ranks.get(d) as number), `${_slug}: ${d} -> ${n.id}`).toBe(1)
			}
		}
	})
})

describe("dependencies (acceptance 2: a binding is a dependency, drawn edge or not)", () => {
	it("treats a NodeRef binding with no flow edge as a dependency", () => {
		const nodes: LayoutNode[] = [{ id: "A", data: {} }, { id: "B", data: { bindings: { x: { node: "A" } } } }]
		const { ranks } = rankNodes(nodes, [])
		expect(ranks.get("B")).toBeGreaterThan(ranks.get("A") as number)
		expect([...(dependencies(nodes, []).get("B") ?? [])]).toEqual(["A"])
	})
	it("ignores an entity ref, a self-ref and a dangling source", () => {
		const nodes: LayoutNode[] = [
			{ id: "A", data: { bindings: { e: { entity: "ip" }, self: { node: "A" }, gone: { node: "missing" } } } }
		]
		expect(dependencies(nodes, []).get("A")?.size).toBe(0)
		// a dangling edge source (node not in the graph) is dropped too
		expect(dependencies(nodes, [{ source: "missing", target: "A" }]).get("A")?.size).toBe(0)
	})
	it("treats a for-each source as a dependency", () => {
		const nodes: LayoutNode[] = [{ id: "a", data: {} }, { id: "b", data: { bindings: {}, foreach: { node: "a" } } }]
		expect([...(dependencies(nodes, []).get("b") ?? [])]).toEqual(["a"])
	})
})

describe("ordering and placement", () => {
	// A diamond: A -> B, A -> C, B -> D, C -> D.
	const diamond = {
		nodes: [{ id: "A" }, { id: "B" }, { id: "C" }, { id: "D" }] as LayoutNode[],
		edges: [
			{ source: "A", target: "B" },
			{ source: "A", target: "C" },
			{ source: "B", target: "D" },
			{ source: "C", target: "D" }
		] as LayoutEdge[]
	}
	it("ranks the diamond A:0 B:1 C:1 D:2", () => {
		expect(ranksObject(rankNodes(diamond.nodes, diamond.edges).ranks)).toEqual({ A: 0, B: 1, C: 1, D: 2 })
	})
	it("orders the shared rank without a crossing, keeping input order", () => {
		const { ranks } = rankNodes(diamond.nodes, diamond.edges)
		const order = orderRanks(["A", "B", "C", "D"], ranks, dependencies(diamond.nodes, diamond.edges))
		expect(order.get(1)).toEqual(["B", "C"])
	})

	it("neither direction overlaps two cards, for every template", () => {
		for (const t of TEMPLATES) {
			const { nodes, edges } = toLayout(t.graph)
			for (const direction of ["TB", "LR"] as const) {
				const positions = arrange(nodes, edges, { direction }).positions
				expect(anyOverlap(Object.values(positions), DEFAULT_NODE_SIZE), `${t.slug} ${direction}`).toBe(false)
			}
		}
	})

	it("places a single-node graph and separates ranks by more than a card", () => {
		const { nodes, edges } = toLayout({ nodes: [{ id: "a", inputs: {} }], edges: [] })
		expect(Object.keys(place(arrange(nodes, edges).order))).toEqual(["a"])
		// two ranks (a -> b) are separated on the main axis by at least the card height + the row gap
		const g2 = { nodes: [{ id: "a" }, { id: "b" }] as LayoutNode[], edges: [{ source: "a", target: "b" }] as LayoutEdge[] }
		const pos = arrange(g2.nodes, g2.edges, { direction: "TB" }).positions
		expect(Math.abs(pos.b.y - pos.a.y)).toBeGreaterThanOrEqual(DEFAULT_NODE_SIZE.h)
	})
})

describe("cycle guard (never hangs; the cyclic nodes are flagged in a final rank)", () => {
	it("flags both nodes of a two-node cycle", () => {
		const nodes: LayoutNode[] = [
			{ id: "A", data: { bindings: { x: { node: "B" } } } },
			{ id: "B", data: { bindings: { x: { node: "A" } } } }
		]
		const { ranks, cyclic } = rankNodes(nodes, [])
		expect(cyclic.has("A")).toBe(true)
		expect(cyclic.has("B")).toBe(true)
		expect(ranks.get("A")).toBe(ranks.get("B"))
	})
	it("puts a cycle after the resolvable nodes", () => {
		// R is a root; A and B depend on each other and on R.
		const nodes: LayoutNode[] = [
			{ id: "R", data: {} },
			{ id: "A", data: { bindings: { r: { node: "R" }, b: { node: "B" } } } },
			{ id: "B", data: { bindings: { r: { node: "R" }, a: { node: "A" } } } }
		]
		const { ranks, cyclic } = rankNodes(nodes, [])
		expect(ranks.get("R")).toBe(0)
		expect(cyclic.has("A") && cyclic.has("B")).toBe(true)
		expect(ranks.get("A")).toBeGreaterThan(0)
	})
})
