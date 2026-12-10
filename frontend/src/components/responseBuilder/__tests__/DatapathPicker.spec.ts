/**
 * DatapathPicker (D16): the two-level picker. Mounted over a stub builder context whose writers are spies,
 * so the tests prove the STORED binding is exactly {node, path} (or a for-each + ItemRef) and that NO write
 * ever carries a "*". A block downstream of the configured one is shown disabled ("would create a loop").
 * The full `name:path` renders unclamped, the real value and its type pill show, a list's item count shows,
 * the custom-path note tells resolve from not, and an untrusted value is neutralised. A change block is
 * never offered a for-each (Run once per item / Current item), and a declared `list` output is treated as a
 * list before the block has run. No network.
 */
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const ENTITY_TYPES = [
	{ key: "ip", label: "IP", placeholder: "IP address" },
	{ key: "host", label: "Host", placeholder: "hostname" }
]

function block(id: string, type: string, over: Record<string, unknown> = {}) {
	return {
		id,
		data: {
			def: { type, label: type, inputs: [], ...(over.def as object) },
			bindings: (over.bindings as object) ?? {},
			foreach: (over.foreach as object) ?? null,
			result: over.result ?? null
		}
	}
}

// velociraptor_command is a CHANGE block in production — it can never run in a for-each, so the picker
// offers it no "Run once per item" / "Current item". A write block (comment) is what CAN loop.
const CMD = block("cmd", "velociraptor_command", {
	def: { type: "velociraptor_command", label: "velociraptor_command", inputs: [], risk: "change" }
})
// a change block already carrying a (illegal) for-each: the "Current item" source must still not appear.
const CMD_LOOP = block("cmdloop", "velociraptor_command", {
	def: { type: "velociraptor_command", label: "velociraptor_command", inputs: [], risk: "change" },
	foreach: { node: "es", path: "events" }
})
const COMMENT = block("comment", "comment", { def: { type: "comment", label: "comment", inputs: [], risk: "write" } })
const VT = block("vt", "virustotal_ioc", {
	def: { type: "virustotal_ioc", label: "virustotal_ioc", inputs: [], taint: "untrusted" },
	result: { data: { last_analysis_stats: { malicious: 3 }, harmless: 70, label: "a‮b" } }
})
const ES = block("es", "event_search", {
	def: { type: "event_search", label: "event_search", inputs: [], taint: "untrusted" },
	result: { data: { events: [{ ip: "1.1.1.1" }], total: 1 } }
})
// a block that DECLARES a `list` output (D13) but has NOT run — its list affordances must still show.
const OCTI = block("octi", "opencti_observable", {
	def: {
		type: "opencti_observable",
		label: "opencti_observable",
		inputs: [],
		outputs: [
			{ path: "hashes", type: "list", item_fields: ["algorithm", "hash"] },
			{ path: "score", type: "number" }
		]
	}
})
// the same block after a DRY run (executor stores only {resolved_inputs, dry_run}) — the declared `hashes`
// path is listed declared-only, with no value.
const ODRY = block("odry", "opencti_observable", {
	def: {
		type: "opencti_observable",
		label: "opencti_observable",
		inputs: [],
		outputs: [
			{ path: "hashes", type: "list", item_fields: ["algorithm", "hash"] },
			{ path: "score", type: "number" }
		]
	},
	result: { data: { resolved_inputs: { observable: "1.2.3.4" }, dry_run: true } }
})
// `down` reads cmd, so it is downstream of cmd — picking it for cmd would loop.
const DOWN = block("down", "format", { def: { type: "format", label: "format", inputs: [], taint: "propagate" }, bindings: { x: { node: "cmd", path: "" } } })

const NODE_LABELS: Record<string, string> = {
	cmd: "run_command_1",
	cmdloop: "run_command_2",
	comment: "add_comment_1",
	vt: "virustotal_reputation_1",
	es: "event_search_1",
	octi: "opencti_obs_1",
	odry: "opencti_dry_1",
	down: "down_1"
}

let writers: Record<string, ReturnType<typeof vi.fn>>

function ctx() {
	writers = {
		onBindSelect: vi.fn(),
		setNodeRefPath: vi.fn(),
		setItemRefPath: vi.fn(),
		setForeachNode: vi.fn(),
		setForeachPath: vi.fn()
	}
	return {
		nodes: ref([CMD, CMD_LOOP, COMMENT, VT, ES, OCTI, ODRY, DOWN]),
		edges: ref([]),
		nodeLabels: ref(NODE_LABELS),
		entities: reactive({ ip: "", host: "" }),
		ENTITY_TYPES,
		...writers
	} as Record<string, unknown>
}

const INPUT = { name: "command", label: "Command", kind: "literal" as const, required: true }

function render(props: Record<string, unknown> = {}) {
	return mount(DatapathPicker, {
		props: { node: CMD as any, input: INPUT as any, mode: "input", ...props },
		global: { provide: { [BuilderKey]: ctx() } }
	})
}

async function descendInto(w: ReturnType<typeof render>, label: string) {
	const row = w.findAll("button.rb-dp-row").find(b => b.text().includes(label))
	if (!row) throw new Error(`no source row for ${label}`)
	await row.trigger("click")
}

function leafWith(w: ReturnType<typeof render>, path: string) {
	const leaf = w.findAll(".rb-dp-leaf").find(l => l.text().includes(path))
	if (!leaf) throw new Error(`no leaf for ${path}`)
	return leaf
}

async function clickAct(leaf: ReturnType<typeof leafWith>, pred: (t: string) => boolean) {
	const btn = leaf.findAll("button.rb-dp-act").find(b => pred(b.text()))
	if (!btn) throw new Error("no action button matched")
	await btn.trigger("click")
}

function allArgs(): unknown[] {
	return Object.values(writers).flatMap(fn => fn.mock.calls.flat())
}

beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
afterEach(() => vi.unstubAllGlobals())

describe("datapathPicker — the stored binding is {node, path}", () => {
	it("picking a block field binds {node, path} with no '*'", async () => {
		const w = render()
		await descendInto(w, "virustotal_reputation_1")
		await clickAct(leafWith(w, "last_analysis_stats.malicious"), t => t.includes("Use this field"))
		expect(writers.onBindSelect).toHaveBeenCalledWith(CMD, "command", "__node__:vt")
		expect(writers.setNodeRefPath).toHaveBeenCalledWith(CMD, "command", "last_analysis_stats.malicious")
		expect(allArgs().some(a => String(a).includes("*"))).toBe(false)
	})

	it("'Use whole list' binds the list's own path", async () => {
		const w = render()
		await descendInto(w, "event_search_1")
		await clickAct(leafWith(w, "event_search_1:events"), t => t.includes("Use whole list"))
		expect(writers.setNodeRefPath).toHaveBeenCalledWith(CMD, "command", "events")
	})

	it("'First item's <field>' binds <list>.0.<field>", async () => {
		const w = render()
		await descendInto(w, "event_search_1")
		await clickAct(leafWith(w, "event_search_1:events"), t => t.includes("First item's ip"))
		expect(writers.setNodeRefPath).toHaveBeenCalledWith(CMD, "command", "events.0.ip")
	})

	it("'Run once per item' (on a write block) sets for-each then binds the current item (right order, no '*')", async () => {
		const w = render({ node: COMMENT as any })
		await descendInto(w, "event_search_1")
		await clickAct(leafWith(w, "event_search_1:events"), t => t.includes("Run once per item"))
		expect(writers.setForeachNode).toHaveBeenCalledWith(COMMENT, "es")
		expect(writers.setForeachPath).toHaveBeenCalledWith(COMMENT, "events")
		expect(writers.onBindSelect).toHaveBeenCalledWith(COMMENT, "command", "__item__")
		// setForeachNode (which seeds path='items') must run before setForeachPath
		expect(writers.setForeachNode.mock.invocationCallOrder[0]).toBeLessThan(writers.setForeachPath.mock.invocationCallOrder[0])
		expect(allArgs().some(a => String(a).includes("*"))).toBe(false)
	})
})

describe("datapathPicker — a change block is never put in a for-each", () => {
	it("offers no 'Run once per item' for a change block (it can't loop)", async () => {
		const w = render({ node: CMD as any })
		await descendInto(w, "event_search_1")
		const leaf = leafWith(w, "event_search_1:events")
		// the list affordances a change block MAY use are still there
		expect(leaf.findAll("button.rb-dp-act").some(b => b.text().includes("Use whole list"))).toBe(true)
		// but never the for-each one
		expect(leaf.findAll("button.rb-dp-act").some(b => b.text().includes("Run once per item"))).toBe(false)
		expect(writers.setForeachNode).not.toHaveBeenCalled()
	})

	it("hides the 'Current item' source for a change block even when one is set", () => {
		const w = render({ node: CMD_LOOP as any })
		expect(w.text()).not.toContain("Current item")
	})
})

describe("datapathPicker — declared list outputs (D13) before any run", () => {
	it("treats a declared `list` output as a list, with its item fields and the loop action", async () => {
		const w = render({ node: COMMENT as any })
		await descendInto(w, "opencti_obs_1")
		const leaf = leafWith(w, "opencti_obs_1:hashes")
		const labels = leaf.findAll("button.rb-dp-act").map(b => b.text())
		expect(labels.some(t => t.includes("Use whole list"))).toBe(true)
		expect(labels.some(t => t.includes("First item's algorithm"))).toBe(true)
		expect(labels.some(t => t.includes("First item's hash"))).toBe(true)
		expect(labels.some(t => t.includes("Run once per item"))).toBe(true)
		// its pill reads "list", and it carries no value yet (declared, not run)
		expect(leaf.text()).toContain("list")
		expect(leaf.text()).toContain("declared")
		expect(leaf.find(".rb-dp-val").exists()).toBe(false)
	})

	it("offers a declared list in for-each mode before a run", async () => {
		const w = render({ node: COMMENT as any, mode: "foreach" })
		await descendInto(w, "opencti_obs_1")
		await clickAct(leafWith(w, "opencti_obs_1:hashes"), t => t.includes("Loop over this list"))
		expect(writers.setForeachNode).toHaveBeenCalledWith(COMMENT, "octi")
		expect(writers.setForeachPath).toHaveBeenCalledWith(COMMENT, "hashes")
	})

	it("after only a DRY run the declared path is listed without a value", async () => {
		const w = render()
		await descendInto(w, "opencti_dry_1")
		const leaf = leafWith(w, "opencti_dry_1:hashes")
		expect(leaf.text()).toContain("declared · no run yet")
		expect(leaf.find(".rb-dp-val").exists()).toBe(false)
	})
})

describe("datapathPicker — downstream is disabled, custom path is guarded", () => {
	it("a downstream block is disabled and cannot be picked", async () => {
		const w = render()
		const row = w.findAll("button.rb-dp-row").find(b => b.text().includes("down_1"))
		expect(row?.attributes("disabled")).toBeDefined()
		expect(row?.text()).toContain("would create a loop")
		await row?.trigger("click")
		expect(writers.onBindSelect).not.toHaveBeenCalled()
	})

	it("a '*' path writes nothing while another invalid path applies (and still resolves nothing)", async () => {
		const w = render()
		await descendInto(w, "virustotal_reputation_1")
		const custom = w.find('input[aria-label="Custom datapath"]')
		await custom.setValue("foo.*")
		const useBtn = () => w.findAll("button.rb-dp-act").find(b => b.text().trim() === "Use")
		expect(useBtn()?.attributes("disabled")).toBeDefined()
		await custom.setValue("does.not.exist")
		expect(useBtn()?.attributes("disabled")).toBeUndefined()
		await useBtn()?.trigger("click")
		expect(writers.setNodeRefPath).toHaveBeenCalledWith(CMD, "command", "does.not.exist")
		expect(allArgs().some(a => String(a).includes("*"))).toBe(false)
	})

	it("the custom-path note tells a resolving path from one that doesn't", async () => {
		const w = render()
		await descendInto(w, "virustotal_reputation_1")
		const custom = w.find('input[aria-label="Custom datapath"]')
		await custom.setValue("harmless")
		expect(w.find(".rb-dp-custom-note").text()).toContain("resolves to:")
		expect(w.find(".rb-dp-custom-note").text()).toContain("70")
		await custom.setValue("nope.nope")
		expect(w.find(".rb-dp-custom-note").text()).toContain("doesn't resolve in the last run")
	})
})

describe("datapathPicker — rendering", () => {
	it("shows the full name:path unclamped and neutralises an untrusted value", async () => {
		const w = render()
		await descendInto(w, "virustotal_reputation_1")
		expect(w.text()).toContain("virustotal_reputation_1:last_analysis_stats.malicious")
		// the untrusted value a‮b is shown through visibleText (the bidi char becomes a marker)
		const leaf = leafWith(w, "virustotal_reputation_1:label")
		expect(leaf.text()).toContain("U+202E")
		expect(leaf.text()).not.toContain("‮")
	})

	it("shows a leaf's real value and its type pill", async () => {
		const w = render()
		await descendInto(w, "virustotal_reputation_1")
		const leaf = leafWith(w, "virustotal_reputation_1:last_analysis_stats.malicious")
		expect(leaf.find(".rb-dp-pill").text()).toBe("number")
		expect(leaf.find(".rb-dp-val").text()).toContain("3")
	})

	it("shows a list's item count", async () => {
		const w = render()
		await descendInto(w, "event_search_1")
		const leaf = leafWith(w, "event_search_1:events")
		expect(leaf.text()).toContain("1 items")
	})
})
