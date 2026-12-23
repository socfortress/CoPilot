/**
 * BlockPreRun (board A4): a block in Run before it has a result. It says what the block will receive: a run input's
 * value and whether it came from the alert or was typed, a value set on the block, a value an earlier block produces
 * (named by that block, never resolved), an unset input as a problem; the approval a change needs; the branch the block
 * hangs on (from its incoming edges); and "Edit this block in Build".
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockPreRun from "../BlockPreRun.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const HOST = { name: "hostname", label: "Host", kind: "entity", required: true }
const REASON = { name: "reason", label: "Reason", kind: "text", required: true }
const RLO = "\u202E"

function quarantine(bindings: Record<string, unknown>) {
	return {
		id: "quar",
		data: {
			def: { type: "velociraptor_quarantine", label: "Quarantine host", category: "response", risk: "change", inputs: [HOST, REASON] },
			bindings
		}
	}
}
const decision = {
	id: "dec",
	data: {
		def: {
			type: "decision",
			label: "Decision",
			category: "logic",
			inputs: [
				{ name: "value", label: "Value", kind: "text", required: true },
				{ name: "operator", label: "Condition", kind: "select", required: true, options: ["equals"] },
				{ name: "compare", label: "Compare to", kind: "text", required: false }
			]
		},
		bindings: { value: { node: "ask", path: "answer" }, operator: "equals", compare: "Quarantine" }
	}
}
const ask = { id: "ask", data: { def: { type: "prompt", label: "Prompt analyst", category: "prompt", inputs: [] }, bindings: {} } }
const lookup = { id: "vt", data: { def: { type: "virustotal_ioc", label: "VirusTotal lookup", category: "enrichment", inputs: [] }, bindings: {} } }

function render(node: unknown, over: Record<string, unknown> = {}, props: Record<string, unknown> = {}) {
	const setMode = vi.fn()
	const openBlockConfig = vi.fn()
	const ctx = {
		nodes: ref([node, decision, ask, lookup]),
		edges: ref([] as { id: string; source: string; target: string; branch?: string }[]),
		nodeLabels: ref({ quar: "Quarantine host", dec: "Is it Quarantine?", ask: "Ask: false positive?", vt: "VirusTotal lookup" }),
		entities: reactive<Record<string, string>>({ host: "WIN-ACME-01" }),
		candidatesFor: (type: string) => (type === "host" ? [{ value: "WIN-ACME-01", source: "asset" }] : []),
		launchedAlertId: ref<number | null>(5),
		setMode,
		openBlockConfig,
		...over
	}
	const w = mount(BlockPreRun, { props: { node, tab: "inputs", ...props } as never, global: { provide: { [BuilderKey]: ctx as never } } })
	return { w, setMode, openBlockConfig }
}
const row = (w: ReturnType<typeof render>["w"], name: string) => w.get(`[data-test="pre-row-${name}"]`)

describe("blockPreRun: what the block will receive", () => {
	it("names the alert the run is on, or the typed run inputs when none is loaded", () => {
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason: "Confirmed" }))
		expect(w.get("[data-test=pre-lead]").text()).toBe("What this block will receive on alert #5.")
		const typed = render(quarantine({ hostname: { entity: "host" }, reason: "Confirmed" }), { launchedAlertId: ref(null) })
		expect(typed.w.get("[data-test=pre-lead]").text()).toBe("What this block will receive from the run inputs typed in the Run pane.")
	})

	it("a run input shows its value in mono and says it came from the alert", () => {
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason: "Confirmed" }))
		const host = row(w, "hostname")
		expect(host.get(".rb-pre-k").text()).toBe("Host")
		expect(host.get(".rb-pre-val").text()).toBe("WIN-ACME-01")
		expect(host.get(".rb-pre-val").classes()).toContain("rbc-mono")
		expect(host.get(".rbc-tag").text()).toBe("from the alert")
		expect(host.get(".rbc-tag").classes()).toContain("rbc-tag--pri")
	})

	it("a run input the alert did not offer, or with no alert loaded, was typed", () => {
		const edited = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), { entities: reactive({ host: "other-host" }) })
		expect(row(edited.w, "hostname").get(".rbc-tag").text()).toBe("typed")
		const noAlert = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), { launchedAlertId: ref(null) })
		expect(row(noAlert.w, "hostname").get(".rbc-tag").text()).toBe("typed")
	})

	it("a run input with no value is a problem that says where to set it, never an invented value", () => {
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), { entities: reactive({ host: "" }) })
		const host = row(w, "hostname")
		expect(host.get(".rb-pre-bad").text()).toBe("Not set")
		expect(host.get(".rbc-tag").text()).toBe("run input: host")
		expect(host.get(".rb-pre-warn").text()).toBe("Set it in the Run pane, under Runs on.")
	})

	it("a value typed on the block is said so, whole and as text", () => {
		const reason = `Malicious <b>PowerShell</b> confirmed${RLO}`
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason }))
		const r = row(w, "reason")
		expect(r.get(".rb-pre-val").text()).toBe("Malicious <b>PowerShell</b> confirmed⟨U+202E⟩")
		expect(r.find("b").exists()).toBe(false)
		expect(r.get(".rbc-tag").text()).toBe("set on the block")
	})

	it("a value an earlier block produces names that block and its path, and says it exists only once that block has run", () => {
		const { w } = render(quarantine({ hostname: { node: "vt", path: "data.host" }, reason: "x" }))
		const host = row(w, "hostname")
		expect(host.get(".rb-pre-val").text()).toBe("data.host")
		expect(host.get(".rbc-tag").text()).toBe("from VirusTotal lookup")
		expect(host.get(".rb-pre-later").text()).toBe("Known once VirusTotal lookup has run.")
		// nothing is resolved here: no value of the earlier block is shown
		expect(host.text()).not.toContain("WIN-ACME-01")
	})

	it("an optional block output says what it reads when that block doesn't run", () => {
		const { w } = render(quarantine({ hostname: { node: "vt", path: "data.host", optional: true, default: "fallback-host" }, reason: "x" }))
		expect(row(w, "hostname").get("[data-test=pre-optional]").text()).toBe("if that block doesn't run: fallback-host")
	})

	it("a required input left unset reads as a problem", () => {
		const { w } = render(quarantine({ hostname: { entity: "host" } }))
		expect(row(w, "reason").get(".rb-pre-bad").text()).toBe("Required · not set")
	})

	it("a block with no inputs says so", () => {
		const { w } = render(lookup)
		expect(w.get("[data-test=pre-no-inputs]").text()).toBe("This block takes no inputs.")
	})

	it("a reopened run that kept no bindings says the inputs were not stored, never 'not set'", () => {
		const { w } = render(quarantine({}), { replayRunId: ref("r1") })
		expect(w.get("[data-test=pre-not-stored]").text()).toBe("Not stored with a reopened run")
		expect(w.find(".rb-pre-row").exists()).toBe(false)
	})
})

describe("blockPreRun: the approval and the branch", () => {
	it("a change says it needs approval; a read block does not", () => {
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason: "x" }))
		const note = w.get("[data-test=pre-approval]")
		expect(note.text()).toContain("Needs approval.")
		expect(note.text()).toContain("the change then runs as the approver")
		expect(note.find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
		expect(render(lookup).w.find("[data-test=pre-approval]").exists()).toBe(false)
	})

	it("names the Decision the block follows and the branch's word, with the Decision's sentence", () => {
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), {
			edges: ref([{ id: "e1", source: "dec", target: "quar", branch: "true" }])
		})
		const box = w.get("[data-test=pre-conditions]")
		expect(box.get(".rbc-lb").text()).toBe("Runs only if")
		const card = box.get(".rb-pre-cond")
		expect(card.text()).toContain("“Is it Quarantine?” is True")
		expect(card.get("b").text()).toBe("True")
		// what "True" means: the Decision's own sentence, its operands whole
		expect(card.text()).toContain("Quarantine")
		expect(card.text()).toContain("Ask: false positive?")
	})

	it("a failure path reads 'fails'; a plain edge out of a Decision reads its condition met; a plain edge elsewhere is no condition", () => {
		const fail = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), {
			edges: ref([{ id: "e1", source: "vt", target: "quar", branch: "failure" }])
		})
		expect(fail.w.get(".rb-pre-cond").text()).toContain("“VirusTotal lookup” fails")
		const plain = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), { edges: ref([{ id: "e1", source: "dec", target: "quar" }]) })
		expect(plain.w.get(".rb-pre-cond").text()).toContain("“Is it Quarantine?” has run and its condition was met")
		const order = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), { edges: ref([{ id: "e1", source: "vt", target: "quar" }]) })
		expect(order.w.find("[data-test=pre-conditions]").exists()).toBe(false)
	})

	it("several branches are listed under a neutral label", () => {
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason: "x" }), {
			edges: ref([
				{ id: "e1", source: "dec", target: "quar", branch: "false" },
				{ id: "e2", source: "vt", target: "quar", branch: "failure" }
			])
		})
		expect(w.get("[data-test=pre-conditions] .rbc-lb").text()).toBe("Hangs on these branches")
		expect(w.findAll(".rb-pre-cond")).toHaveLength(2)
	})
})

describe("blockPreRun: its views and its command", () => {
	it("'Edit this block in Build' switches to Build and opens the block's settings", async () => {
		const { w, setMode, openBlockConfig } = render(quarantine({ hostname: { entity: "host" }, reason: "x" }))
		await w.get("[data-test=pre-edit]").trigger("click")
		expect(setMode).toHaveBeenCalledWith("build")
		expect(openBlockConfig).toHaveBeenCalledWith("quar")
	})

	it("the views are Inputs and a disabled Result; Log is listed only when offered, and shows the host's slot", async () => {
		const { w } = render(quarantine({ hostname: { entity: "host" }, reason: "x" }))
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["Inputs", "Result"])
		expect(w.get("[data-testid=data-block-tab-result]").attributes("disabled")).toBeDefined()
		const withLog = mount(BlockPreRun, {
			props: { node: quarantine({ hostname: { entity: "host" }, reason: "x" }), tab: "log", logTab: true } as never,
			slots: { log: () => h("div", { class: "log-slot" }, "the block's log") },
			global: { provide: { [BuilderKey]: { nodes: ref([]), setMode: vi.fn() } as never } }
		})
		expect(withLog.findAll("[role=tab]").map(t => t.text())).toEqual(["Inputs", "Result", "Log"])
		expect(withLog.get("[data-testid=data-block-tab-log]").attributes("aria-selected")).toBe("true")
		expect(withLog.find(".log-slot").exists()).toBe(true)
		expect(withLog.find("[data-test=pre-lead]").exists()).toBe(false)
		await withLog.get("[data-testid=data-block-tab-inputs]").trigger("click")
		expect(withLog.emitted("update:tab")?.[0]).toEqual(["inputs"])
	})

	it("says that only a run shows what the block returns (RB-24)", () => {
		const { w } = render(lookup)
		expect(w.text()).toContain("No results yet. Run the playbook to see what this block returns; a dry run shows only whether each block would run, as it runs nothing.")
	})
})
