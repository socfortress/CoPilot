/**
 * blockView (D01): what a block card shows, as pure functions. Every text is full: identifiers are never
 * cut, bindings never read "[object Object]", and nothing ends in an ellipsis.
 */
import type { NodeDefLike } from "../blockView"
import { describe, expect, it } from "vitest"
import {
	actionIdentifier,
	anyOverlap,
	bindingText,
	blockBadges,
	breakable,
	CARD_BOX,
	cardAction,
	cardIdentifier,
	categoryOf,
	clockText,
	collapseLabel,
	compactValue,
	durationText,
	egressOf,
	egressText,
	freeSpot,
	inputRows,
	isoMs,
	launchedInputs,
	needsCollapse,
	NOT_SET,
	NOT_STORED,
	own,
	paramEntries,
	sameRecord,
	spreadIfOverlapping,
	spreadToFit,
	STATUS_VIEW,
	statusView,
	timelineLabel,
	UNTRUSTED_TYPES
} from "../blockView"
import { RB_FALLBACK_ICON, RB_ICON_RENAMES, rbIcon } from "../icons"

const ELLIPSIS = "\u2026"

type In = [name: string, required: boolean, kind?: "entity" | "literal" | "select"]
function def(type: string, category: string, risk: string, inputs: In[] = []): NodeDefLike {
	return {
		type,
		category: category as NodeDefLike["category"],
		risk,
		inputs: inputs.map(([name, required, kind]) => ({ name, label: name, required, kind: kind ?? "literal" }))
	}
}

// Copied from the node registry (backend nodes.py): inputs, required flags, categories and risks.
const T = {
	virustotal_ioc: def("virustotal_ioc", "enrichment", "read", [["ioc", true, "entity"]]),
	event_search: def("event_search", "enrichment", "read", [
		["source_name", true],
		["query", true],
		["timerange", false, "select"]
	]),
	velociraptor_collect: def("velociraptor_collect", "endpoint", "read", [
		["hostname", true, "entity"],
		["artifact_name", true, "select"],
		["parameters", false]
	]),
	alert_comment: def("alert_comment", "action", "write", [["body", true, "entity"]]),
	alert_status: def("alert_status", "action", "write", [["status", true, "select"]]),
	case_from_alert: def("case_from_alert", "action", "write"),
	copilot_action: def("copilot_action", "response", "change", [
		["hostname", true, "entity"],
		["action_name", true, "select"],
		["parameters", false]
	]),
	velociraptor_command: def("velociraptor_command", "response", "change", [
		["hostname", true, "entity"],
		["shell", true, "select"],
		["command", true]
	]),
	velociraptor_quarantine: def("velociraptor_quarantine", "response", "change", [
		["hostname", true, "entity"],
		["action", true, "select"]
	]),
	decision: def("decision", "logic", "read", [
		["value", true, "entity"],
		["operator", true, "select"],
		["compare", false]
	]),
	join: def("join", "logic", "read"),
	merge: def("merge", "logic", "read", [
		["source1", true, "entity"],
		["source2", false, "entity"],
		["source3", false, "entity"],
		["source4", false, "entity"],
		["dedup", false, "select"]
	]),
	format: def("format", "logic", "read", [
		["template", true],
		["value1", false, "entity"],
		["value2", false, "entity"],
		["value3", false, "entity"],
		["value4", false, "entity"],
		["value5", false, "entity"],
		["value6", false, "entity"]
	]),
	filter: def("filter", "logic", "read", [
		["source", true, "entity"],
		["field", false],
		["operator", true, "select"],
		["compare", false]
	]),
	prompt: def("prompt", "prompt", "prompt", [
		["question", true],
		["options", false]
	]),
	subplaybook: def("subplaybook", "logic", "read", [["playbook", true]])
}

const LABELS = { vt: "VirusTotal reputation", es: "Event search", sub: "Run sub-playbook" }
const BLOCK = "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"
const UNBLOCK = "WINDOWS-FIREWALL-IP-UNBLOCK-COPILOT-ACTION"

describe("categoryOf", () => {
	it("sorts blocks into the six card families", () => {
		for (const t of ["virustotal_ioc", "event_search", "velociraptor_collect"] as const) expect(categoryOf(T[t])).toBe("investigate")
		for (const t of ["alert_comment", "case_from_alert"] as const) expect(categoryOf(T[t])).toBe("write")
		for (const t of ["copilot_action", "velociraptor_command", "velociraptor_quarantine"] as const) expect(categoryOf(T[t])).toBe("change")
		for (const t of ["decision", "join", "merge", "format"] as const) expect(categoryOf(T[t])).toBe("logic")
		expect(categoryOf(T.prompt)).toBe("prompt")
		expect(categoryOf(T.subplaybook)).toBe("playbook")
	})
})

describe("bindingText", () => {
	it("reads a run input, with its value once set", () => {
		expect(bindingText({ entity: "ip" }, LABELS, {})).toEqual({ kind: "entity", text: "input:ip" })
		expect(bindingText({ entity: "ip" }, LABELS, { ip: "185.220.101.4" })).toEqual({ kind: "entity", text: "input:ip", value: "185.220.101.4" })
	})

	it("reads another block's output by its label and datapath", () => {
		expect(bindingText({ node: "vt", path: "last_analysis_stats.malicious" }, LABELS, {}).text).toBe(
			"← VirusTotal reputation:last_analysis_stats.malicious"
		)
		for (const path of ["", null, undefined]) {
			expect(bindingText({ node: "vt", path }, LABELS, {}).text).toBe("← VirusTotal reputation:")
		}
	})

	it("names a missing block instead of hiding it", () => {
		expect(bindingText({ node: "zz", path: "x" }, LABELS, {})).toEqual({ kind: "node-missing", text: "← missing block zz:x" })
		expect(bindingText({ node: "" }, LABELS, {}).kind).toBe("node-missing")
	})

	it("warns on a '*' datapath the engine can't resolve", () => {
		expect(bindingText({ node: "es", path: "events.*.ip" }, LABELS, {}).warning).toMatch(/For each/)
		expect(bindingText({ node: "es", path: "events.0.ip" }, LABELS, {}).warning).toBeUndefined()
	})

	it("reads the current loop item", () => {
		expect(bindingText({ item: "ip" }, LABELS, {}).text).toBe("← item:ip")
		expect(bindingText({ item: "" }, LABELS, {}).text).toBe("← item:")
	})

	it("returns literals in full and stringifies scalars", () => {
		const long = `${"x".repeat(50)}\n`.repeat(6)
		expect(bindingText(long, LABELS, {})).toEqual({ kind: "literal", text: long })
		expect(bindingText(42, LABELS, {}).text).toBe("42")
		expect(bindingText(true, LABELS, {}).text).toBe("true")
	})

	it("says when a required input is not set, and nothing for an optional one", () => {
		for (const b of ["", "   ", null, undefined]) {
			expect(bindingText(b, LABELS, {})).toEqual({ kind: "empty", text: NOT_SET })
			expect(bindingText(b, LABELS, {}, { required: false })).toEqual({ kind: "empty", text: "" })
		}
	})

	it("shows any other object as compact JSON", () => {
		expect(bindingText({ foo: { bar: 1 } }, LABELS, {}).text).toBe("{\"foo\":{\"bar\":1}}")
	})

	it("never produces '[object Object]' or an ellipsis", () => {
		const odd: unknown[] = [[1, 2], { a: { b: { c: [1] } } }, { node: "" }, { node: "vt", path: { x: 1 } }, 7, [{ x: 1 }], { entity: { x: 1 } }]
		for (const b of odd) {
			const v = bindingText(b, LABELS, {})
			expect(v.text).not.toContain("[object Object]")
			expect(v.text).not.toContain(ELLIPSIS)
		}
	})
})

describe("actionIdentifier", () => {
	it("returns the full CoPilot Action name, so block and unblock never look alike", () => {
		const a = actionIdentifier({ def: T.copilot_action, bindings: { action_name: BLOCK } })
		const b = actionIdentifier({ def: T.copilot_action, bindings: { action_name: UNBLOCK } })
		expect(a?.text).toBe(BLOCK)
		expect(b?.text).toBe(UNBLOCK)
		expect(a?.text).not.toBe(b?.text)
	})

	it("returns the artifact, shell, quarantine action and playbook", () => {
		expect(actionIdentifier({ def: T.velociraptor_collect, bindings: { artifact_name: "Windows.System.Pslist" } })?.text).toBe("Windows.System.Pslist")
		expect(actionIdentifier({ def: T.velociraptor_command, bindings: { shell: "Windows.System.PowerShell" } })?.text).toBe(
			"Windows.System.PowerShell"
		)
		expect(actionIdentifier({ def: T.velociraptor_quarantine, bindings: { action: "remove_quarantine" } })?.text).toBe("remove_quarantine")
		expect(actionIdentifier({ def: T.subplaybook, bindings: { playbook: "template:host-triage" } })?.text).toBe("template:host-triage")
	})

	it("prompts while unset, and is null for a block with no identifier", () => {
		expect(actionIdentifier({ def: T.velociraptor_collect, bindings: { artifact_name: "" } })).toMatchObject({
			text: "",
			prompt: "Choose an artifact"
		})
		expect(actionIdentifier({ def: T.virustotal_ioc, bindings: {} })).toBeNull()
	})
})

describe("breakable", () => {
	it("splits after . _ - / : and backslash", () => {
		expect(breakable("a.b_c-d/e:f\\g")).toEqual(["a.", "b_", "c-", "d/", "e:", "f\\", "g"])
		expect(breakable("plain")).toEqual(["plain"])
		expect(breakable("")).toEqual([])
		expect(breakable(null)).toEqual([])
	})

	it("rejoins to the input", () => {
		const samples = [
			BLOCK,
			UNBLOCK,
			"C:\\Users\\x",
			"https://example.test/a/b?c=d&e=f",
			"Windows.System.Pslist",
			"last_analysis_stats.malicious",
			"a",
			"..",
			"--",
			"//",
			"::",
			"\\\\",
			"x.y.z.",
			"_leading",
			"trailing_",
			"emoji 🛡️ .shield",
			"mixed-case_Path/To:Thing",
			"185.220.101.4",
			"upn:jane@contoso.test",
			"spaces stay  as  they are"
		]
		for (const s of samples) expect(breakable(s).join("")).toBe(s)
	})
})

describe("paramEntries and inputRows", () => {
	it("reads a CoPilot Action's flat parameters and a collection's env list", () => {
		expect(paramEntries("copilot_action", "{\"LOOKBACK_HOURS\":\"24\",\"N\":5}")).toEqual([
			{ name: "LOOKBACK_HOURS", value: "24", kind: "literal" },
			{ name: "N", value: "5", kind: "literal" }
		])
		expect(paramEntries("velociraptor_collect", "{\"env\":[{\"key\":\"A\",\"value\":\"1\"}]}")).toEqual([{ name: "A", value: "1", kind: "literal" }])
		expect(paramEntries("copilot_action", "{not json")).toEqual([{ name: "parameters", value: "{not json", kind: "literal" }])
		expect(paramEntries("copilot_action", "")).toEqual([])
		expect(paramEntries("copilot_action", { node: "vt", path: "x" }, LABELS)).toEqual([
			{ name: "parameters", value: "← VirusTotal reputation:x", kind: "node" }
		])
	})

	it("leaves the identifier out and expands parameters into rows", () => {
		const collect = inputRows(
			T.velociraptor_collect,
			{ hostname: { entity: "host" }, artifact_name: "Windows.System.Pslist", parameters: "{\"env\":[{\"key\":\"A\",\"value\":\"1\"}]}" },
			LABELS,
			{}
		)
		expect(collect.rows.map(r => r.name)).toEqual(["hostname", "parameters.A"])
		expect(collect.rows[1]).toMatchObject({ label: "A", text: "1", param: true })
		const action = inputRows(T.copilot_action, { hostname: { entity: "host" }, action_name: BLOCK, parameters: "{\"N\":\"5\"}" }, LABELS, {})
		expect(action.rows.map(r => r.name)).toEqual(["hostname", "parameters.N"])
	})

	it("folds empty optional inputs, and hides Format slots and Merge sources", () => {
		expect(inputRows(T.decision, { value: { node: "vt" }, operator: "gt", compare: "" }, LABELS, {}).optionalUnset).toBe(1)
		const fmt = inputRows(T.format, { template: "x", value1: { node: "vt" }, value2: "", value3: "", value4: "", value5: "", value6: "" }, LABELS, {})
		expect(fmt.optionalUnset).toBe(0)
		expect(fmt.rows.map(r => r.name)).toEqual(["template", "value1"])
		const merge = inputRows(T.merge, { source1: { node: "vt" }, source2: "", source3: "", source4: "", dedup: "" }, LABELS, {})
		expect(merge.optionalUnset).toBe(0)
		expect(merge.rows.map(r => r.name)).toEqual(["source1"])
	})

	it("shows each required empty input as not set", () => {
		const es = inputRows(T.event_search, { source_name: "", query: "", timerange: "24h" }, LABELS, {})
		expect(es.rows.filter(r => r.kind === "empty").map(r => [r.name, r.text])).toEqual([
			["source_name", NOT_SET],
			["query", NOT_SET]
		])
	})
})

describe("blockBadges", () => {
	const words = (d: NodeDefLike, foreach?: { node: string; path?: string }) => blockBadges(d, foreach, LABELS).map(b => b.word)

	it("names what the block does, in words", () => {
		// D13: a change action's output is the endpoint's own answer, so it is untrusted as well
		expect(words(T.copilot_action)).toEqual(["Needs approval", "Untrusted output"])
		expect(words(T.alert_comment)).toEqual(["Writes to CoPilot", "Visible to customer"])
		expect(words(T.alert_status)).toEqual(["Writes to CoPilot"])
		expect(words(T.prompt)).toEqual(["Asks analyst"])
		expect(words(T.virustotal_ioc)).toEqual(["Untrusted output"])
		expect(words(T.filter, { node: "es", path: "events" })).toContain("For each: Event search:events")
	})

	it("reads taint from the node type once the backend sends it", () => {
		expect(words({ ...T.join, taint: "untrusted" })).toContain("Untrusted output")
		expect(UNTRUSTED_TYPES.has("join")).toBe(false)
	})

	it("gives every badge an icon and a word", () => {
		for (const d of Object.values(T)) {
			for (const b of blockBadges(d, { node: "es", path: "events" }, LABELS)) {
				expect(b.icon.startsWith("carbon:")).toBe(true)
				expect(b.word.length).toBeGreaterThan(0)
			}
		}
	})
})

describe("statuses, collapse, labels, placement and icons", () => {
	it("words every engine status (section 7.4)", () => {
		expect(Object.keys(STATUS_VIEW).sort()).toEqual(
			[
				"awaiting_approval",
				"awaiting_prompt",
				"blocked",
				"cancelled",
				"denied",
				"dismissed",
				"empty",
				"error",
				"expired",
				"interrupted",
				"ok",
				"pending",
				"running",
				"skipped",
				"withdrawn"
			].sort()
		)
		// the statuses the backend sends since R17/R18 have their own words, so none falls through to its raw name
		expect(STATUS_VIEW.cancelled.word).toBe("Cancelled")
		expect(STATUS_VIEW.interrupted).toEqual({ word: "Interrupted", icon: "carbon:warning-alt", tone: "warning" })
		expect(STATUS_VIEW.dismissed.tone).toBe("muted")
		expect(STATUS_VIEW.awaiting_approval.word).toBe("Awaiting approval")
		expect(STATUS_VIEW.blocked.word).toBe("Took False")
		expect(STATUS_VIEW.empty.word).toBe("No data")
		expect(STATUS_VIEW.expired.word).toBe("Approval expired")
		// D28: a withdrawn change is muted, like a denied one
		expect(STATUS_VIEW.withdrawn).toEqual({ word: "Withdrawn", icon: "carbon:close-outline", tone: "muted" })
		expect(statusView("weird")).toEqual({ word: "weird", icon: "carbon:circle-dash", tone: "muted" })
	})

	it("collapses past 4 lines or 240 characters, saying how much is hidden", () => {
		const five = "a\nb\nc\nd\ne"
		expect(needsCollapse(five)).toBe(true)
		expect(collapseLabel(five)).toBe("Show all (5 lines)")
		const long = "x".repeat(300)
		expect(needsCollapse(long)).toBe(true)
		expect(collapseLabel(long)).toBe("Show all (300 characters)")
		expect(needsCollapse("a\nb\nc\nd")).toBe(false)
	})

	it("labels timeline rows, sub-playbook inner blocks included", () => {
		const types = { virustotal_ioc: "VirusTotal reputation" }
		expect(timelineLabel("sub/vt", "virustotal_ioc", LABELS, types)).toBe("Run sub-playbook › VirusTotal reputation")
		expect(timelineLabel("vt", "virustotal_ioc", LABELS, types)).toBe("VirusTotal reputation")
		expect(timelineLabel("nope", "virustotal_ioc", LABELS, types)).toBe("VirusTotal reputation")
		expect(timelineLabel("nope", "unknown_type", LABELS, types)).toBe("unknown_type")
	})

	it("compares records shallowly", () => {
		expect(sameRecord({ a: "1", b: "2" }, { b: "2", a: "1" })).toBe(true)
		expect(sameRecord({ a: "1" }, { a: "2" })).toBe(false)
		expect(sameRecord({ a: "1" }, { a: "1", b: "2" })).toBe(false)
	})

	it("spreads the Enrich & escalate template so no two cards overlap, and only pushes", () => {
		const pts = [
			{ id: "vt", x: 60, y: 60 },
			{ id: "intel", x: 60, y: 210 },
			{ id: "dec", x: 320, y: 135 },
			{ id: "case", x: 580, y: 70 },
			{ id: "cm", x: 580, y: 210 }
		]
		const out = spreadToFit(pts, CARD_BOX)
		const ids = Object.keys(out)
		for (const a of ids) {
			for (const b of ids) {
				if (a === b) continue
				const close = Math.abs(out[a].x - out[b].x) < CARD_BOX.w && Math.abs(out[a].y - out[b].y) < CARD_BOX.h
				expect(close, `${a} overlaps ${b}`).toBe(false)
			}
		}
		for (const p of pts) {
			expect(out[p.id].x).toBeGreaterThanOrEqual(p.x)
			expect(out[p.id].y).toBeGreaterThanOrEqual(p.y)
		}
		expect(out.vt.x).toBeLessThan(out.dec.x)
		expect(out.dec.x).toBeLessThan(out.case.x)
		const again = spreadToFit(
			ids.map(id => ({ id, ...out[id] })),
			CARD_BOX
		)
		expect(again).toEqual(out)
		const spaced = [
			{ id: "a", x: 0, y: 0 },
			{ id: "b", x: 500, y: 0 },
			{ id: "c", x: 500, y: 300 }
		]
		expect(spreadToFit(spaced, CARD_BOX)).toEqual({ a: { x: 0, y: 0 }, b: { x: 500, y: 0 }, c: { x: 500, y: 300 } })
	})

	it("finds the first free spot below the start", () => {
		expect(freeSpot({ x: 0, y: 0 }, [], CARD_BOX)).toEqual({ x: 0, y: 0 })
		expect(freeSpot({ x: 0, y: 0 }, [{ x: 10, y: 0 }], CARD_BOX)).toEqual({ x: 0, y: CARD_BOX.h })
		expect(freeSpot({ x: 0, y: 0 }, [{ x: 10, y: 10 }], CARD_BOX)).toEqual({ x: 0, y: 2 * CARD_BOX.h })
		expect(freeSpot({ x: 0, y: 0 }, [{ x: 0, y: 0 }, { x: 0, y: CARD_BOX.h }], CARD_BOX)).toEqual({ x: 0, y: 2 * CARD_BOX.h })
	})

	it("maps the broken icon names and passes good ones through", () => {
		expect(rbIcon("carbon:virus-scan")).toBe("carbon:scan-alt")
		expect(rbIcon("carbon:bug")).toBe("carbon:debug")
		expect(rbIcon("carbon:compliance")).toBe("carbon:rule")
		expect(rbIcon("carbon:dry-weather")).toBe("carbon:play-outline")
		expect(Object.keys(RB_ICON_RENAMES)).toHaveLength(4)
		expect(rbIcon("carbon:search")).toBe("carbon:search")
		expect(rbIcon("mdi:x")).toBe("mdi:x")
		expect(rbIcon(null)).toBe(RB_FALLBACK_ICON)
		expect(rbIcon("")).toBe("carbon:function")
	})

	it("shows nested values as full JSON", () => {
		const nested = { a: [1, 2, { b: "c" }], d: { e: null } }
		expect(compactValue(nested)).toBe(JSON.stringify(nested))
		expect(compactValue([1, 2, 3])).toBe("[1,2,3]")
		for (const v of [nested, [{ x: 1 }], { items: [] }]) {
			const s = compactValue(v)
			expect(s).not.toContain("[object Object]")
			expect(s).not.toContain(ELLIPSIS)
			expect(s).not.toMatch(/\d+ items/)
		}
		const circular: Record<string, unknown> = {}
		circular.self = circular
		expect(compactValue(circular)).toBe("(unreadable value)")
		expect(compactValue(null)).toBe("")
		expect(compactValue(0)).toBe("0")
	})
})

// --- review fixes ----------------------------------------------------------------------------------

const PROTO_NAMES = ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf"]

describe("prototype-named entities and ids (a shared playbook's free-form graph)", () => {
	it("an entity binding named after an Object key reads as an unknown input, never throws", () => {
		for (const e of PROTO_NAMES) {
			const view = bindingText({ entity: e }, LABELS, { ip: "1.2.3.4" })
			expect(view.kind).toBe("entity-unknown")
			expect(view.text).toBe(`input:${e}`)
			expect(view.warning).toBeTruthy()
			expect(view.text).not.toContain("function")
			expect(() => inputRows(T.copilot_action, { hostname: { entity: e }, action_name: BLOCK }, LABELS, {})).not.toThrow()
			const row = inputRows(T.copilot_action, { hostname: { entity: e }, action_name: BLOCK }, LABELS, {}).rows[0]
			expect(row.kind).toBe("entity-unknown")
		}
	})

	it("an entity outside the run inputs is unknown even when the map carries it", () => {
		expect(bindingText({ entity: "hostname" }, LABELS, { hostname: "x" }).kind).toBe("entity-unknown")
	})

	it("node ids named after Object keys print the id, not a function", () => {
		for (const id of PROTO_NAMES) {
			expect(bindingText({ node: id, path: "x" }, {}, {})).toEqual({ kind: "node-missing", text: `← missing block ${id}:x` })
			const badge = blockBadges(T.decision, { node: id, path: "items" }, {}).find(b => b.key === "foreach")
			expect(badge?.word).toBe(`For each: ${id}:items`)
			expect(timelineLabel(id, id, {}, {})).toBe(id)
			expect(timelineLabel(`${id}/x`, "format", {}, { format: "Format" })).toBe(`${id} › Format`)
		}
	})

	it("own() reads only own properties", () => {
		expect(own({ a: 1 }, "a")).toBe(1)
		expect(own({ a: 1 }, "constructor")).toBeUndefined()
		expect(own(null, "a")).toBeUndefined()
		expect(statusView("constructor").word).toBe("constructor")
		expect(rbIcon("constructor")).toBe("constructor")
	})
})

describe("launchedInputs", () => {
	it("reads the run's pending inputs as text", () => {
		const result = { data: { pending_inputs: { hostname: "ws-01", action_name: BLOCK, parameters: { a: 1 } } } }
		expect(launchedInputs(result)).toEqual({ hostname: "ws-01", action_name: BLOCK, parameters: '{"a":1}' })
	})

	it("is null without pending inputs", () => {
		expect(launchedInputs(null)).toBeNull()
		expect(launchedInputs({ data: { action: BLOCK } })).toBeNull()
		expect(launchedInputs({ data: "x" })).toBeNull()
		expect(launchedInputs({ data: Object.create({ pending_inputs: { a: "b" } }) })).toBeNull()
	})
})

describe("cardIdentifier", () => {
	it("prefers the bindings", () => {
		const id = cardIdentifier(T.copilot_action, { action_name: BLOCK }, null, LABELS, {}, { stored: true })
		expect(id).toMatchObject({ kind: "literal", text: BLOCK })
	})

	it("falls back to what the executed block reports it ran", () => {
		const cases: [keyof typeof T, Record<string, unknown>, string][] = [
			["copilot_action", { action: UNBLOCK }, UNBLOCK],
			["velociraptor_collect", { artifact: "Windows.System.Pslist" }, "Windows.System.Pslist"],
			["velociraptor_command", { shell: "Windows.System.PowerShell" }, "Windows.System.PowerShell"],
			["velociraptor_quarantine", { action: "quarantine" }, "quarantine"]
		]
		for (const [type, data, text] of cases) {
			expect(cardIdentifier(T[type], {}, { data }, LABELS, {}, { stored: false })).toMatchObject({ kind: "literal", text })
		}
	})

	it("says the identifier was not stored instead of asking to choose one", () => {
		const id = cardIdentifier(T.copilot_action, {}, { data: {} }, LABELS, {}, { stored: false })
		expect(id?.kind).toBe("unstored")
		expect(id?.text).toBe(NOT_STORED)
		expect(id?.text).not.toMatch(/Choose/)
	})

	it("still prompts on a block being built", () => {
		expect(cardIdentifier(T.copilot_action, {}, null, LABELS, {}, { stored: true })).toMatchObject({ kind: "empty", prompt: "Choose an action" })
		expect(cardIdentifier(T.alert_comment, {}, null, LABELS, {}, { stored: true })).toBeNull()
	})
})

describe("spreadIfOverlapping (saved playbooks laid out for 210px cards)", () => {
	// The starter templates' old columns: x 60 / 320 / 580, rows 150 apart.
	const old = [
		{ id: "a", x: 60, y: 40 },
		{ id: "b", x: 320, y: 40 },
		{ id: "c", x: 580, y: 40 },
		{ id: "d", x: 320, y: 190 }
	]

	it("spreads a graph at 260px spacing so no two cards overlap, and counts the moves", () => {
		const { positions, moved } = spreadIfOverlapping(old)
		const pts = Object.values(positions)
		expect(anyOverlap(pts)).toBe(false)
		expect(moved).toBeGreaterThan(0)
		for (const p of old) {
			expect(positions[p.id].x).toBeGreaterThanOrEqual(p.x)
			expect(positions[p.id].y).toBeGreaterThanOrEqual(p.y)
		}
	})

	it("leaves a well-spaced saved graph exactly where its author put it", () => {
		const spaced = [
			{ id: "a", x: 0, y: 0 },
			{ id: "b", x: 500, y: 0 },
			{ id: "c", x: 120, y: 700 }
		]
		const { positions, moved } = spreadIfOverlapping(spaced)
		expect(moved).toBe(0)
		expect(positions).toEqual({ a: { x: 0, y: 0 }, b: { x: 500, y: 0 }, c: { x: 120, y: 700 } })
	})

	it("is stable: a spread graph needs no second spread", () => {
		const once = spreadIfOverlapping(old).positions
		const again = spreadIfOverlapping(Object.entries(once).map(([id, p]) => ({ id, ...p })))
		expect(again.moved).toBe(0)
	})
})

describe("times (D06)", () => {
	it("formats durations with the builder's one formatter (RB-19), at millisecond precision by default", () => {
		expect(durationText(850)).toBe("850 ms")
		expect(durationText(1200)).toBe("1.2 s")
		expect(durationText(90000)).toBe("1.5 min")
		expect(durationText(Number.NaN)).toBe("")
		expect(durationText(-1)).toBe("")
		expect(durationText(null)).toBe("")
	})

	it("never claims sub-second precision a whole-second duration doesn't have (RB-19)", () => {
		expect(durationText(0, "s")).toBe("under 1 s")
		expect(durationText(3000, "s")).toBe("3 s")
		expect(durationText(90000, "s")).toBe("1.5 min")
		expect(durationText(-1, "s")).toBe("")
	})

	it("reads a naive engine time as UTC", () => {
		expect(isoMs("2026-11-13T14:02:11")).toBe(isoMs("2026-11-13T14:02:11Z"))
		expect(isoMs("2026-11-13T14:02:11+02:00")).toBe(Date.parse("2026-11-13T12:02:11Z"))
		expect(Number.isNaN(isoMs(""))).toBe(true)
		expect(Number.isNaN(isoMs(null))).toBe(true)
		expect(Number.isNaN(isoMs("not a time"))).toBe(true)
	})

	it("shows a time in full, local and UTC", () => {
		const t = clockText("2026-11-13T14:02:11")
		expect(t?.utc).toBe("2026-11-13T14:02:11.000Z")
		expect(t?.utc.endsWith("Z")).toBe(true)
		expect(t?.local).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/) // DE-9: no milliseconds by default
		expect(clockText("garbage")).toBeNull()
		expect(clockText(undefined)).toBeNull()
	})
})

// D23: what leaves CoPilot when a block runs, from the node type's egress fields (R08).
describe("egressOf / egressText (D23)", () => {
	it("reads the egress, each destination once, as sent", () => {
		expect(egressOf({})).toBeNull()
		expect(egressOf({ egress: null, egress_to: [] })).toBeNull()
		expect(egressOf({ egress: "indicator", egress_to: ["VirusTotal", "VirusTotal", "  "] })).toEqual({ what: "indicators", to: ["VirusTotal"] })
		// a non-array egress_to is ignored: the block still sends indicators somewhere (fail closed)
		const odd: { egress: string; egress_to: unknown[] | null } = { egress: "indicator", egress_to: null }
		expect(egressOf(odd)).toEqual({ what: "indicators", to: ["an unnamed service"] })
		expect(egressText({ what: "indicators", to: ["VirusTotal"] })).toBe("Sends indicators to: VirusTotal")
	})

	it("adds an egress badge to a block that sends data out, and nothing to one that keeps it", () => {
		const vt: NodeDefLike = { ...T.virustotal_ioc, egress: "indicator", egress_to: ["VirusTotal"] }
		const words = (d: NodeDefLike) => blockBadges(d, undefined, LABELS).map(b => b.word)
		expect(words(vt)).toEqual(["Untrusted output", "Sends indicators to: VirusTotal"])
		expect(words(T.virustotal_ioc)).toEqual(["Untrusted output"])
		const badge = blockBadges(vt, undefined, LABELS).find(b => b.key === "egress")
		expect(badge).toEqual({ key: "egress", icon: "carbon:data-share", word: "Sends indicators to: VirusTotal", tone: "warning" })
	})
})

describe("shuffle write wording", () => {
	it("a Shuffle write block's badge says it writes via Shuffle, not to CoPilot", async () => {
		const { blockBadges } = await import("../blockView")
		const words = blockBadges({ type: "shuffle_action_write", risk: "write", category: "action", inputs: [] } as never, null as never, {}).map(b => b.word)
		expect(words).toContain("Writes via Shuffle")
		expect(words).not.toContain("Writes to CoPilot")
	})
	it("the catalogue words a write by its app", async () => {
		const { riskWordFor } = await import("../catalog")
		expect(riskWordFor("write", "shuffle")).toBe("Writes via Shuffle")
		expect(riskWordFor("write", "copilot")).toBe("Writes to CoPilot")
		expect(riskWordFor("change", "shuffle")).toBe("Needs approval")
	})
})

describe("shuffle block card names", () => {
	it("shows the app's name and the credential's label once the catalogue named them", async () => {
		const { inputRows } = await import("../blockView")
		const { rememberShuffleLabels, clearShuffleLabels } = await import("../shuffleLabels")
		clearShuffleLabels()
		const def = { type: "shuffle_action_write", risk: "write", category: "action", inputs: [
			{ name: "app_id", label: "Shuffle app", required: true },
			{ name: "credential_id", label: "Credential", required: false }
		] } as never
		const bindings = { app_id: "a1", credential_id: "c1" }
		expect(inputRows(def, bindings, {}, {}).rows.map(r => r.text)).toEqual(["a1", "c1"])
		rememberShuffleLabels("acme", "a1", "OpenCTI", [{ id: "c1", label: "Prod OpenCTI" }])
		expect(inputRows(def, bindings, {}, {}).rows.map(r => r.text)).toEqual(["OpenCTI", "Prod OpenCTI"])
		clearShuffleLabels()
	})
})

describe("shuffle approval inputs", () => {
	it("names the recorded app and credential beside their ids", async () => {
		const { launchedInputs } = await import("../blockView")
		const out = launchedInputs({
			data: { pending_inputs: { app_id: "a1", credential_id: "c1", action: "delete_x" } },
			target_snapshot: { kind: "shuffle_action", app_id: "a1", app_name: "IRIS_v2", credential_id: "c1", credential: "IRIS" }
		})
		expect(out).toEqual({ app_id: "IRIS_v2 · a1", credential_id: "IRIS · c1", action: "delete_x" })
	})
	it("leaves a host action's inputs alone", async () => {
		const { launchedInputs } = await import("../blockView")
		expect(launchedInputs({ data: { pending_inputs: { hostname: "h1" } }, target_snapshot: { hostname: "h1" } })).toEqual({ hostname: "h1" })
	})
})

// --- CF-7: an error after which the block may have run ------------------------------------------------------
describe("statusView: an error that may have run (CF-7)", () => {
	it("reads 'Error — may have run' only when its data says so", () => {
		expect(statusView("error", { may_have_run: true }).word).toBe("Error — may have run")
		expect(statusView("error", { may_have_run: false }).word).toBe(statusView("error").word)
		expect(statusView("error", { may_have_run: "yes" }).word).toBe(statusView("error").word)
		expect(statusView("error", null).word).toBe(statusView("error").word)
		expect(statusView("error", { may_have_run: true }).tone).toBe(statusView("error").tone)
		// an interrupted block keeps its own wording
		expect(statusView("interrupted", { may_have_run: true }).word).toBe("Interrupted — may have run")
	})
})

// --- DE-5: the card's action button -----------------------------------------------------------------------
describe("cardAction (DE-5)", () => {
	it("is null before the run reaches the block", () => {
		expect(cardAction(null)).toBeNull()
		expect(cardAction(undefined)).toBeNull()
	})
	it("is null while the block has no outcome yet: pending (as every block is at launch) or running", () => {
		expect(cardAction({ status: "pending" })).toBeNull()
		expect(cardAction({ status: "running" })).toBeNull()
	})
	it("awaiting approval: Review approval, in the Build pane", () => {
		expect(cardAction({ status: "awaiting_approval" })).toEqual({
			kind: "review",
			label: "Review approval",
			icon: "carbon:locked",
			tone: "warning",
			pane: "left"
		})
	})
	it("awaiting an answer: Answer, in the Build pane", () => {
		expect(cardAction({ status: "awaiting_prompt" })).toEqual({ kind: "answer", label: "Answer", icon: "carbon:help", tone: "primary", pane: "left" })
	})
	it("anything else, a dry run's preview included: View results, in the Data pane", () => {
		const results = [
			{ status: "ok" },
			{ status: "error" },
			{ status: "interrupted" },
			{ status: "skipped" },
			{ status: "denied" },
			{ status: "ok", data: { dry_run: true } },
			{ status: "ok", data: { dry_run: true, would_refuse: "refused" } }
		]
		for (const r of results) {
			expect(cardAction(r)).toEqual({ kind: "results", label: "View results", icon: "carbon:arrow-right", tone: "primary", pane: "right" })
		}
	})
	it("never offers an Approve or Deny", () => {
		const statuses = [
			"pending",
			"running",
			"ok",
			"empty",
			"error",
			"awaiting_approval",
			"awaiting_prompt",
			"denied",
			"blocked",
			"skipped",
			"expired",
			"withdrawn",
			"cancelled",
			"interrupted",
			"dismissed"
		]
		for (const status of statuses) expect(cardAction({ status })?.label ?? "").not.toMatch(/approve|deny/i)
	})
})
