/**
 * DE-7: the sentences read operators and choices by their labels, from the backend's option_labels when it sends them,
 * else labels.ts FALLBACK_OPTION_LABELS. The fallback must say exactly what the backend says: this reads backend
 * nodes.py (DECISION_OPS, DECISION_OP_LABELS, STATUS_LABELS and every "id": "label" pair of OPTION_LABELS, the
 * generated Shuffle "Recent runs" line aside) and fails on any drift.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { UNARY_OPERATORS } from "../blockSentence"
import { FALLBACK_OPTION_LABELS } from "../labels"

const NODES_PY = readFileSync(join(__dirname, "../../../../../backend/app/playbooks/domain/nodes.py"), "utf8").replace(/\r\n/g, "\n")

/** The text of a top-level `NAME... = {` literal, up to its closing brace at the start of a line (or on the same line). */
function block(name: string): string {
	const start = NODES_PY.search(new RegExp(`^${name}\\b[^=\\n]*=\\s*\\{`, "m"))
	expect(start, `${name} in nodes.py`).toBeGreaterThanOrEqual(0)
	const rest = NODES_PY.substring(start)
	const firstLine = rest.split("\n")[0]
	if (firstLine.trimEnd().endsWith("}")) return firstLine
	const end = rest.search(/^\}/m)
	expect(end, `${name} closes`).toBeGreaterThan(0)
	return rest.substring(0, end + 1) // rb-allow-slice: a test reading backend source
}

function pairs(text: string): [string, string][] {
	return [...text.matchAll(/"([^"\n]+)":\s*"([^"\n]*)"/g)].map(m => [m[1], m[2]])
}

describe("de-7 the fallback option labels follow backend nodes.py", () => {
	it("the DECISION_OP_LABELS pairs match the fallback, key for key", () => {
		const ops = pairs(block("DECISION_OP_LABELS"))
		expect(ops.length).toBe(8)
		for (const [k, v] of ops) expect(FALLBACK_OPTION_LABELS[k], k).toBe(v)
	})

	it("the DECISION_OPS list is exactly the labelled operators, and the unary ones are among them", () => {
		const line = NODES_PY.match(/^DECISION_OPS\s*=\s*\[([^\]]*)\]/m)
		expect(line).not.toBeNull()
		const ops = [...(line?.[1] ?? "").matchAll(/"([^"]+)"/g)].map(m => m[1])
		expect(ops).toEqual(pairs(block("DECISION_OP_LABELS")).map(([k]) => k))
		for (const u of UNARY_OPERATORS) expect(ops).toContain(u)
	})

	it("the STATUS_LABELS pairs match the fallback", () => {
		const status = pairs(block("STATUS_LABELS"))
		expect(status.map(([k]) => k)).toEqual(["OPEN", "IN_PROGRESS", "CLOSED"])
		for (const [k, v] of status) expect(FALLBACK_OPTION_LABELS[k], k).toBe(v)
	})

	it("every id: label pair of OPTION_LABELS matches the fallback (the format mode included)", () => {
		const text = block("OPTION_LABELS")
			.split("\n")
			.filter(l => !l.includes("SHUFFLE_RUNS_TYPE"))
			.join("\n")
		const all = pairs(text)
		expect(all.length).toBeGreaterThan(30)
		for (const [k, v] of all) expect(FALLBACK_OPTION_LABELS[k], k).toBe(v)
		expect(all).toContainEqual(["text", "Text"])
		expect(all).toContainEqual(["json", "JSON (values stay inside their strings)"])
	})
})
