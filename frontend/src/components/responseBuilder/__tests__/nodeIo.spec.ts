/**
 * nodeIo (R21, debugger step 1): what a block ran with, as the result panel's "Inputs" rows. Every field is read from
 * `unknown` (an older run has none, a malformed one is dropped), a capped value shows its preview and says it was
 * cut, and each input names where it came from.
 */
import { describe, expect, it } from "vitest"
import { durationText } from "../blockView"
import { cappedValue, defaultedInputsOf, durationMsOf, inputRowsOf, inputSourcesOf, inputValueText, resolvedInputsOf, sourceChip } from "../nodeIo"

const RESULT = {
	status: "ok",
	resolved_inputs: {
		ip: "203.0.113.7",
		note: "fixed text",
		host: "web-01",
		args: ["a", "b"],
		cmd: { truncated: true, preview: "Get-Process", bytes: 9123 }
	},
	input_sources: {
		ip: { kind: "node", node: "vt1", path: "data.ip", untrusted: true },
		note: { kind: "literal", untrusted: false },
		host: { kind: "entity", entity_type: "host", untrusted: false },
		args: { kind: "item", node: "list1", path: "name", untrusted: false },
		cmd: { kind: "node", node: "gone", path: "", untrusted: false }
	},
	duration_ms: 412
}

describe("nodeIo rows", () => {
	it("one row per resolved input, in the server's order, with value, cut note, chip and untrusted flag", () => {
		const rows = inputRowsOf(RESULT, { vt1: "VirusTotal lookup" })
		expect(rows.map(r => r.name)).toEqual(["ip", "note", "host", "args", "cmd"])
		expect(rows[0]).toEqual({ name: "ip", value: "203.0.113.7", cut: "", chip: "← VirusTotal lookup.data.ip", kind: "node", untrusted: true, optional: false, defaultUsed: false })
		expect(rows[1]).toMatchObject({ chip: "Literal", untrusted: false })
		expect(rows[2]).toMatchObject({ chip: "Alert entity: host" })
		expect(rows[3]).toMatchObject({ value: '["a","b"]', chip: "item.name" })
		expect(rows[4]).toMatchObject({ value: "Get-Process", cut: "(cut · whole value is 9,123 bytes)", chip: "← gone" })
	})

	it("an older run (no fields, null, or not objects) has no rows", () => {
		for (const r of [null, undefined, "x", {}, { resolved_inputs: null }, { resolved_inputs: [1] }]) expect(inputRowsOf(r)).toEqual([])
		expect(resolvedInputsOf({ resolved_inputs: "x" })).toBeNull()
	})

	it("an input with no recorded source has an empty chip and is not marked untrusted", () => {
		const rows = inputRowsOf({ resolved_inputs: { a: "1" }, input_sources: { a: { kind: "weird", untrusted: true } } })
		expect(rows[0]).toMatchObject({ chip: "", kind: null, untrusted: false })
	})

	it("drops malformed sources and keeps only a literal true as untrusted", () => {
		const s = inputSourcesOf({ input_sources: { a: "node", b: { kind: "literal", untrusted: "yes" }, c: null } })
		expect(Object.keys(s)).toEqual(["b"])
		expect(s.b.untrusted).toBe(false)
	})
})

describe("nodeIo values and chips", () => {
	it("a value is shown whole: text as is, anything else as JSON; a cap without bytes says only 'cut'", () => {
		const long = "x".repeat(5000)
		expect(inputValueText(long)).toEqual({ value: long, cut: "" })
		expect(inputValueText(3)).toEqual({ value: "3", cut: "" })
		expect(inputValueText(null)).toEqual({ value: "null", cut: "" })
		expect(inputValueText({ truncated: true, preview: "abc" })).toEqual({ value: "abc", cut: "(cut)" })
		expect(cappedValue({ truncated: "true", preview: "abc", bytes: 3 })).toBeNull()
		expect(inputValueText({ truncated: false, preview: "abc" }).value).toBe('{"truncated":false,"preview":"abc"}')
	})

	it("chips name the source; an empty path drops the separator", () => {
		expect(sourceChip({ kind: "literal", untrusted: false })).toBe("Literal")
		expect(sourceChip({ kind: "entity", untrusted: false })).toBe("Alert entity")
		expect(sourceChip({ kind: "item", untrusted: false })).toBe("item")
		expect(sourceChip({ kind: "node", node: "n1", path: "data", untrusted: false }, { n1: "Search" })).toBe("← Search.data")
		expect(sourceChip({ kind: "node", untrusted: false })).toBe("← an upstream block")
		expect(sourceChip(null)).toBe("")
	})

	it("a label lookup never reads an inherited key", () => {
		expect(sourceChip({ kind: "node", node: "constructor", path: "", untrusted: false }, {})).toBe("← constructor")
	})
})

describe("nodeIo duration", () => {
	it("reads duration_ms and words it with blockView's one formatter (RB-19)", () => {
		expect(durationMsOf(RESULT)).toBe(412)
		expect(durationText(412)).toBe("412 ms")
		expect(durationText(1290)).toBe("1.3 s")
		expect(durationText(126_000)).toBe("2.1 min")
		for (const r of [null, {}, { duration_ms: null }, { duration_ms: -1 }, { duration_ms: "412" }]) expect(durationMsOf(r)).toBeNull()
		expect(durationText(durationMsOf(null))).toBe("")
	})
})

describe("cF-8: optional bindings in the run view", () => {
	const LIVE = {
		status: "ok",
		resolved_inputs: { value1: "A did not run", value2: "kept" },
		input_sources: {
			value1: { kind: "node", node: "a", path: "text", untrusted: false, optional: true, default_used: true },
			value2: { kind: "node", node: "b", path: "text", untrusted: false, optional: true },
			value3: { kind: "node", node: "b", untrusted: false, optional: "yes", default_used: 1 }
		}
	}

	it("inputSourcesOf keeps optional and default_used only when exactly true", () => {
		const s = inputSourcesOf(LIVE)
		expect(s.value1).toMatchObject({ optional: true, default_used: true })
		expect(s.value2.optional).toBe(true)
		expect("default_used" in s.value2).toBe(false)
		expect("optional" in s.value3).toBe(false)
		expect("default_used" in s.value3).toBe(false)
	})

	it("defaultedInputsOf merges input_sources and a dry run's data.defaulted_inputs, each name once, sorted", () => {
		expect(defaultedInputsOf(LIVE)).toEqual(["value1"])
		const dry = { status: "ok", data: { dry_run: true, defaulted_inputs: ["value2", 7, null, "value1", "value2"] }, input_sources: { value1: { kind: "node", default_used: true } } }
		expect(defaultedInputsOf(dry)).toEqual(["value1", "value2"])
		for (const r of [null, {}, { data: { defaulted_inputs: "value1" } }, { data: [] }]) expect(defaultedInputsOf(r)).toEqual([])
	})

	it("inputRowsOf sets defaultUsed for a dry run with only data.defaulted_inputs; the value is the default the run read", () => {
		const dry = { status: "ok", resolved_inputs: { value1: "x", value2: "B did not run" }, data: { dry_run: true, defaulted_inputs: ["value2"] } }
		const rows = inputRowsOf(dry)
		expect(rows[0]).toMatchObject({ name: "value1", optional: false, defaultUsed: false })
		expect(rows[1]).toMatchObject({ name: "value2", value: "B did not run", defaultUsed: true })
		expect(rows.every(r => !("fallback" in r))).toBe(true)
		// the run's own record says optional
		expect(inputRowsOf(LIVE)[0]).toMatchObject({ optional: true, defaultUsed: true })
		expect(inputRowsOf(LIVE)[1]).toMatchObject({ optional: true, defaultUsed: false })
	})

	it("inputRowsOf reads optional only from what the server recorded, never from the editable canvas", () => {
		// a run where value2 wasn't optional; the canvas binding is made optional afterwards: the row says nothing of it
		const ran = { status: "ok", resolved_inputs: { value2: "B" }, input_sources: { value2: { kind: "node", node: "b", path: "text" } } }
		const rows = inputRowsOf(ran)
		expect(rows[0]).toMatchObject({ name: "value2", value: "B", optional: false, defaultUsed: false })
		expect("fallback" in rows[0]).toBe(false)
		// inputRowsOf takes no bindings: a third argument can't sneak the canvas back in
		expect(inputRowsOf.length).toBeLessThanOrEqual(2)
	})
})
