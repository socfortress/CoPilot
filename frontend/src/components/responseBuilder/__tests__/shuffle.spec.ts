/**
 * SH2's pure Shuffle helpers: which customer's Shuffle a playbook uses, the risk an action carries (fail closed),
 * the block type that risk places, an action's JSON Schema as configure fields, the `arguments` literal those
 * fields write and read back, the issues a block shows, and a run's output read defensively.
 */
import { describe, expect, it } from "vitest"
import { egressText, IDENTIFIER_INPUT, inputRows, NOT_SET } from "../blockView"
import {
	argInputName,
	argumentIssues,
	argumentsBound,
	blockTypeFor,
	credentialIssue,
	decodeArguments,
	encodeArguments,
	fieldDefaults,
	isJsonObjectText,
	isShuffleAction,
	isShuffleType,
	isShuffleWorkflow,
	NOT_AN_INPUT,
	resolveShuffleCustomer,
	resolveShuffleScope,
	riskOfShuffleType,
	schemaFields,
	SHUFFLE_RISK_BADGE,
	shuffleEntryKey,
	shuffleRisk,
	shuffleRunView,
	shuffleWorkflowKey,
	unknownArguments
} from "../shuffle"
import { shuffleDefs } from "./fixtures/shuffle"

const ALL = new Set(["shuffle_action_read", "shuffle_action_write", "shuffle_action_change", "shuffle_workflow"])

describe("resolveShuffleScope", () => {
	it("takes what the launch sends first, then the open run's, then the alert's", () => {
		expect(resolveShuffleCustomer({ launch: "c", run: "r", alert: "a", global: ["g"] })).toBe("c")
		expect(resolveShuffleCustomer({ launch: "", run: "r", alert: "a", global: ["g"] })).toBe("r")
		expect(resolveShuffleCustomer({ launch: "  ", run: null, alert: "a", global: ["g"] })).toBe("a")
	})
	it("uses the global filter only when it holds exactly one customer", () => {
		expect(resolveShuffleCustomer({ global: ["g"] })).toBe("g")
		expect(resolveShuffleCustomer({ global: [] })).toBeNull()
		expect(resolveShuffleCustomer({ global: ["g", "h"] })).toBeNull()
		expect(resolveShuffleCustomer({ global: null })).toBeNull()
		expect(resolveShuffleCustomer({})).toBeNull()
	})
	it("says so when the customer listed isn't the one a launch sends", () => {
		expect(resolveShuffleScope({ launch: "acme", global: ["g"] })).toEqual({ code: "acme", source: "launch", note: null })
		const fromFilter = resolveShuffleScope({ launch: "", global: ["g"] })
		expect(fromFilter.source).toBe("global")
		expect(fromFilter.note).toBe("Listing g's Shuffle from the customer filter: a launch uses it only once g is the run's customer in Run inputs")
		expect(resolveShuffleScope({ run: "r" }).note).toContain("from the open run")
		expect(resolveShuffleScope({ alert: "a" }).note).toContain("from the alert")
		expect(resolveShuffleScope({})).toEqual({ code: null, source: null, note: null })
	})
})

describe("shuffleRisk", () => {
	it("is the worst of the declared risk and the hints", () => {
		expect(shuffleRisk("read", { destructive: true })).toBe("change")
		expect(shuffleRisk("read", { read_only: true })).toBe("read")
		expect(shuffleRisk("read", { read_only: false })).toBe("write")
		expect(shuffleRisk("read", {})).toBe("write")
		expect(shuffleRisk("change", { read_only: true })).toBe("change")
		expect(shuffleRisk("write", null)).toBe("write")
	})
	it("fails closed: an unknown or absent risk is a change", () => {
		expect(shuffleRisk(undefined)).toBe("change")
		expect(shuffleRisk("delete")).toBe("change")
		expect(shuffleRisk(null, { read_only: true })).toBe("change")
		expect(shuffleRisk("READ")).toBe("change")
	})
})

describe("blockTypeFor", () => {
	it("places an action's own type when the registry offers it", () => {
		expect(blockTypeFor("action", "read", ALL)).toBe("shuffle_action_read")
		expect(blockTypeFor("action", "write", ALL)).toBe("shuffle_action_write")
		expect(blockTypeFor("action", "change", ALL)).toBe("shuffle_action_change")
	})
	it("falls back to a stronger type, never a weaker one, and none when there is none", () => {
		expect(blockTypeFor("action", "write", new Set(["shuffle_action_read", "shuffle_action_change"]))).toBe("shuffle_action_change")
		expect(blockTypeFor("action", "change", new Set(["shuffle_action_read", "shuffle_action_write"]))).toBeNull()
		expect(blockTypeFor("action", "read", new Set())).toBeNull()
	})
	it("takes the server's named type when registered and not weaker", () => {
		const reg = new Set(["shuffle_action_read", "shuffle_action_write", "shuffle_action_change", "shuffle_workflow_read"])
		expect(blockTypeFor("action", "read", reg, "shuffle_action_write")).toBe("shuffle_action_write")
		expect(blockTypeFor("action", "change", reg, "shuffle_action_read")).toBe("shuffle_action_change")
		expect(blockTypeFor("action", "read", reg, "shuffle_workflow_read")).toBe("shuffle_action_read")
		expect(blockTypeFor("action", "read", reg, "copilot_action")).toBe("shuffle_action_read")
	})
	it("places a workflow's per-risk type, else the generic one", () => {
		expect(blockTypeFor("workflow", "read", ALL)).toBe("shuffle_workflow")
		expect(blockTypeFor("workflow", "read", new Set(["shuffle_workflow_read", "shuffle_workflow"]))).toBe("shuffle_workflow_read")
		expect(blockTypeFor("workflow", "change", new Set(["shuffle_workflow_read"]))).toBeNull()
	})
	it("names the types and their risks", () => {
		expect(isShuffleAction("shuffle_action_write")).toBe(true)
		expect(isShuffleAction("shuffle_workflow")).toBe(false)
		expect(isShuffleWorkflow("shuffle_workflow_change")).toBe(true)
		expect(isShuffleType("copilot_action")).toBe(false)
		expect(isShuffleType(undefined)).toBe(false)
		expect(riskOfShuffleType("shuffle_action_change")).toBe("change")
		expect(riskOfShuffleType("shuffle_workflow")).toBeNull()
	})
	it("words each risk as a badge", () => {
		expect(SHUFFLE_RISK_BADGE.read.word).toBe("Read")
		expect(SHUFFLE_RISK_BADGE.write.word).toBe("Writes")
		expect(SHUFFLE_RISK_BADGE.change.word).toBe("Changes (needs approval)")
		expect(SHUFFLE_RISK_BADGE.change.tone).toBe("error")
	})
})

const SCHEMA = {
	type: "object",
	properties: {
		title: { type: "string", title: "Title", description: "The case title" },
		tlp: { type: "string", enum: ["WHITE", "GREEN", 3] },
		flag: { type: "boolean", default: false },
		count: { type: "integer", default: 2 },
		ratio: { type: "number" },
		tags: { type: "array", default: ["a"] },
		custom: { type: ["object", "null"] },
		note: { type: ["null", "string"] },
		odd: "not an object"
	},
	required: ["title", 7, "count"]
}

describe("schemaFields", () => {
	it("maps each property to its control, in the schema's order", () => {
		const fields = schemaFields(SCHEMA)
		expect(fields.map(f => [f.name, f.kind])).toEqual([
			["title", "text"],
			["tlp", "select"],
			["flag", "bool"],
			["count", "number"],
			["ratio", "number"],
			["tags", "json"],
			["custom", "json"],
			["note", "text"],
			["odd", "text"]
		])
	})
	it("reads the label, the required list, the defaults and the enum as text", () => {
		const fields = schemaFields(SCHEMA)
		const by = (n: string) => fields.find(f => f.name === n)
		expect(by("title")?.label).toBe("Title")
		expect(by("tlp")?.label).toBe("tlp")
		expect(by("title")?.required).toBe(true)
		expect(by("count")?.required).toBe(true)
		expect(by("flag")?.required).toBe(false)
		expect(by("tlp")?.enum).toEqual(["WHITE", "GREEN", "3"])
		expect(by("flag")?.default).toBe("false")
		expect(by("tags")?.default).toBe("[\"a\"]")
		expect(by("title")?.description).toBe("The case title")
		expect(fieldDefaults(fields)).toEqual({ flag: "false", count: "2", tags: "[\"a\"]" })
	})
	it("gives no field for a malformed schema", () => {
		expect(schemaFields(null)).toEqual([])
		expect(schemaFields("x")).toEqual([])
		expect(schemaFields([])).toEqual([])
		expect(schemaFields({ properties: [] })).toEqual([])
		expect(schemaFields({ properties: "nope" })).toEqual([])
	})
})

describe("encodeArguments and decodeArguments", () => {
	const fields = schemaFields(SCHEMA)
	it("types each value by its property and leaves blanks out", () => {
		const raw = encodeArguments({ title: "Phish", count: "5", flag: "true", tags: "[\"x\"]", ratio: " ", custom: "{\"a\":1}" }, fields)
		expect(JSON.parse(raw)).toEqual({ title: "Phish", count: 5, flag: true, tags: ["x"], custom: { a: 1 } })
	})
	it("keeps a value that doesn't parse as its text, and one the schema doesn't list", () => {
		const raw = encodeArguments({ count: "five", tags: "[oops", extra: "kept" }, fields)
		expect(JSON.parse(raw)).toEqual({ count: "five", tags: "[oops", extra: "kept" })
	})
	it("is empty when nothing is set", () => {
		expect(encodeArguments({}, fields)).toBe("")
		expect(encodeArguments({ title: "" }, fields)).toBe("")
	})
	it("reads the literal back as one text per argument", () => {
		const raw = encodeArguments({ title: "Phish", count: "5", flag: "false", tags: "[\"x\"]" }, fields)
		expect(decodeArguments(raw)).toEqual({ title: "Phish", count: "5", flag: "false", tags: "[\"x\"]" })
		expect(decodeArguments("{\"n\":null}")).toEqual({ n: "" })
	})
	it("reads anything else as no arguments", () => {
		expect(decodeArguments({ node: "a" })).toEqual({})
		expect(decodeArguments("not json")).toEqual({})
		expect(decodeArguments("[1,2]")).toEqual({})
		expect(decodeArguments("")).toEqual({})
		expect(decodeArguments(undefined)).toEqual({})
	})
	it("tells a bound arguments input from a literal", () => {
		expect(argumentsBound({ node: "a", path: "x" })).toBe(true)
		expect(argumentsBound("{}")).toBe(false)
		expect(argumentsBound(undefined)).toBe(false)
	})
})

describe("argumentIssues and credentialIssue", () => {
	const fields = schemaFields(SCHEMA)
	it("names a required argument not set, a bad number and bad JSON", () => {
		const issues = argumentIssues({ count: "x", tags: "[", custom: "{}" }, fields)
		expect(issues).toEqual([
			{ name: "title", text: NOT_SET },
			{ name: "count", text: "Not a number" },
			{ name: "tags", text: "Not valid JSON" }
		])
		expect(argumentIssues({ title: "t", count: "3" }, fields)).toEqual([])
	})
	it("names a value set for a property the schema doesn't list", () => {
		expect(argumentIssues({ title: "t", gone: "x" }, fields)).toEqual([{ name: "gone", text: NOT_AN_INPUT }])
		expect(unknownArguments({ title: "t", gone: "x" }, { "arg.old": "v", "arg.title": "t", arguments: "" }, fields)).toEqual([
			{ name: "gone", bound: false },
			{ name: "old", bound: true }
		])
		expect(unknownArguments({ title: "t" }, { "arg.title": "t" }, fields)).toEqual([])
	})
	it("takes a required argument with a default as set (the run sends the default)", () => {
		const withDefault = schemaFields({ type: "object", properties: { level: { type: "integer", default: 2 } }, required: ["level"] })
		expect(argumentIssues({}, withDefault)).toEqual([])
		expect(argumentIssues({ level: "" }, withDefault)).toEqual([])
	})
	it("says what a credential-requiring app is missing", () => {
		expect(credentialIssue(true, [], "", "TheHive 5")).toBe("TheHive 5 needs a saved credential and this customer's Shuffle org has none")
		expect(credentialIssue(true, [{ id: "c" }, { id: "d" }], "", "TheHive 5")).toBe("Pick a saved credential for TheHive 5")
		// with one saved, the run uses it (as the server does)
		expect(credentialIssue(true, [{ id: "c" }], "", "TheHive 5")).toBe("")
		expect(credentialIssue(true, [{ id: "c" }], "c", "TheHive 5")).toBe("")
		expect(credentialIssue(true, [{ id: "c" }], "zzz", "TheHive 5")).toBe("This credential isn't one of TheHive 5's saved credentials")
		expect(credentialIssue(false, [], "", "Wazuh")).toBe("")
		// an id that isn't the app's is refused whether or not the app needs a credential
		expect(credentialIssue(false, [{ id: "c" }], "gone", "Wazuh")).toBe("This credential isn't one of Wazuh's saved credentials")
		expect(credentialIssue(false, [], "gone", "Wazuh")).toBe("This credential isn't one of Wazuh's saved credentials")
	})
	it("tells a JSON object from anything else", () => {
		expect(isJsonObjectText("{\"a\":1}")).toBe(true)
		expect(isJsonObjectText("[1]")).toBe(false)
		expect(isJsonObjectText("hello")).toBe(false)
		expect(isJsonObjectText("")).toBe(false)
	})
	it("names an argument's own binding input as the backend accepts it", () => {
		expect(argInputName("case_id")).toBe("arg.case_id")
		expect(argInputName("has space")).toBeNull()
		expect(argInputName("x".repeat(65))).toBeNull()
	})
})

describe("keys and the run view", () => {
	it("keys entries per customer", () => {
		expect(shuffleEntryKey("acme", "app-1", "get")).toBe("shuffle:acme:app:app-1:get")
		expect(shuffleWorkflowKey("acme", "wf")).toBe("shuffle:acme:workflow:wf")
	})
	it("reads a run's output defensively", () => {
		expect(shuffleRunView(null)).toEqual({ status: null, executionId: null, steps: [], resultTruncated: false })
		expect(shuffleRunView("SUCCESS")).toEqual({ status: null, executionId: null, steps: [], resultTruncated: false })
		expect(shuffleRunView({ status: true, execution_id: {}, steps: "no" })).toEqual({ status: null, executionId: null, steps: [], resultTruncated: false })
		expect(
			shuffleRunView({
				status: "SUCCESS",
				execution_id: "exec-1",
				steps: [{ label: "Get case", status: "SUCCESS" }, null, "x", { label: 5 }, { status: "SKIPPED" }]
			})
		).toEqual({
			status: "SUCCESS",
			executionId: "exec-1",
			steps: [
				{ label: "Get case", status: "SUCCESS" },
				{ label: "5", status: "" },
				{ label: "", status: "SKIPPED" }
			],
			resultTruncated: false
		})
	})
})

describe("a Shuffle block's card", () => {
	it("lists each argument, the typed ones and those bound on their own, and names the action it runs", () => {
		const def = shuffleDefs().find(d => d.type === "shuffle_action_write")
		if (!def) throw new Error("no def")
		const { rows } = inputRows(
			def,
			{ app_id: "app-thehive", action: "create_case", credential_id: "cred-1", arguments: "{\"severity\":2}", "arg.title": { node: "fmt", path: "text" } },
			{ fmt: "format_1" },
			{}
		)
		const byName = Object.fromEntries(rows.map(r => [r.name, r]))
		expect(byName["arguments.severity"].text).toBe("2")
		expect(byName["arg.title"].label).toBe("title")
		expect(byName["arg.title"].text).toContain("format_1")
		expect(byName.action).toBeUndefined()
		expect(IDENTIFIER_INPUT.shuffle_action_write.input).toBe("action")
		expect(IDENTIFIER_INPUT.shuffle_workflow_change.input).toBe("workflow_id")
	})
	it("says the data goes to the app via Shuffle", () => {
		expect(egressText({ what: "data", to: ["TheHive 5"], via: "Shuffle" })).toBe("Sends data to TheHive 5 via Shuffle")
		expect(egressText({ what: "indicators", to: ["VirusTotal"] })).toBe("Sends indicators to: VirusTotal")
	})
})
