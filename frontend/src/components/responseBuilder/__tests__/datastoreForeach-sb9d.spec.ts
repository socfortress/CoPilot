/**
 * SB-9D: a Shuffle datastore read or write in a bounded for-each, as pure functions. The Advanced tab's note for each
 * (at most 25 items, one read or write per item, the loop stops when Shuffle refuses), a read listing its category
 * refused in a loop with the server's text, the loop's own item limit (25 rows, never cut to Shuffle's 10), whether a
 * block reads the current item (validate.py datastore_reads_item), the inspector's two for-each warnings, the Read
 * select's list option closed while looping, the wrapper's runs / not_sent / item_cap offered to the picker, the two
 * list-length codes treated as cross-block and the docs pane's corrected for-each rule.
 */
import type { PlaybookOutputField } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { blockDeclaredOutputs } from "../datapaths"
import * as DS from "../shuffleDatastore"
import {
	foreachItemLimit,
	foreachNote,
	foreachRefusal,
	isDatastoreForeachType,
	isShuffleForeachResult,
	MAX_SHUFFLE_FOREACH_ITEMS,
	SHUFFLE_FOREACH_NOTE,
	shuffleForeachView
} from "../shuffleForeach"
import { CROSS_BLOCK_CODES } from "../validationIssues"

const READ = "shuffle_datastore_read"
const WRITE = "shuffle_datastore_write"
const DELETE = "shuffle_datastore_delete"

function row(index: number, over: Record<string, unknown> = {}): Record<string, unknown> {
	return { index, item: `host-${index}`, status: "ok", execution_id: null, result: { found: true, key: `seen:host-${index}` }, error: null, ...over }
}

describe("the for-each note and refusal (SB-9D)", () => {
	it("gives a datastore read and write their own note, plainly worded, and none to a delete or Recent runs", () => {
		expect(foreachNote(READ)).toBe(DS.DATASTORE_FOREACH_READ_NOTE)
		expect(foreachNote(WRITE)).toBe(DS.DATASTORE_FOREACH_WRITE_NOTE)
		expect(DS.DATASTORE_FOREACH_READ_NOTE).toContain("At most 25 items")
		expect(DS.DATASTORE_FOREACH_READ_NOTE).toContain("each item is one datastore read")
		expect(DS.DATASTORE_FOREACH_READ_NOTE).toContain("the loop stops when Shuffle refuses")
		expect(DS.DATASTORE_FOREACH_WRITE_NOTE).toContain("each item is one datastore write, one of the run's 25 writes")
		expect(foreachNote(DELETE)).toBeNull()
		expect(foreachNote("shuffle_workflow_runs")).toBeNull()
		expect(foreachNote("format")).toBeNull()
		expect(foreachNote("shuffle_action_read")).toBe(SHUFFLE_FOREACH_NOTE)
	})

	it("refuses a read listing its category with the server's text, and only that read", () => {
		expect(foreachRefusal(READ, "read", { mode: "list" })).toBe(DS.DATASTORE_LIST_IN_FOREACH_TEXT)
		expect(foreachRefusal(READ, "read", { mode: " list " })).toBe(DS.DATASTORE_LIST_IN_FOREACH_TEXT)
		expect(foreachRefusal(READ, "read", { mode: "key" })).toBeNull()
		expect(foreachRefusal(READ, "read", {})).toBeNull()
		expect(foreachRefusal(READ, "read")).toBeNull()
		expect(foreachRefusal(READ, "read", null)).toBeNull()
		expect(foreachRefusal(WRITE, "write", { mode: "list" })).toBeNull()
	})
})

describe("the loop's item limit (SB-9D)", () => {
	it("is 10 for a Shuffle read, 25 for a datastore read or write, null otherwise", () => {
		expect(foreachItemLimit("shuffle_action_read")).toBe(MAX_SHUFFLE_FOREACH_ITEMS)
		expect(foreachItemLimit("shuffle_workflow_read")).toBe(10)
		expect(foreachItemLimit(READ)).toBe(DS.MAX_DATASTORE_FOREACH_ITEMS)
		expect(foreachItemLimit(WRITE)).toBe(25)
		expect(foreachItemLimit(DELETE)).toBeNull()
		expect(foreachItemLimit("format")).toBeNull()
		expect(isDatastoreForeachType(READ)).toBe(true)
		expect(isDatastoreForeachType(WRITE)).toBe(true)
		expect(isDatastoreForeachType(DELETE)).toBe(false)
	})

	it("keeps a datastore loop's 25 rows (index 24 shown, 25 and -1 dropped); a Shuffle read's stay at 10", () => {
		const runs = [...Array.from({ length: 26 }, (_, i) => row(i)), row(-1)]
		const ds = shuffleForeachView({ runs, count: 25 }, READ)
		expect(ds?.rows.map(r => r.index)).toEqual(Array.from({ length: 25 }, (_, i) => i))
		expect(ds?.rows.at(-1)?.position).toBe(25)
		expect(ds?.rows.every(r => r.executionId === null)).toBe(true)
		const shuffle = shuffleForeachView({ runs })
		expect(shuffle?.rows.map(r => r.index)).toEqual(Array.from({ length: 10 }, (_, i) => i))
	})

	it("never reads a datastore loop's unsent rows as Shuffle's app-run cap", () => {
		const capped = { runs: [row(0, { status: "not_sent", result: null, error: "Not sent: a run may make at most 10 Shuffle app runs" })] }
		expect(shuffleForeachView(capped, WRITE)?.allRunCapped).toBe(false)
		expect(shuffleForeachView(capped)?.allRunCapped).toBe(true)
	})

	it("leaves isShuffleForeachResult to Shuffle run blocks (no app-run note on a datastore recovery card)", () => {
		expect(isShuffleForeachResult(READ, { runs: [], results: [], count: 1 })).toBe(false)
		expect(isShuffleForeachResult("shuffle_action_read", { results: [], count: 1 })).toBe(true)
	})
})

describe("datastoreReadsItem (SB-9D)", () => {
	it("is true when the key, category or a write's value reads the current item", () => {
		expect(DS.datastoreReadsItem(READ, { key: { item: "" } })).toBe(true)
		expect(DS.datastoreReadsItem(READ, { key: { item: "host" } })).toBe(true)
		expect(DS.datastoreReadsItem(WRITE, { key: "seen", value: { item: "" } })).toBe(true)
		expect(DS.datastoreReadsItem(WRITE, { key: "seen", category: { item: "" } })).toBe(true)
	})

	it("is false when none does (typed, an alert entity or another block's output)", () => {
		expect(DS.datastoreReadsItem(READ, { key: "seen:1" })).toBe(false)
		expect(DS.datastoreReadsItem(READ, { key: { entity: "hostname" } })).toBe(false)
		expect(DS.datastoreReadsItem(READ, { key: { node: "fmt", path: "output" }, value: { item: "" } })).toBe(false)
		expect(DS.datastoreReadsItem(WRITE, { key: { node: "fmt", path: "output" }, value: "x" })).toBe(false)
		expect(DS.datastoreReadsItem(WRITE, {})).toBe(false)
		expect(DS.datastoreReadsItem(WRITE, null)).toBe(false)
	})

	it("is true for any other type", () => {
		expect(DS.datastoreReadsItem(DELETE, { key: "x" })).toBe(true)
		expect(DS.datastoreReadsItem("format", {})).toBe(true)
	})
})

describe("datastoreFieldNotes in a for-each (SB-9D)", () => {
	const foreach = { node: "list", path: "items" }

	it("warns under a typed key that reads no item", () => {
		const n = DS.datastoreFieldNotes(READ, "key", { key: "seen:1" }, foreach)
		expect(n.warnings).toEqual([DS.DATASTORE_FOREACH_ITEM_UNUSED_TEXT])
		expect(n.help).toEqual([DS.datastoreItemRemedy(READ)])
	})

	it("names only the inputs the builder can bind to the item (a read has no value; a category never takes it)", () => {
		expect(DS.datastoreItemRemedy(READ)).toContain("bind the key to the current item")
		expect(DS.datastoreItemRemedy(READ)).not.toMatch(/value|category/)
		expect(DS.datastoreItemRemedy(WRITE)).toContain("bind the key or the value to the current item")
		expect(DS.datastoreItemRemedy(WRITE)).not.toContain("category")
		expect(DS.datastoreItemRemedy(DELETE)).toBeNull()
		expect(DS.datastoreItemRemedy("format")).toBeNull()
	})

	it("the loop notes name the credentials, and say a key Shuffle refuses fails only its item", () => {
		for (const note of [DS.DATASTORE_FOREACH_READ_NOTE, DS.DATASTORE_FOREACH_WRITE_NOTE]) {
			expect(note).not.toContain("a rejected key")
			expect(note).toContain("CoPilot's Shuffle credentials rejected")
			expect(note).toContain("a key Shuffle refuses fails only its item")
		}
	})

	it("warns under an entity-bound key, beside Checked when the block runs", () => {
		const n = DS.datastoreFieldNotes(WRITE, "key", { key: { entity: "hostname" }, value: "x" }, foreach)
		expect(n.warnings).toEqual([DS.DATASTORE_FOREACH_ITEM_UNUSED_TEXT])
		expect(n.boundNote).toBe(DS.BOUND_NOTE)
	})

	it("says nothing more when the key or a write's value reads the item", () => {
		expect(DS.datastoreFieldNotes(READ, "key", { key: { item: "" } }, foreach).warnings).toEqual([])
		expect(DS.datastoreFieldNotes(WRITE, "key", { key: "seen", value: { item: "" } }, foreach).warnings).toEqual([])
		expect(DS.datastoreFieldNotes(WRITE, "key", { key: "seen", value: { item: "" } }, foreach).help).toEqual([])
	})

	it("a read listing its category: the list warning under Read, and no item warning under its key", () => {
		const mode = DS.datastoreFieldNotes(READ, "mode", { mode: "list", key: "x" }, foreach)
		expect(mode.warnings).toEqual([DS.DATASTORE_LIST_IN_FOREACH_TEXT])
		const key = DS.datastoreFieldNotes(READ, "key", { mode: "list", key: "x" }, foreach)
		expect(key.warnings).not.toContain(DS.DATASTORE_FOREACH_ITEM_UNUSED_TEXT)
	})

	it("is unchanged without a for-each", () => {
		for (const [type, input, bindings] of [
			[READ, "key", { key: "seen:1" }],
			[WRITE, "key", { key: { entity: "hostname" } }],
			[READ, "mode", { mode: "list" }],
			[WRITE, "value", { value: "x" }]
		] as const) {
			expect(DS.datastoreFieldNotes(type, input, bindings, undefined)).toEqual(DS.datastoreFieldNotes(type, input, bindings))
			expect(DS.datastoreFieldNotes(type, input, bindings, null)).toEqual(DS.datastoreFieldNotes(type, input, bindings))
		}
		expect(DS.datastoreFieldNotes(READ, "key", { key: "seen:1" }).warnings).toEqual([])
		expect(DS.datastoreFieldNotes(READ, "mode", { mode: "list" }).warnings).toEqual([])
	})

	it("never warns a delete (it never loops: a change)", () => {
		expect(DS.datastoreFieldNotes(DELETE, "key", { key: "x" }, foreach).warnings).toEqual([])
	})
})

describe("the Read select while looping (SB-9D)", () => {
	it("closes only the list option of a looping read's mode", () => {
		const foreach = { node: "list", path: "items" }
		expect(DS.datastoreModeOptionDisabled(READ, "mode", foreach, "list")).toBe(true)
		expect(DS.datastoreModeOptionDisabled(READ, "mode", foreach, "key")).toBe(false)
		expect(DS.datastoreModeOptionDisabled(READ, "mode", null, "list")).toBe(false)
		expect(DS.datastoreModeOptionDisabled(READ, "key", foreach, "list")).toBe(false)
		expect(DS.datastoreModeOptionDisabled(WRITE, "mode", foreach, "list")).toBe(false)
	})
})

describe("the for-each wrapper's datapaths (SB-9D)", () => {
	const wrapper: PlaybookOutputField[] = [
		{ path: "count", type: "number" },
		{ path: "items", type: "list" },
		{ path: "runs", type: "list" },
		{ path: "not_sent", type: "number" },
		{ path: "item_cap", type: "object" }
	]
	const found: PlaybookOutputField[] = [{ path: "found", type: "boolean" }]
	const own = { outputs: found, output_fields: [] }

	it("offers runs, not_sent and item_cap for a looping datastore read or write", () => {
		for (const type of [READ, WRITE]) {
			const paths = blockDeclaredOutputs({ type, ...own }, { node: "l", path: "items" }, wrapper).map(l => l.path)
			expect(paths).toEqual(["count", "items", "runs", "not_sent", "item_cap"])
		}
	})

	it("leaves them out for another block, and a block not looping keeps its own table", () => {
		const paths = blockDeclaredOutputs({ type: "event_search", ...own }, { node: "l", path: "items" }, wrapper).map(l => l.path)
		expect(paths).toEqual(["count", "items"])
		expect(blockDeclaredOutputs({ type: READ, ...own }, null, wrapper).map(l => l.path)).toEqual(["found"])
	})
})

describe("validation codes and docs (SB-9D)", () => {
	it("treats the two list-length codes as cross-block, never the block's own two", () => {
		expect(CROSS_BLOCK_CODES.has("shuffle_datastore_foreach_too_many_items")).toBe(true)
		expect(CROSS_BLOCK_CODES.has("shuffle_datastore_foreach_items_capped")).toBe(true)
		expect(CROSS_BLOCK_CODES.has("shuffle_datastore_foreach_item_unused")).toBe(false)
		expect(CROSS_BLOCK_CODES.has("shuffle_datastore_list_in_foreach")).toBe(false)
	})

	it("states the real for-each rule in the docs pane", () => {
		const all = DS.DATASTORE_DOC_POINTS.join(" ")
		expect(all).not.toContain("each item writes that same key")
		expect(all).not.toContain("keep the key typed or an alert entity")
		expect(all).toContain("must read the current item")
		expect(all).toContain("at most 25 items")
		expect(all).toContain("listing a category never runs in one")
		const recipes = DS.DATASTORE_RECIPES.flatMap(r => r.steps).join(" ")
		expect(recipes).not.toMatch(/for-each|same key in every item/i)
	})
})
