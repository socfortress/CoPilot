/**
 * DE-7: a logic block reads as a sentence (blockSentence.ts). Decision, Filter, Extract, Format, Merge and Join each
 * get theirs; every operand is its binding in words (a run input's name, "block · path", "current item · path", a
 * typed value in quotes, "(not set)"), whole; an operator reads by its label (the backend's option_labels win over the
 * fallback) and an unknown one is its raw key, as code. A Decision's branches are grouped by edge.
 */
import type { SentencePart } from "../blockSentence"
import type { InputRow } from "../blockView"
import { describe, expect, it } from "vitest"
import {
	blockSentence,
	BRANCH_EMPTY,
	decisionBranches,
	dedupOn,
	JOIN_SENTENCE,
	labelSelectRows,
	midSentence,
	operandPart,
	operatorParts,
	PLAIN_BRANCH_WORD,
	runSentences,
	sentenceForNode
} from "../blockSentence"
import { END_ID } from "../graphView"
import { FALLBACK_OPTION_LABELS } from "../labels"
import { COMMENT, DECISION, DECISION_OPS, EXTRACT, EXTRACT_KINDS, FILTER, FORMAT, JOIN, LABELS, MERGE } from "./fixtures/logicBlocks"

const NO_ENTITIES: Record<string, string> = {}
const MALICIOUS = { node: "vt_1", path: "last_analysis_stats.malicious" }

function text(def: Parameters<typeof blockSentence>[0], bindings: Record<string, unknown>, labels = LABELS): string | undefined {
	return blockSentence(def, bindings, labels, NO_ENTITIES)?.text
}
function partsOf(def: Parameters<typeof blockSentence>[0], bindings: Record<string, unknown>): SentencePart[] {
	return blockSentence(def, bindings, LABELS, NO_ENTITIES)?.parts ?? []
}

describe("de-7 Decision: 'If <value> <operator> <compare>'", () => {
	it.each(DECISION_OPS)("operator %s reads by its fallback label", op => {
		const s = text(DECISION, { value: MALICIOUS, operator: op, compare: "0" })
		const label = FALLBACK_OPTION_LABELS[op]
		if (op === "is_present" || op === "is_empty") expect(s).toBe(`If vt_1 · last_analysis_stats.malicious ${label}`)
		else expect(s).toBe(`If vt_1 · last_analysis_stats.malicious ${label} “0”`)
		// the raw key never shows when its label is worded differently (greater_than, is_present, not_equals)
		if (label !== op) expect(s).not.toContain(op)
	})

	it("is_present and is_empty have no compare part, even with one set", () => {
		expect(text(DECISION, { value: { entity: "ip" }, operator: "is_present", compare: "x" })).toBe("If input:ip is present")
		expect(text(DECISION, { value: { entity: "ip" }, operator: "is_empty" })).toBe("If input:ip is empty")
	})

	it("the backend's option_labels win over the fallback", () => {
		const def = { ...DECISION, inputs: DECISION.inputs.map(i => (i.name === "operator" ? { ...i, option_labels: { greater_than: "is more than" } } : i)) }
		expect(text(def, { value: MALICIOUS, operator: "greater_than", compare: "0" })).toBe("If vt_1 · last_analysis_stats.malicious is more than “0”")
	})

	it("a binary operator with no compare value says it is not set", () => {
		const parts = partsOf(DECISION, { value: MALICIOUS, operator: "equals" })
		expect(parts.at(-1)).toEqual({ kind: "operand", text: "(not set)", source: "unset", mono: false })
	})
})

describe("de-7 unknown and unset operators", () => {
	it("an operator outside the input's options is its raw key, as code", () => {
		const parts = partsOf(DECISION, { value: MALICIOUS, operator: "matches_regex", compare: "x" })
		expect(parts).toContainEqual({ kind: "code", text: "matches_regex" })
	})

	it("a fallback-only key (an IOC type) on an operator input is code too: it is not one of the options", () => {
		expect(partsOf(DECISION, { value: MALICIOUS, operator: "IP" })).toContainEqual({ kind: "code", text: "IP" })
	})

	it("a made-up key on an input that lists no options has no label: code", () => {
		expect(operatorParts("made_up", { name: "operator" })).toEqual({ kind: "code", text: "made_up" })
		expect(operatorParts("greater_than", { name: "operator" })).toEqual({ kind: "word", text: "is greater than" })
	})

	it("a blank or missing operator says the condition is not set", () => {
		expect(text(DECISION, { value: MALICIOUS, operator: "  " })).toContain("(condition not set)")
		expect(text(DECISION, { value: MALICIOUS })).toContain("(condition not set)")
		expect(operatorParts(7, { name: "operator" })).toEqual({ kind: "operand", text: "(condition not set)", source: "unset", mono: false })
	})
})

describe("de-7 operands", () => {
	const op = (b: unknown, labels = LABELS) => operandPart(b, labels, { ip: "10.0.0.1" })

	it("a run input reads as the card rows read it (input:ip); an unknown one is said to be unknown", () => {
		expect(op({ entity: "ip" })).toEqual({ kind: "operand", text: "input:ip", source: "entity", mono: true })
		expect(op({ entity: "nope" })).toMatchObject({ text: "unknown run input nope", source: "missing" })
	})

	it("a block output is 'name · path', or the name alone", () => {
		expect(op({ node: "vt_1", path: "a.b" })).toEqual({ kind: "operand", text: "vt_1 · a.b", source: "block", mono: true })
		expect(op({ node: "es" })).toMatchObject({ text: "event_search_1", source: "block" })
	})

	it("a missing block says so", () => {
		expect(op({ node: "x", path: "p" })).toEqual({ kind: "operand", text: "missing block x · p", source: "missing", mono: true })
	})

	it("the current item, with or without a path", () => {
		expect(op({ item: "name" })).toEqual({ kind: "operand", text: "current item · name", source: "item", mono: true })
		expect(op({ item: "" })).toMatchObject({ text: "current item", source: "item" })
	})

	it("typed values are quoted, numbers and booleans too", () => {
		expect(op("ws-")).toEqual({ kind: "operand", text: "“ws-”", source: "literal", mono: false })
		expect(op(5)).toMatchObject({ text: "“5”", source: "literal" })
		expect(op(true)).toMatchObject({ text: "“true”", source: "literal" })
	})

	it("an empty input reads '(not set)'", () => {
		expect(op("")).toEqual({ kind: "operand", text: "(not set)", source: "unset", mono: false })
		expect(op(undefined)).toMatchObject({ text: "(not set)", source: "unset" })
	})

	it("a value with a hidden or bidi character is kept whole, as text", () => {
		const evil = "a‮b​c<b>x</b>"
		expect(op(evil)).toEqual({ kind: "operand", text: `“${evil}”`, source: "literal", mono: false })
	})

	it("a block id named __proto__ is inert", () => {
		expect(op({ node: "__proto__", path: "p" })).toMatchObject({ text: "missing block __proto__ · p", source: "missing" })
	})
})

describe("de-7 Filter: 'Keep items of <source> where <field> <operator> <compare>'", () => {
	it("with a field", () => {
		expect(text(FILTER, { source: { node: "es", path: "events" }, field: "agent_name", operator: "contains", compare: "ws-" })).toBe(
			"Keep items of event_search_1 · events where agent_name contains “ws-”"
		)
		expect(partsOf(FILTER, { source: { node: "es", path: "events" }, field: "agent_name", operator: "contains" })).toContainEqual({
			kind: "operand",
			text: "agent_name",
			source: "field",
			mono: true
		})
	})

	it("a blank field reads 'the item'", () => {
		expect(text(FILTER, { source: { node: "es", path: "events" }, field: " ", operator: "is_present" })).toBe(
			"Keep items of event_search_1 · events where the item is present"
		)
		expect(text(FILTER, { source: { entity: "ip" }, operator: "not_equals", compare: "1" })).toBe("Keep items of input:ip where the item does not equal “1”")
	})
})

describe("de-7 Extract: 'First <kind> in <value>'", () => {
	const kindWord: Record<string, string> = {
		ipv4: "IPv4 address",
		url: "URL",
		domain: "domain",
		sha256: "SHA-256 hash",
		sha1: "SHA-1 hash",
		md5: "MD5 hash",
		email: "email address",
		cve: "CVE id"
	}
	it.each(EXTRACT_KINDS)("kind %s", kind => {
		expect(text(EXTRACT, { value: { node: "vt_1", path: "data" }, kind })).toBe(`First ${kindWord[kind]} in vt_1 · data`)
	})

	it("lowercases a label only when its second letter is lowercase", () => {
		expect(midSentence("Domain")).toBe("domain")
		expect(midSentence("IPv4 address")).toBe("IPv4 address")
		expect(midSentence("URL")).toBe("URL")
		expect(midSentence("A")).toBe("A")
	})

	it("an unknown kind is code; an unset one says so", () => {
		expect(partsOf(EXTRACT, { value: { entity: "url" }, kind: "bitcoin" })).toContainEqual({ kind: "code", text: "bitcoin" })
		expect(text(EXTRACT, { value: { entity: "url" } })).toBe("First (kind not set) in input:url")
	})
})

describe("de-7 Format, Merge and Join", () => {
	it("format in text mode names each bound slot", () => {
		expect(text(FORMAT, { template: "VT {{1}} · {{2}}", value1: { node: "vt_1", path: "a" }, value3: { entity: "host" } })).toBe(
			"Fill the template “VT {{1}} · {{2}}” with {{1}} ← vt_1 · a, {{3}} ← input:host"
		)
		expect(text(FORMAT, { template: "x", mode: "text", value1: "lit" })).toBe("Fill the template “x” with {{1}} ← “lit”")
		// the template is an untrusted operand of its own, whole, in mono
		expect(partsOf(FORMAT, { template: "VirusTotal: {{1}}", value1: "a" })).toContainEqual({ kind: "operand", text: "“VirusTotal: {{1}}”", source: "literal", mono: true })
	})

	it("format in json mode, and with nothing bound", () => {
		expect(text(FORMAT, { template: "{}", mode: "json", value2: { item: "k" } })).toBe("Fill the JSON template “{}” with {{2}} ← current item · k")
		expect(text(FORMAT, { template: "x" })).toBe("Fill the template “x” (no values bound)")
		expect(text(FORMAT, {})).toBe("Fill the template (no values bound)")
		expect(text(FORMAT, { template: "  " })).toBe("Fill the template (no values bound)")
		expect(partsOf(FORMAT, { template: "x", mode: "yaml" })).toContainEqual({ kind: "code", text: "yaml" })
	})

	it("merge names 1, 2 or 3 sources, and the de-duplication", () => {
		expect(text(MERGE, { source1: { node: "es", path: "events" } })).toBe("Merge event_search_1 · events into one list")
		expect(text(MERGE, { source1: { node: "es", path: "a" }, source2: { node: "vt_1", path: "b" } })).toBe("Merge event_search_1 · a and vt_1 · b into one list")
		expect(text(MERGE, { source1: { node: "es", path: "a" }, source2: { node: "vt_1", path: "b" }, source4: { item: "c" }, dedup: "on" })).toBe(
			"Merge event_search_1 · a, vt_1 · b and current item · c into one list, dropping exact duplicates"
		)
		expect(text(MERGE, { dedup: "off" })).toBe("Merge (not set) into one list")
	})

	it("merge reads de-duplication as the engine does (on, true, yes, 1; any case, trimmed)", () => {
		const one = { source1: { node: "es", path: "a" } }
		for (const v of ["on", "ON", " on ", "true", "Yes", "1"]) {
			expect(text(MERGE, { ...one, dedup: v }), v).toBe("Merge event_search_1 · a into one list, dropping exact duplicates")
		}
		for (const v of ["off", "", "no", "0", "onn"]) expect(text(MERGE, { ...one, dedup: v }), v).toBe("Merge event_search_1 · a into one list")
		expect(dedupOn(true)).toBe(false)
	})

	it("join has its fixed sentence; any other block has none", () => {
		expect(text(JOIN, {})).toBe(JOIN_SENTENCE)
		expect(JOIN_SENTENCE).toBe("Runs once every incoming branch has settled, if any reached it")
		expect(blockSentence(COMMENT, { body: "x" }, LABELS, NO_ENTITIES)).toBeNull()
	})
})

describe("de-7 sentenceForNode", () => {
	it("the inputs a run recorded win over the canvas bindings", () => {
		const result = { data: { pending_inputs: { value: "recorded", operator: "equals", compare: "1" } } }
		expect(sentenceForNode(DECISION, { value: { entity: "ip" }, operator: "equals" }, result, LABELS, NO_ENTITIES)?.text).toBe("If “recorded” equals “1”")
	})

	it("a reopened run with no stored bindings has no sentence, but a Join still does", () => {
		const result = { data: { result: true } }
		expect(sentenceForNode(DECISION, {}, result, LABELS, NO_ENTITIES)).toBeNull()
		expect(sentenceForNode(JOIN, {}, result, LABELS, NO_ENTITIES)?.text).toBe(JOIN_SENTENCE)
		expect(sentenceForNode(COMMENT, { body: "x" }, null, LABELS, NO_ENTITIES)).toBeNull()
	})
})

describe("de-7 labelSelectRows", () => {
	const row = (over: Partial<InputRow>): InputRow => ({ name: "operator", label: "Condition", kind: "literal", text: "greater_than", ...over })

	it("a select literal reads by its label", () => {
		expect(labelSelectRows(DECISION, { rows: [row({})], optionalUnset: 0 }, { operator: "greater_than" }).rows[0].text).toBe("is greater than")
	})

	it("leaves run-input, block-output, param and unknown select values alone", () => {
		const rows = [
			row({ kind: "entity", text: "input:ip" }),
			row({ kind: "node", text: "← vt_1:a" }),
			row({ param: true, text: "greater_than" }),
			row({ text: "not_an_option" }),
			row({ name: "compare", text: "greater_than" })
		]
		expect(labelSelectRows(DECISION, { rows, optionalUnset: 2 }, { operator: "greater_than", compare: "greater_than" })).toEqual({ rows, optionalUnset: 2 })
	})
})

describe("de-7 decisionBranches", () => {
	const nameOf = (id: string) => LABELS[id] ?? id

	it("true and false are always listed, 'not connected' when empty", () => {
		expect(decisionBranches("d1", [], nameOf)).toEqual([
			{ branch: "true", word: "True", targets: [] },
			{ branch: "false", word: "False", targets: [] }
		])
		expect(BRANCH_EMPTY).toBe("not connected")
	})

	it("keeps edge order, adds On failure and the plain edges only when used, other branches counting as plain", () => {
		const edges = [
			{ source: "d1", target: "tag", branch: "true" },
			{ source: "d1", target: "es", branch: "true" },
			{ source: "d1", target: END_ID, branch: "false" },
			{ source: "d1", target: "vt_1", branch: "failure" },
			{ source: "d1", target: "x", branch: "TRUE" },
			{ source: "d1", target: "y" },
			{ source: "other", target: "z", branch: "true" }
		]
		expect(decisionBranches("d1", edges, nameOf)).toEqual([
			{ branch: "true", word: "True", targets: ["tag_alert_1", "event_search_1"] },
			{ branch: "false", word: "False", targets: ["End"] },
			{ branch: "failure", word: "On failure", targets: ["vt_1"] },
			{ branch: "always", word: "Plain (runs when met)", targets: ["x", "y"] }
		])
	})

	it("an id named __proto__ is inert", () => {
		const groups = decisionBranches("__proto__", [{ source: "__proto__", target: "__proto__", branch: "true" }], id => id)
		expect(groups[0]).toEqual({ branch: "true", word: "True", targets: ["__proto__"] })
		expect(Object.prototype).not.toHaveProperty("true")
	})
})

describe("de-7 review fixes: selects that load at runtime, plain edges, the run's own sentence", () => {
	const SHUFFLE_ACTION = {
		type: "shuffle_action",
		category: "action",
		risk: "change",
		inputs: [
			{ name: "app_id", label: "App", kind: "select" as const, required: true },
			{ name: "credential_id", label: "Credential", kind: "select" as const, required: true }
		]
	}

	it("a select with no declared options (a Shuffle credential named 'key', an app named 'IP') keeps its value", () => {
		const rows: InputRow[] = [
			{ name: "credential_id", label: "Credential", kind: "literal", text: "key" },
			{ name: "app_id", label: "App", kind: "literal", text: "IP" }
		]
		expect(labelSelectRows(SHUFFLE_ACTION, { rows }, { credential_id: "key", app_id: "IP" }).rows.map(r => r.text)).toEqual(["key", "IP"])
	})

	it("a row whose text a display name replaced is never relabelled, even when the stored value is an option", () => {
		const rows: InputRow[] = [{ name: "operator", label: "Condition", kind: "literal", text: "greater_than · named" }]
		expect(labelSelectRows(DECISION, { rows }, { operator: "greater_than" }).rows[0].text).toBe("greater_than · named")
	})

	it("a Decision's plain edge reads by what the engine does: it runs only when the Decision ran", () => {
		expect(PLAIN_BRANCH_WORD).toBe("Plain (runs when met)")
		expect(decisionBranches("d1", [{ source: "d1", target: "tag" }], id => LABELS[id] ?? id)[2]).toEqual({
			branch: "always",
			word: PLAIN_BRANCH_WORD,
			targets: ["tag_alert_1"]
		})
	})

	const defs = { decision: DECISION, filter: FILTER, join: JOIN }
	const canvasDecision = (operator: string) => ({ id: "d1", def: DECISION, bindings: { value: MALICIOUS, operator, compare: "0" }, result: { data: { result: true } } })

	it("a Decision edited after the run reads as the run evaluated it (the recorded graph)", () => {
		const recorded = { nodes: [{ id: "d1", type: "decision", inputs: { value: MALICIOUS, operator: "greater_than", compare: "0" } }] }
		const m = runSentences({ canvas: [canvasDecision("less_than")], recorded, rows: [], defs, labels: LABELS, entities: {} })
		expect(m.get("d1")?.text).toBe("If vt_1 · last_analysis_stats.malicious is greater than “0”")
	})

	it("without a recorded graph, a Decision's own result says what it compared", () => {
		const canvas = [{ ...canvasDecision("less_than"), result: { data: { result: true, value: "3", operator: "greater_than", compare: "0" } } }]
		expect(runSentences({ canvas, recorded: null, rows: [], defs, labels: LABELS, entities: {} }).get("d1")?.text).toBe("If “3” is greater than “0”")
	})

	it("with neither, the canvas bindings are used (a block the run never recorded)", () => {
		expect(runSentences({ canvas: [canvasDecision("less_than")], recorded: { nodes: [] }, rows: [], defs, labels: LABELS, entities: {} }).get("d1")?.text).toBe(
			"If vt_1 · last_analysis_stats.malicious is less than “0”"
		)
	})

	it("a sub-playbook's inner logic blocks get their sentence from the recorded graph, named by their recorded names", () => {
		const recorded = {
			nodes: [
				{ id: "sp/es", type: "event_search", inputs: {}, name: "inner_search" },
				{ id: "sp/d", type: "decision", inputs: { value: { node: "sp/es", path: "total" }, operator: "greater_than", compare: "5" } },
				{ id: "sp/j", type: "join", inputs: {} },
				{ id: "sp/f", type: "filter", inputs: { source: { node: "sp/es", path: "events" }, field: "host", operator: "contains", compare: "web" } }
			]
		}
		const rows = [
			{ node_id: "sp/d", node_type: "decision" },
			{ node_id: "sp/j", node_type: "join" },
			{ node_id: "sp/f", node_type: "filter" },
			{ node_id: "sp/es", node_type: "event_search" },
			{ node_id: "sp/unknown", node_type: "nope" }
		]
		const m = runSentences({ canvas: [], recorded, rows, defs, labels: LABELS, entities: {} })
		expect(m.get("sp/d")?.text).toBe("If inner_search · total is greater than “5”")
		expect(m.get("sp/j")?.text).toBe(JOIN_SENTENCE)
		expect(m.get("sp/f")?.text).toBe("Keep items of inner_search · events where host contains “web”")
		expect(m.has("sp/es")).toBe(false)
		expect(m.has("sp/unknown")).toBe(false)
	})

	it("a recorded block named __proto__ is a name like any other", () => {
		const recorded = { nodes: [{ id: "__proto__", type: "event_search", inputs: {}, name: "x" }, { id: "sp/d", type: "decision", inputs: { value: { node: "__proto__", path: "a" }, operator: "is_present" } }] }
		const m = runSentences({ canvas: [], recorded, rows: [{ node_id: "sp/d", node_type: "decision" }], defs, labels: {}, entities: {} })
		expect(m.get("sp/d")?.text).toBe("If x · a is present")
		expect(Object.prototype).not.toHaveProperty("a")
	})
})
