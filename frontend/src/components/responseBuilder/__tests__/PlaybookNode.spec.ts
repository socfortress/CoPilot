/**
 * PlaybookNode (D01): the block card shows every identifier and binding in full, collapses long text
 * behind a visible toggle, and never lets Vue Flow's slot props reach its DOM.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import Breakable from "../Breakable.vue"
import PlaybookNode from "../PlaybookNode.vue"

vi.mock("@vue-flow/core", () => ({
	// Expose the handle's type and resolved position so a test can assert the D12 direction wiring.
	Handle: defineComponent({
		name: "Handle",
		props: { type: String, position: String, id: String, style: [String, Object] },
		setup: props => () => h("span", { class: "handle-stub", "data-type": props.type, "data-position": props.position, "data-id": props.id })
	}),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const ACTION: PlaybookNodeType = {
	type: "copilot_action",
	label: "CoPilot Action",
	category: "response",
	description: "Run a CoPilot Action",
	icon: "carbon:play-filled-alt",
	inputs: [
		{ name: "hostname", label: "Host", kind: "entity", entity_type: "host", required: true },
		{ name: "action_name", label: "Action", kind: "select", required: true },
		{ name: "parameters", label: "Parameters", kind: "literal", required: false }
	],
	required_scopes: [],
	output_kind: "result",
	risk: "change"
}
const COMMENT: PlaybookNodeType = {
	type: "alert_comment",
	label: "Comment on alert",
	category: "action",
	description: "Comment",
	icon: "carbon:chat",
	inputs: [{ name: "body", label: "Comment", kind: "entity", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "write"
}

const BLOCK = "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"
const UNBLOCK = "WINDOWS-FIREWALL-IP-UNBLOCK-COPILOT-ACTION"

function card(def: PlaybookNodeType, bindings: Record<string, any>, result: PlaybookNodeRun | null = null, attrs: Record<string, unknown> = {}) {
	return mount(PlaybookNode, {
		props: {
			id: "n1",
			data: { def, bindings, result },
			nodeLabels: { vt: "VirusTotal reputation", n1: def.label },
			entities: { host: "ws-01" }
		},
		attrs
	})
}

describe("playbookNode", () => {
	it("keeps Vue Flow's slot props off the DOM", () => {
		const w = card(ACTION, { hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, null, {
			position: { x: 1, y: 2 },
			dimensions: { width: 300, height: 100 },
			isValidTargetPos: () => true
		})
		expect(w.html()).not.toContain("[object Object]")
		expect(w.html()).not.toContain("function")
	})

	it("shows the full action names, so block and unblock differ", () => {
		const a = card(ACTION, { hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }).text()
		const b = card(ACTION, { hostname: { entity: "host" }, action_name: UNBLOCK, parameters: "" }).text()
		expect(a).toContain(BLOCK)
		expect(b).toContain(UNBLOCK)
		expect(a).not.toContain(UNBLOCK)
		expect(a).not.toBe(b)
	})

	it("reads a node-bound input by the block's label and datapath", () => {
		const w = card(COMMENT, { body: { node: "vt", path: "last_analysis_stats.malicious" } })
		expect(w.text()).toContain("← VirusTotal reputation:last_analysis_stats.malicious")
		expect(w.text()).toContain("Writes to CoPilot")
		expect(w.text()).toContain("Visible to customer")
	})

	it("collapses a long literal behind a toggle that never hides the text", async () => {
		const ten = Array.from({ length: 10 }, (_, i) => `line ${i + 1}`).join("\n")
		const w = card(COMMENT, { body: ten })
		const btn = w.find("button.pb-more.nodrag")
		expect(btn.exists()).toBe(true)
		expect(btn.text()).toBe("Show all (10 lines)")
		expect(btn.attributes("aria-expanded")).toBe("false")
		expect(w.text()).toContain("line 10")
		await btn.trigger("click")
		expect(w.find("button.pb-more").attributes("aria-expanded")).toBe("true")
		expect(w.find("button.pb-more").text()).toBe("Show less")
		expect(w.text()).toContain("line 10")
	})

	it("shows the run status as an icon and a word", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "copilot_action", status: "awaiting_approval", summary: "" }
		const w = card(ACTION, { hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, result)
		const chip = w.find(".pb-status")
		expect(chip.text()).toBe("Awaiting approval")
		expect(chip.find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
	})

	it("renders badges as icon plus word", () => {
		const w = card(ACTION, { hostname: { entity: "host" }, action_name: BLOCK, parameters: "" })
		const badges = w.findAll(".pb-badge")
		expect(badges.length).toBeGreaterThan(0)
		for (const b of badges) {
			expect(b.find(".icon-stub").exists()).toBe(true)
			expect(b.text().length).toBeGreaterThan(0)
		}
		expect(badges.map(b => b.text())).toContain("Needs approval")
	})

	it("hides input rows for a reopened run that kept no bindings", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "alert_comment", status: "ok", summary: "Commented" }
		const w = card(COMMENT, {}, result)
		expect(w.text()).toContain("Inputs are not stored with a reopened run")
		expect(w.text()).not.toContain("not set")
	})
})

describe("breakable", () => {
	it("renders segments as text with <wbr> between them", () => {
		const w = mount(Breakable, { props: { text: "a.b.c" } })
		expect(w.findAll("wbr")).toHaveLength(2)
		expect(w.text()).toBe("a.b.c")
	})
})

// --- D09: block name, "App · action" subtitle, note icon --------------------------------------------

function named(def: PlaybookNodeType, data: Record<string, any>) {
	return mount(PlaybookNode, {
		props: { id: "n1", data: { def, bindings: {}, result: null, ...data }, playbookNames: {} }
	})
}

describe("playbookNode: names and subtitle (D09)", () => {
	it("shows the block name in the title", () => {
		const w = named(ACTION, { name: "firewall_ip_block_1", bindings: { action_name: BLOCK } })
		expect(w.find(".pb-title").text()).toBe("firewall_ip_block_1")
	})

	it("falls back to the block label when there is no name", () => {
		const w = named(ACTION, { bindings: { action_name: BLOCK } })
		expect(w.find(".pb-title").text()).toBe("CoPilot Action")
	})

	it("reads the subtitle as App · action, block and unblock differing", () => {
		const block = named(ACTION, { bindings: { action_name: BLOCK } })
		expect(block.find(".pb-subtitle").text().replace(/\s+/g, " ")).toBe("CoPilot Actions · Firewall IP block")
		const unblock = named(ACTION, { bindings: { action_name: UNBLOCK } })
		expect(unblock.find(".pb-subtitle").text()).toContain("Firewall IP unblock")
	})

	it("shows a note icon whose title holds the note", () => {
		const w = named(ACTION, { notes: "watch the parameters", bindings: { action_name: BLOCK } })
		const note = w.find(".pb-note")
		expect(note.exists()).toBe(true)
		expect(note.attributes("title")).toBe("watch the parameters")
		expect(note.find(".icon-stub").attributes("data-icon")).toBe("carbon:notebook")
	})

	it("has no note icon without a note", () => {
		const w = named(ACTION, { bindings: { action_name: BLOCK } })
		expect(w.find(".pb-note").exists()).toBe(false)
	})
})

// --- review fixes ----------------------------------------------------------------------------------

const COMMAND: PlaybookNodeType = {
	type: "velociraptor_command",
	label: "Run command",
	category: "response",
	description: "Run a command",
	icon: "carbon:terminal",
	inputs: [
		{ name: "hostname", label: "Host", kind: "entity", entity_type: "host", required: true },
		{ name: "shell", label: "Shell", kind: "select", required: true },
		{ name: "command", label: "Command", kind: "literal", required: true }
	],
	required_scopes: [],
	output_kind: "result",
	risk: "change"
}
const SUB: PlaybookNodeType = {
	type: "subplaybook",
	label: "Run sub-playbook",
	category: "logic",
	description: "Run a playbook",
	icon: "carbon:flow",
	inputs: [{ name: "playbook", label: "Playbook", kind: "literal", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}

describe("playbookNode: review fixes", () => {
	it.each(["constructor", "__proto__", "toString"])("renders a %s entity binding as an unknown-input row", name => {
		const w = card(ACTION, { hostname: { entity: name }, action_name: BLOCK, parameters: "" })
		expect(w.find(".pb-node").exists()).toBe(true)
		expect(w.text()).toContain(`input:${name}`)
		expect(w.text()).toContain("Not a run input")
		expect(w.find(".pb-in-bad").exists()).toBe(true)
		expect(w.html()).not.toContain("native code")
	})

	it("shows a bidi override in a command as a visible marker, with a warning", () => {
		const w = card(COMMAND, { hostname: { entity: "host" }, shell: "Windows.System.PowerShell", command: "whoami‮txt.exe" })
		expect(w.text()).toContain("whoami⟨U+202E⟩txt.exe")
		expect(w.html()).not.toContain("‮")
		expect(w.find(".pb-hidden-warn").exists()).toBe(true)
	})

	it("shows zero-width characters in a label, identifier and summary as markers", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "copilot_action", status: "ok", summary: "done​" }
		const w = card({ ...ACTION, label: "Act​ion" }, { hostname: { entity: "host" }, action_name: `BLO‍CK`, parameters: "" }, result)
		expect(w.text()).toContain("Act⟨U+200B⟩ion")
		expect(w.text()).toContain("BLO⟨U+200D⟩CK")
		expect(w.text()).toContain("done⟨U+200B⟩")
		expect(w.find(".pb-hidden-warn").exists()).toBe(true)
	})

	it("has no hidden-character warning on plain text", () => {
		const w = card(COMMAND, { hostname: { entity: "host" }, shell: "Windows.System.PowerShell", command: "Get-Process" })
		expect(w.find(".pb-hidden-warn").exists()).toBe(false)
	})

	it("awaiting approval: shows the inputs the run recorded, not edited canvas bindings", () => {
		const result: PlaybookNodeRun = {
			node_id: "n1",
			node_type: "copilot_action",
			status: "awaiting_approval",
			summary: "Awaiting approval to run a change action",
			data: { pending_inputs: { hostname: "ws-01", action_name: BLOCK, parameters: "" } }
		}
		// The analyst changed the action in the panel after launch; Approve still runs BLOCK.
		const w = card(ACTION, { hostname: { entity: "host" }, action_name: UNBLOCK, parameters: "" }, result)
		expect(w.text()).toContain(BLOCK)
		expect(w.text()).not.toContain(UNBLOCK)
		expect(w.text()).toContain("ws-01")
		expect(w.text()).toContain("Inputs as launched: what Approve runs")
	})

	it("reopened run awaiting approval: names the pending action, never 'Choose an action'", () => {
		const result: PlaybookNodeRun = {
			node_id: "n1",
			node_type: "copilot_action",
			status: "awaiting_approval",
			summary: "",
			data: { pending_inputs: { hostname: "ws-01", action_name: BLOCK } }
		}
		const w = card(ACTION, {}, result)
		expect(w.text()).toContain(BLOCK)
		expect(w.text()).not.toContain("Choose an action")
		expect(w.text()).not.toContain("Inputs are not stored")
	})

	it("reopened run that executed: names what ran", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "copilot_action", status: "ok", summary: "Ran", data: { action: UNBLOCK } }
		const w = card(ACTION, {}, result)
		expect(w.find(".pb-ident").text()).toBe(UNBLOCK)
		expect(w.text()).not.toContain("Choose an action")
	})

	it("reopened run with nothing recorded: a plain note, no warning icon", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "copilot_action", status: "error", summary: "", error: "x" }
		const w = card(ACTION, {}, result)
		const ident = w.find(".pb-ident")
		expect(ident.text()).toBe("Not stored with a reopened run")
		expect(ident.find(".icon-stub").exists()).toBe(false)
	})

	it("maps a broken registry icon to one Carbon has", () => {
		const w = card({ ...ACTION, icon: "carbon:virus-scan" }, { hostname: { entity: "host" }, action_name: BLOCK })
		expect(w.find(".pb-tile .icon-stub").attributes("data-icon")).toBe("carbon:scan-alt")
	})

	it("names a sub-playbook by its playbook, with the id under it", () => {
		const w = mount(PlaybookNode, {
			props: {
				id: "n1",
				data: { def: SUB, bindings: { playbook: "7" }, result: null },
				playbookNames: { "7": "Enrich & escalate" }
			}
		})
		const ident = w.find(".pb-ident")
		expect(ident.find(".pb-ident-name").text()).toBe("Enrich & escalate")
		expect(ident.text()).toContain("7")
	})

	it("reads a parameter as NAME = value on one line", () => {
		const w = card(ACTION, { hostname: { entity: "host" }, action_name: BLOCK, parameters: "{\"LOOKBACK_HOURS\":\"24\"}" })
		const param = w.find(".pb-param")
		expect(param.text()).toBe("LOOKBACK_HOURS = 24")
	})

	it("keeps Show more / Show all keys away from Vue Flow's node keyboard handler", () => {
		const ten = Array.from({ length: 10 }, (_, i) => `line ${i + 1}`).join("\n")
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "alert_comment", status: "ok", summary: ten }
		const w = card(COMMENT, { body: ten }, result)
		const buttons = w.findAll("button.pb-more")
		expect(buttons).toHaveLength(2)
		for (const b of buttons) expect(b.classes()).toEqual(expect.arrayContaining(["nodrag", "nopan", "nokey"]))
	})
})

// --- D12: overview collapse, direction-driven handles, the "Go to block" pulse ----------------------

function d12(bindings: Record<string, any>, extra: Record<string, unknown>, def: PlaybookNodeType = ACTION) {
	return mount(PlaybookNode, {
		props: { id: "n1", data: { def, bindings, result: null }, entities: { host: "ws-01" }, ...extra }
	})
}

describe("playbookNode: D12 (overview, direction, pulse)", () => {
	it("below 50% zoom (Overview) shows the tile, the status and the name only: no line under it, no input rows", () => {
		const w = d12({ hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, { zoom: 0.3 })
		expect(w.find(".pb-node").classes()).toEqual(expect.arrayContaining(["overview", "lod-overview"]))
		expect(w.find(".pb-title").text()).toBe("CoPilot Action")
		expect(w.find(".pb-tile .icon-stub").exists()).toBe(true)
		expect(w.find(".pb-subtitle").exists()).toBe(false)
		// the detailed per-input rows, the description and the identifier are not rendered in overview
		expect(w.find(".pb-in").exists()).toBe(false)
		expect(w.find(".pb-inputs").exists()).toBe(false)
		expect(w.find(".pb-desc").exists()).toBe(false)
		expect(w.find(".pb-ident").exists()).toBe(false)
	})

	it("from 50% to 90% zoom (Compact) is one row: the tile, the name with its app under it, no input rows", () => {
		for (const zoom of [0.5, 0.7, 0.89]) {
			const w = d12({ hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, { zoom })
			expect(w.find(".pb-node").classes()).toEqual(expect.arrayContaining(["compact", "lod-compact"]))
			expect(w.find(".pb-node").classes()).not.toContain("overview")
			expect(w.find(".pb-title").text()).toBe("CoPilot Action")
			// "app · action" is too long for the row: the app alone, the whole of it in the title
			expect(w.find(".pb-subtitle").text()).toBe("CoPilot Actions")
			expect(w.find(".pb-subtitle").attributes("title")).toBe("CoPilot Actions · Firewall IP block")
			expect(w.find(".pb-in").exists()).toBe(false)
			expect(w.find(".pb-desc").exists()).toBe(false)
			expect(w.find(".pb-foot").exists()).toBe(false)
		}
	})

	it("a short app and action are both on the Compact row's line, and the Detail card always says both", () => {
		const short = mount(PlaybookNode, { props: { id: "n1", data: { def: COMMENT, bindings: {}, result: null }, zoom: 0.7 } }).find(".pb-subtitle")
		expect(short.text()).toContain(" · ")
		expect(short.attributes("title")).toBeUndefined()
		const detail = d12({ hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, { zoom: 1 }).find(".pb-subtitle")
		expect(detail.text().replace(/\s+/g, " ")).toBe("CoPilot Actions · Firewall IP block")
		expect(detail.attributes("title")).toBeUndefined()
	})

	it("a port is a point on the card's edge at every zoom (a line ends on the card), its ring drawn on it", () => {
		const src = readFileSync(join(__dirname, "..", "PlaybookNode.vue"), "utf8")
		const port = src.match(/\n\.pb-handle \{[\s\S]*?\n\}/)?.[0] ?? ""
		// the handle's own box never follows the zoom: Vue Flow measures it once, and the line ends where it was measured
		expect(port.split("&::after")[0]).toMatch(/width: 1px;\s*min-width: 0;\s*height: 1px;\s*min-height: 0;/)
		expect(port.split("&::after")[0]).not.toContain("--rb-k")
		expect(port.split("&::after")[1]).toContain("width: calc(9px * var(--rb-k, 1));")
	})

	it("a Compact row's line is the run's once the block has a result: a short result alone, the glyph saying how it ended", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "copilot_action", status: "error", summary: "", error: "Wazuh is not configured" }
		const w = mount(PlaybookNode, {
			props: { id: "n1", data: { def: ACTION, bindings: { hostname: { entity: "host" }, action_name: BLOCK }, result }, entities: { host: "ws-01" }, zoom: 0.7 }
		})
		const line = w.find("[data-test=pb-line]")
		expect(line.text()).toBe("Wazuh is not configured")
		expect(line.classes()).toContain("ink-error")
		expect(w.find(".pb-subtitle").exists()).toBe(false)
		// the status glyph keeps its icon and its word (for a screen reader, and in its title)
		expect(w.find(".pb-status .icon-stub").attributes("data-icon")).toBe("carbon:warning-filled")
		expect(w.find(".pb-status").text()).toBe("Error")
		expect(w.find(".pb-status").attributes("title")).toBe("Error")
		// a long result stays on the Detail card and in the Data pane: the row says the status alone
		const long: PlaybookNodeRun = { ...result, error: "x".repeat(37) }
		const l = mount(PlaybookNode, { props: { id: "n1", data: { def: ACTION, bindings: {}, result: long }, zoom: 0.7 } })
		expect(l.find("[data-test=pb-line]").text()).toBe("Error")
		expect(l.find("[data-test=pb-line]").attributes("title")).toBe("x".repeat(37))
	})

	it("a Compact row keeps the status's words for a block that did not simply end, and for a dry run", () => {
		const line = (result: Partial<PlaybookNodeRun>) =>
			mount(PlaybookNode, {
				props: { id: "n1", data: { def: ACTION, bindings: {}, result: { node_id: "n1", node_type: "copilot_action", status: "ok", summary: "", ...result } as PlaybookNodeRun }, zoom: 0.7 }
			})
				.find("[data-test=pb-line]")
				.text()
				.replace(/\s+/g, " ")
		expect(line({ status: "skipped", summary: "Branch not taken" })).toBe("Skipped · Branch not taken")
		expect(line({ status: "ok", summary: "3 rows" })).toBe("3 rows")
		// a summary that opens with the status's own words is said once, here and on the Detail card
		expect(line({ status: "skipped", summary: "Skipped — not met" })).toBe("Skipped")
		const detail = mount(PlaybookNode, {
			props: { id: "n1", data: { def: ACTION, bindings: {}, result: { node_id: "n1", node_type: "copilot_action", status: "skipped", summary: "Skipped — not met" } as PlaybookNodeRun }, zoom: 1 }
		})
		expect(detail.find(".pb-res-text").text()).toBe("Skipped — not met")
		// a dry run's summary repeats its status ("Dry run — would execute"): said once
		expect(line({ status: "ok", summary: "Dry run — would execute", data: { dry_run: true } })).toBe("Would run")
	})

	it("a block that needs an approval carries a lock until a run reaches it, at every level", () => {
		for (const zoom of [1, 0.7, 0.3]) {
			const w = d12({ hostname: { entity: "host" }, action_name: BLOCK }, { zoom })
			const lock = w.find("[data-test=pb-lock]")
			expect(lock.exists(), `zoom ${zoom}`).toBe(true)
			expect(lock.attributes("aria-label")).toBe("Needs approval")
			expect(lock.attributes("title")).toBe("Needs approval")
			expect(lock.find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
		}
		const run: PlaybookNodeRun = { node_id: "n1", node_type: "copilot_action", status: "awaiting_approval", summary: "" }
		const w = mount(PlaybookNode, { props: { id: "n1", data: { def: ACTION, bindings: {}, result: run }, zoom: 0.7 } })
		expect(w.find("[data-test=pb-lock]").exists()).toBe(false)
		expect(w.find(".pb-status").text()).toBe("Awaiting approval")
		// a block that needs none has no lock
		expect(mount(PlaybookNode, { props: { id: "c1", data: { def: COMMENT, bindings: {}, result: null } } }).find("[data-test=pb-lock]").exists()).toBe(false)
	})

	it("in Run, a block the run on the canvas has not reached steps back and says 'Not started'; never in Build", () => {
		const ctx = (readOnly: boolean, rows: number) => ({ canvasReadOnly: ref(readOnly), runNodes: ref(Array.from({ length: rows }, (_, i) => ({ node_id: `r${i}` }))) })
		const card = (c: unknown, zoom: number) =>
			mount(PlaybookNode, { props: { id: "n1", data: { def: COMMENT, bindings: {}, result: null }, zoom }, global: { provide: { [BuilderKey as symbol]: c } } })
		const idle = card(ctx(true, 3), 0.7)
		expect(idle.find(".pb-node").classes()).toContain("st-idle")
		expect(idle.find("[data-test=pb-line]").text()).toBe("Not started")
		expect(idle.find(".pb-subtitle").exists()).toBe(false)
		// at the Detail level the card steps back too, and keeps what it shows in Build
		expect(card(ctx(true, 3), 1).find(".pb-node").classes()).toContain("st-idle")
		// Build (the graph is being edited), or no run on the canvas: the block is drawn as built
		for (const c of [ctx(false, 3), ctx(true, 0)]) {
			const w = card(c, 0.7)
			expect(w.find(".pb-node").classes()).not.toContain("st-idle")
			expect(w.find("[data-test=pb-line]").exists()).toBe(false)
			expect(w.find(".pb-subtitle").exists()).toBe(true)
		}
		// outside the builder (no context) nothing is dimmed
		expect(d12({}, { zoom: 0.7 }, COMMENT).find(".pb-node").classes()).not.toContain("st-idle")
	})

	it("at 90% zoom and above (Detail) shows what the block does, its input rows and no lower-level line", () => {
		const w = d12({ hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, { zoom: 1 })
		expect(w.find(".pb-node").classes()).not.toContain("overview")
		expect(w.find(".pb-node").classes()).not.toContain("compact")
		expect(w.find(".pb-node").classes()).toContain("lod-detail")
		expect(w.find(".pb-ov-inputs").exists()).toBe(false)
		expect(w.find(".pb-in").exists()).toBe(true)
		expect(w.find("[data-test=pb-desc]").text()).toBe(ACTION.description)
		expect(d12({ hostname: { entity: "host" }, action_name: BLOCK }, { zoom: 0.9 }).find(".pb-in").exists()).toBe(true)
	})

	it("the Detail result row carries the status in words, the result and the action", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "copilot_action", status: "ok", summary: "Blocked 1 address" }
		const w = mount(PlaybookNode, { props: { id: "n1", data: { def: ACTION, bindings: {}, result }, zoom: 1 } })
		const row = w.find(".pb-res")
		expect(row.classes()).toContain("ink-success")
		expect(row.find(".pb-res-text").text().replace(/\s+/g, " ")).toBe("OK · Blocked 1 address")
		expect(row.find("[data-test=pb-act-results]").text()).toBe("View results")
	})

	it("still warns about hidden characters in overview, where input values are hidden", () => {
		const w = d12(
			{ hostname: { entity: "host" }, shell: "Windows.System.PowerShell", command: "whoami‮txt.exe" },
			{ zoom: 0.3 },
			COMMAND
		)
		expect(w.find(".pb-node").classes()).toContain("overview")
		expect(w.find(".pb-in").exists()).toBe(false)
		expect(w.find(".pb-hidden-warn").exists()).toBe(true)
	})

	it("faces the handles down/up for top-to-bottom", () => {
		const w = d12({ hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, { direction: "TB" })
		expect(w.find('.handle-stub[data-type="target"]').attributes("data-position")).toBe("top")
		expect(w.find('.handle-stub[data-type="source"]').attributes("data-position")).toBe("bottom")
	})

	it("faces the handles right/left for left-to-right, and moves the '+' to the right edge", () => {
		const w = d12({ hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, { direction: "LR" })
		expect(w.find('.handle-stub[data-type="target"]').attributes("data-position")).toBe("left")
		expect(w.find('.handle-stub[data-type="source"]').attributes("data-position")).toBe("right")
		expect(w.find(".pb-node").classes()).toContain("dir-lr")
	})

	it("adds the pulsing class when 'Go to block' centres it", () => {
		const off = d12({ hostname: { entity: "host" }, action_name: BLOCK }, { pulse: false })
		expect(off.find(".pb-node").classes()).not.toContain("pulsing")
		const on = d12({ hostname: { entity: "host" }, action_name: BLOCK }, { pulse: true })
		expect(on.find(".pb-node").classes()).toContain("pulsing")
	})
})

describe("playbookNode: issue ring (D22)", () => {
	const ERROR_MARK = {
		severity: "error" as const,
		items: [
			{
				code: "select_must_be_literal",
				message: "This choice input must be a fixed value, not another block's output.",
				input: "action_name",
				inputLabel: "CoPilot Action",
				inner: null
			}
		]
	}
	const bindings = { hostname: { entity: "host" }, action_name: { node: "vt", path: "ioc" } }

	it("has no ring and no badge without an issue", () => {
		const w = d12(bindings, {})
		expect(w.find(".pb-node").classes().some(c => c.startsWith("iss-"))).toBe(false)
		expect(w.find(".pb-issue").exists()).toBe(false)
	})

	it("an error mark rings the card red and names the code and message in the badge's tooltip", () => {
		const w = d12(bindings, { issue: ERROR_MARK })
		expect(w.find(".pb-node").classes()).toContain("iss-error")
		const badge = w.find(".pb-issue")
		expect(badge.text()).toBe("1 issue")
		expect(badge.attributes("title")).toContain("select_must_be_literal")
		expect(badge.attributes("title")).toContain(ERROR_MARK.items[0].message)
		expect(badge.attributes("title")).toContain("input CoPilot Action")
		expect(badge.attributes("aria-label")).toBe(badge.attributes("title"))
		// the input rows are unchanged
		expect(w.findAll(".pb-in").length).toBeGreaterThan(0)
	})

	it("a warning mark rings it amber", () => {
		const w = d12(bindings, { issue: { severity: "warning", items: [{ ...ERROR_MARK.items[0], code: "write_in_foreach" }] } })
		expect(w.find(".pb-node").classes()).toContain("iss-warning")
		expect(w.find(".pb-node").classes()).not.toContain("iss-error")
	})

	it("shows a hidden character in a code as a marker and raises the hidden-characters warning", () => {
		const w = d12(bindings, { issue: { severity: "error", items: [{ ...ERROR_MARK.items[0], code: "x\u202Ey" }] } })
		expect(w.find(".pb-issue").attributes("title")).toContain("⟨U+202E⟩")
		expect(w.find(".pb-hidden-warn").exists()).toBe(true)
	})

	it("keeps the badge in the Compact row and the Overview, and alongside the pulse", () => {
		for (const zoom of [0.5, 0.3]) {
			const low = d12(bindings, { issue: ERROR_MARK, zoom })
			expect(low.find(".pb-issue").exists()).toBe(true)
			// below the Detail level the badge is its icon and count; the tooltip still names every issue
			expect(low.find(".pb-issue").text()).toBe("1")
			expect(low.find(".pb-issue").attributes("title")).toContain("select_must_be_literal")
		}
		const pulsing = d12(bindings, { issue: ERROR_MARK, pulse: true })
		expect(pulsing.find(".pb-node").classes()).toEqual(expect.arrayContaining(["pulsing", "iss-error"]))
	})
})

// --- CF-7: the "Run on failure" handle ------------------------------------------------------------------
describe("playbookNode: the failure handle (CF-7)", () => {
	const DECISION: PlaybookNodeType = {
		type: "decision",
		label: "Decision",
		category: "logic",
		description: "Branch",
		inputs: [],
		required_scopes: [],
		output_kind: "result",
		can_fail: true
	}
	function mountDef(def: PlaybookNodeType, direction: "TB" | "LR" = "TB") {
		return mount(PlaybookNode, { props: { id: "n1", data: { def, bindings: {}, result: null }, direction } })
	}
	const sources = (w: ReturnType<typeof mountDef>) => w.findAll('.handle-stub[data-type="source"]')

	it("a block that can fail has a failure handle, AFTER the default one, on its side", () => {
		const w = mountDef({ ...COMMENT, can_fail: true })
		const handles = sources(w)
		expect(handles).toHaveLength(2)
		expect(handles[0].attributes("data-id")).toBeUndefined()
		expect(handles[1].attributes("data-id")).toBe("failure")
		expect(handles[1].classes()).toContain("pb-handle-failure")
		expect(handles[1].attributes("data-position")).toBe("right")
		expect(handles[1].attributes("aria-label")).toBe("Run on failure")
		expect(handles[1].attributes("title")).toContain("Run on failure")
		expect(sources(mountDef({ ...COMMENT, can_fail: true }, "LR"))[1].attributes("data-position")).toBe("bottom")
	})

	it("a block that can't fail, or whose can_fail is unknown, has none", () => {
		expect(sources(mountDef({ ...COMMENT, can_fail: false }))).toHaveLength(1)
		expect(sources(mountDef(COMMENT))).toHaveLength(1)
		expect(mountDef(COMMENT).find(".pb-handle-failure").exists()).toBe(false)
	})

	it("a Decision that can fail has four source handles: default, true, false, then failure", () => {
		expect(sources(mountDef(DECISION)).map(h => h.attributes("data-id") ?? "default")).toEqual(["default", "true", "false", "failure"])
	})
})

// DE-3: a dry run's executed block reads "Would run" (info), its stripe is the info hue, and nothing on it is green.
describe("playbookNode: a dry run never reads as a green, finished block (DE-3)", () => {
	it("a dry-run ok block shows 'Would run' in the info tone, with the dry stripe class and no success tone", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "alert_comment", status: "ok", summary: "Dry run — would execute", data: { dry_run: true, resolved_inputs: {} } }
		const w = card(COMMENT, { body: "hello" }, result)
		const chip = w.find(".pb-status")
		expect(chip.text()).toBe("Would run")
		expect(chip.classes()).toContain("tone-info")
		expect(chip.find(".icon-stub").attributes("data-icon")).toBe("carbon:play-outline")
		expect(w.classes()).toContain("st-dry")
		expect(w.find(".tone-success").exists()).toBe(false)
		expect(w.text()).not.toMatch(/\bOK\b/)
	})

	it("a dry-run change block that would be refused reads 'Would be refused' with the warning stripe", () => {
		const result: PlaybookNodeRun = {
			node_id: "n1",
			node_type: "copilot_action",
			status: "ok",
			summary: "Dry run — would be refused: untrusted command input",
			data: { dry_run: true, would_refuse: "untrusted command input" }
		}
		const w = card(ACTION, { hostname: { entity: "host" }, action_name: BLOCK, parameters: "" }, result)
		expect(w.find(".pb-status").text()).toBe("Would be refused")
		expect(w.find(".pb-status").classes()).toContain("tone-warning")
		expect(w.classes()).toContain("st-dry-refused")
		expect(w.classes()).not.toContain("st-dry")
	})

	it("a live ok block is unchanged: 'OK', success, no dry class", () => {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: "alert_comment", status: "ok", summary: "commented", data: {} }
		const w = card(COMMENT, { body: "hello" }, result)
		expect(w.find(".pb-status").text()).toBe("OK")
		expect(w.find(".pb-status").classes()).toContain("tone-success")
		expect(w.classes()).toContain("st-ok")
		expect(w.classes()).not.toContain("st-dry")
	})
})

// DE-3 review: a sub-playbook block's result is the client's rollup of its inner rows, with no data of its own. In a
// dry run it is marked so (dry_run_rollup), and the card reads "Would run" with the info stripe like its inner rows.
describe("playbookNode: a dry run's sub-playbook block (DE-3)", () => {
	function rollup(dry: boolean, refused = 0): PlaybookNodeRun {
		const r: PlaybookNodeRun = { node_id: "n1", node_type: "subplaybook", status: "ok", summary: "2/2 inner", data: null, inner_rollup: { settled: 2, total: 2 } }
		if (dry) r.dry_run_rollup = { refused }
		return r
	}

	it("a dry-run rollup reads 'Would run', gets the dry stripe and nothing on it is green", () => {
		const w = card(COMMENT, { body: "hello" }, rollup(true))
		expect(w.find(".pb-status").text()).toBe("Would run")
		expect(w.find(".pb-status").classes()).toContain("tone-info")
		expect(w.classes()).toContain("st-dry")
		expect(w.find(".tone-success").exists()).toBe(false)
		expect(w.text()).not.toMatch(/\bOK\b/)
	})

	it("a dry-run rollup with an inner block that would be refused reads 'Would be refused'", () => {
		const w = card(COMMENT, { body: "hello" }, rollup(true, 1))
		expect(w.find(".pb-status").text()).toBe("Would be refused")
		expect(w.classes()).toContain("st-dry-refused")
	})

	it("a live rollup is unchanged: 'OK', success, no dry class", () => {
		const w = card(COMMENT, { body: "hello" }, rollup(false))
		expect(w.find(".pb-status").text()).toBe("OK")
		expect(w.classes()).not.toContain("st-dry")
	})
})
