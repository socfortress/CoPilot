/**
 * PB-11 drift pins: the client's copies of the server's rules, read from backend/app/playbooks/domain/validate.py.
 * - LITERAL_OR_ENTITY_INPUTS (a Prompt's question and options, a datastore category) and CHANGE_TARGET_INPUTS (a change
 *   action's host and IP) close "Block output" and "Current item" (sourceRules.ts);
 * - `_NODEREF_PATH`, the path grammar, decides what the datapath picker may store (datapaths.ts ADDRESSABLE_PATH);
 * - the `data_cycle` text (edgeRouting.ts DATA_CYCLE_TEXT), whose term a refused drawn edge repeats (DATA_CYCLE_DRAW_TEXT).
 * A change to any of these on one side fails here until the other side follows.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { ADDRESSABLE_KEY, ADDRESSABLE_PATH } from "../datapaths"
import { DATA_CYCLE_DRAW_TEXT, DATA_CYCLE_TEXT } from "../edgeRouting"
import { CHANGE_TARGET_INPUTS, closedSourceHint, PROMPT_LITERAL_INPUTS } from "../sourceRules"

const VALIDATE = readFileSync(join(__dirname, "../../../../../backend/app/playbooks/domain/validate.py"), "utf-8")

/** The body of validate.py's LITERAL_OR_ENTITY_INPUTS frozenset (up to its closing parenthesis at column 0). */
function literalOrEntitySource(): string {
	const m = VALIDATE.match(/^LITERAL_OR_ENTITY_INPUTS: .*= frozenset\(([\s\S]*?)^\)/m)
	expect(m).not.toBeNull()
	return m?.[1] ?? ""
}

describe("the closed-source rules match validate.py (PB-11)", () => {
	it("the literal-or-entity set (LITERAL_OR_ENTITY_INPUTS): a Prompt's question and options, a quarantine's reason, and every datastore block's category", () => {
		const src = literalOrEntitySource()
		const prompt = [...src.matchAll(/\("prompt", "(\w+)"\)/g)].map(m => m[1])
		expect(prompt.sort()).toEqual([...PROMPT_LITERAL_INPUTS].sort())
		expect(src).toContain('(t, "category") for t in SHUFFLE_DATASTORE_TYPES')
		// the client closes the same inputs
		for (const name of PROMPT_LITERAL_INPUTS) expect(closedSourceHint("prompt", "prompt", name)).not.toBeNull()
		for (const t of ["shuffle_datastore_read", "shuffle_datastore_write", "shuffle_datastore_delete"])
			expect(closedSourceHint(t, "write", "category"), t).not.toBeNull()
		// and only those: nothing else in the set
		const pairs = [...src.matchAll(/\("(\w+)", "(\w+)"\)/g)].map(m => m[1])
		expect(new Set(pairs)).toEqual(new Set(["prompt", "velociraptor_quarantine"]))
		expect(src).toContain('("velociraptor_quarantine", "reason")')
		expect(closedSourceHint("velociraptor_quarantine", "change", "reason")).not.toBeNull()
	})

	it("the change targets (CHANGE_TARGET_INPUTS): a change action's host and IP", () => {
		const line = VALIDATE.split("\n").find(l => l.startsWith("CHANGE_TARGET_INPUTS"))
		expect(line).toBeDefined()
		const names = [...(line ?? "").matchAll(/"(\w+)"/g)].map(m => m[1])
		expect(names.sort()).toEqual([...CHANGE_TARGET_INPUTS].sort())
		// applied to a change block only (validate.py: `if is_change and name in CHANGE_TARGET_INPUTS`)
		expect(VALIDATE).toContain("if is_change and name in CHANGE_TARGET_INPUTS and isinstance(binding, (NodeRef, ItemRef)):")
		for (const name of CHANGE_TARGET_INPUTS) {
			expect(closedSourceHint("quarantine", "change", name)).not.toBeNull()
			expect(closedSourceHint("agent_info", "read", name)).toBeNull()
		}
	})
})

describe("the datapath grammar matches validate.py _NODEREF_PATH (PB-11)", () => {
	it("is the same pattern, and accepts and refuses the same paths", () => {
		const m = VALIDATE.match(/_NODEREF_PATH = re\.compile\(r"([^"]+)"\)/)
		expect(m?.[1]).toBe("^[A-Za-z0-9_.-]*$")
		const server = new RegExp(m?.[1] ?? "")
		const samples = [
			"",
			"last_analysis_stats.malicious",
			"hits.0.ip",
			"a-b_c.D9",
			"results[0].ip",
			"rows.0.Process Name",
			"hits.0.@timestamp",
			"a:b",
			"x/y",
			"é",
			"a*b",
			"tab\there",
			"new\nline"
		]
		for (const s of samples) expect(ADDRESSABLE_PATH.test(s), s).toBe(server.test(s))
		// a key is the grammar without the "." (a key with one can't be reached), never empty
		for (const k of ["ip", "Process_Name", "a-b", "0"]) expect(ADDRESSABLE_KEY.test(k), k).toBe(true)
		for (const k of ["", "a.b", "@timestamp", "Process Name", "a:b", "[0]"]) expect(ADDRESSABLE_KEY.test(k), k).toBe(false)
	})
})

describe("the data-cycle text is the server's (PB-11)", () => {
	it("matches validate.py's data_cycle message", () => {
		const m = VALIDATE.match(/"data_cycle": "([^"]+)"/)
		expect(m?.[1]).toBe(DATA_CYCLE_TEXT)
	})
	it("a refused drawn edge uses the server's term for it", () => {
		const term = DATA_CYCLE_TEXT.replace(/^This block is part of a /, "").replace(/\.$/, "")
		expect(term).toBe("circular chain of block references")
		expect(DATA_CYCLE_DRAW_TEXT).toContain(term)
	})
})
