/**
 * RB-2D: a Decision, Prompt, Join or Sub-playbook block never loops over a list. The builder refuses its loop controls
 * with the server's own text (validate.py LOGIC_IN_FOREACH, parsed from the backend source so the mirror can't drift),
 * keeps every other refusal as it was, and shows a saved playbook's `logic_in_foreach` issue as the server sent it.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import {
	CHANGE_NO_LOOP_TEXT,
	foreachRefusal,
	isLogicForeachType,
	isLoopedLogic,
	LOGIC_FOREACH_TYPES,
	LOGIC_IN_FOREACH_TEXT,
	RUNS_IN_FOREACH_TEXT,
	SHUFFLE_RUNS_TYPE
} from "../shuffleForeach"
import { OPEN_STATUSES } from "../subplaybookRuns"
import { parseServerIssues } from "../validationIssues"

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const VALIDATE_PY = readFileSync(join(BACKEND, "domain/validate.py"), "utf8").replace(/\r\n/g, "\n")
const EXECUTOR_PY = readFileSync(join(BACKEND, "services/executor.py"), "utf8").replace(/\r\n/g, "\n")

/** The right-hand side of `NAME = ...` (a parenthesised block up to its closing line, else the rest of the line). */
function rhs(src: string, name: string): string {
	const m = new RegExp(`^${name}(?:\\s*:[^=\\n]*)?\\s*=\\s*(.*)$`, "m").exec(src)
	if (!m) throw new Error(`${name} not found`)
	if (m[1].trim() !== "(") return m[1]
	const start = (m.index ?? 0) + m[0].length
	const end = src.indexOf("\n)", start)
	if (end < 0) throw new Error(`${name}: no closing parenthesis`)
	return src.substring(start, end)
}

/** Every Python double-quoted string literal in `text`, unescaped and joined (implicit concatenation). */
function pyString(text: string): string {
	const parts = [...text.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map(m => m[1].replace(/\\(.)/g, "$1"))
	if (!parts.length) throw new Error(`no string in ${text}`)
	return parts.join("")
}

/** The names in `NAME... = frozenset({...})`, sorted. */
function frozensetNames(src: string, name: string): string[] {
	const m = new RegExp(`^${name}(?:\\s*:[^=\\n]*)?\\s*=\\s*frozenset\\(\\{([^}]*)\\}\\)`, "m").exec(src)
	if (!m) throw new Error(`${name} not found`)
	return [...m[1].matchAll(/"([^"]*)"/g)].map(x => x[1]).sort()
}

describe("foreachRefusal: the logic blocks never loop (RB-2D)", () => {
	it("refuses a Decision, Prompt, Join and Sub-playbook block with the server's text, bindings or not", () => {
		expect(foreachRefusal("decision", "read")).toBe(LOGIC_IN_FOREACH_TEXT)
		expect(foreachRefusal("prompt", "prompt")).toBe(LOGIC_IN_FOREACH_TEXT)
		expect(foreachRefusal("join", "read")).toBe(LOGIC_IN_FOREACH_TEXT)
		expect(foreachRefusal("subplaybook", "read")).toBe(LOGIC_IN_FOREACH_TEXT)
		expect(foreachRefusal("decision", "read", { value: { node: "ev", path: "events" }, operator: "equals" })).toBe(LOGIC_IN_FOREACH_TEXT)
		expect(foreachRefusal("subplaybook", "read", { playbook_id: 3 })).toBe(LOGIC_IN_FOREACH_TEXT)
	})

	it("keeps every other block's answer: filter, format and a read block may loop, a change block keeps its own text", () => {
		expect(foreachRefusal("filter", "read")).toBeNull()
		expect(foreachRefusal("format", "read")).toBeNull()
		expect(foreachRefusal("virustotal_ioc", "read")).toBeNull()
		expect(foreachRefusal("velociraptor_quarantine", "change")).toBe(CHANGE_NO_LOOP_TEXT)
		expect(foreachRefusal(SHUFFLE_RUNS_TYPE, "read")).toBe(RUNS_IN_FOREACH_TEXT)
	})

	it("names the four types, and isLoopedLogic needs both the type and a for-each", () => {
		expect([...LOGIC_FOREACH_TYPES].sort()).toEqual(["decision", "join", "prompt", "subplaybook"])
		for (const t of LOGIC_FOREACH_TYPES) expect(isLogicForeachType(t)).toBe(true)
		expect(isLogicForeachType("filter")).toBe(false)
		expect(isLogicForeachType(null)).toBe(false)
		expect(isLoopedLogic({ type: "decision", foreach: { node: "ev", path: "events" } })).toBe(true)
		expect(isLoopedLogic({ type: "subplaybook", foreach: { node: "ev" } })).toBe(true)
		expect(isLoopedLogic({ type: "decision", foreach: null })).toBe(false)
		expect(isLoopedLogic({ type: "decision" })).toBe(false)
		expect(isLoopedLogic({ type: "filter", foreach: { node: "ev", path: "events" } })).toBe(false)
		expect(isLoopedLogic(undefined)).toBe(false)
		expect(isLoopedLogic(null)).toBe(false)
	})

	it("shows a saved playbook's logic_in_foreach issue with the server's text, unchanged", () => {
		const issues = parseServerIssues([{ code: "logic_in_foreach", message: LOGIC_IN_FOREACH_TEXT, severity: "error", node_id: "d", input: null }])
		expect(issues).toEqual([{ code: "logic_in_foreach", message: LOGIC_IN_FOREACH_TEXT, severity: "error", node_id: "d", input: null }])
	})
})

describe("the backend mirrors (RB-2D drift)", () => {
	it("keeps LOGIC_IN_FOREACH_TEXT equal to domain/validate.py LOGIC_IN_FOREACH, character for character", () => {
		expect(pyString(rhs(VALIDATE_PY, "LOGIC_IN_FOREACH"))).toBe(LOGIC_IN_FOREACH_TEXT)
	})

	it("keeps FIXED_MESSAGES mapping logic_in_foreach to that text", () => {
		expect(VALIDATE_PY).toMatch(/"logic_in_foreach":\s*LOGIC_IN_FOREACH,/)
	})

	it("keeps LOGIC_FOREACH_TYPES equal to domain/validate.py LOGIC_FOREACH_TYPES", () => {
		expect(frozensetNames(VALIDATE_PY, "LOGIC_FOREACH_TYPES")).toEqual([...LOGIC_FOREACH_TYPES].sort())
	})

	it("keeps OPEN_STATUSES equal to services/executor.py _OPEN_STATUSES (the Join's RB-1 wait)", () => {
		expect(frozensetNames(EXECUTOR_PY, "_OPEN_STATUSES")).toEqual([...OPEN_STATUSES].sort())
	})
})
