/**
 * CF-8: optional bindings with a default, the pure client copies of the backend's rules (optionalBindings.ts): the
 * fixed texts verbatim, the default's checks (validate.py `binding_default_problem`), the writers (off removes both
 * keys, so the saved JSON is the old graph's), the change-ancestor walk (executor.py `change_ancestors`), the switch's
 * state and the issue rows in the server's order.
 */
import type { OptionalEdge, OptionalNode } from "../optionalBindings"
import { describe, expect, it } from "vitest"
import {
	BINDING_DEFAULT_MAX,
	changeAncestors,
	codePoints,
	DEFAULT_USED_TEXT,
	defaultProblem,
	defaultText,
	OPTIONAL_HELP,
	OPTIONAL_KIND_CODE,
	OPTIONAL_TEXTS,
	optionalIssues,
	optionalKeys,
	optionalSwitchState,
	withDefault,
	withOptional
} from "../optionalBindings"

describe("the fixed texts", () => {
	it("are the server's FIXED_MESSAGES, verbatim", () => {
		expect(BINDING_DEFAULT_MAX).toBe(1000)
		expect(OPTIONAL_TEXTS).toEqual({
			optional_not_allowed_on_change: "A change action's inputs can't be optional: an endpoint action never runs on a default value.",
			default_without_optional: "A default value is set only on an optional binding (one that may read a block that didn't run).",
			invalid_optional_flag: "An optional binding's 'optional' setting must be true or false.",
			invalid_binding_default:
				"An optional binding's default must be plain single-line text of at most 1,000 characters with no control or formatting characters, a number, or true/false.",
			optional_foreach_list: "A for-each list can't be optional: bind it to a block that always runs.",
			optional_reaches_change:
				"This block feeds a change action (its data or its flow reaches one), so its inputs can't be optional: an endpoint action never runs on, or because of, a default value.",
			optional_meta_path:
				"block_status and block_error resolve for a block that ran or failed; a block that was skipped or decided still closes this reader, and 'optional' doesn't change that."
		})
		expect(OPTIONAL_HELP).toBe(
			"Uses the default when the block was skipped, denied, withdrawn or failed, or its approval expired; still waits while it is pending; never on a block that feeds a change action, and never after a Prompt that expired unanswered: that closes this block instead."
		)
		expect(DEFAULT_USED_TEXT).toBe("default used: the source block didn't run")
	})
})

describe("defaultProblem", () => {
	it("accepts null, a bool, a finite number and plain single-line text up to 1000 code points", () => {
		const emoji = "\u{1F600}".repeat(1000)
		expect(emoji.length).toBe(2000) // UTF-16 units: a native maxlength would refuse it
		expect(codePoints(emoji)).toBe(1000)
		for (const v of [null, undefined, true, false, 0, -1.5, "a b", "", "x".repeat(1000), emoji, "naïve café"]) expect(defaultProblem(v)).toBe(false)
	})

	it("refuses NaN, infinity, too long, control / format / separator / surrogate / filler characters, and objects", () => {
		const cp = (...points: number[]) => String.fromCodePoint(...points)
		const bad: unknown[] = [
			Number.NaN,
			Number.POSITIVE_INFINITY,
			"x".repeat(1001),
			`a${cp(0x0A)}b`,
			`a${cp(0x09)}b`,
			cp(0x07),
			`a${cp(0x200B)}b`,
			cp(0x2028),
			cp(0x2029),
			String.fromCharCode(0xD800),
			cp(0xE000),
			cp(0x3164),
			cp(0x2800),
			cp(0x034F),
			{},
			[]
		]
		for (const v of bad) expect(defaultProblem(v)).toBe(true)
		expect(defaultProblem("x".repeat(11), 10)).toBe(true)
	})
})

describe("the writers", () => {
	it("on then off gives back the original binding, byte for byte", () => {
		const ref = { node: "a", path: "text" }
		const on = withDefault(withOptional(ref, true), "n/a")
		expect(on).toEqual({ node: "a", path: "text", optional: true, default: "n/a" })
		expect(JSON.stringify(withOptional(on, false))).toBe(JSON.stringify(ref))
	})

	it("an empty default removes the key; any other text is kept untrimmed", () => {
		const on = withOptional({ node: "a", path: "" }, true)
		expect(withDefault(on, "  spaced  ").default).toBe("  spaced  ")
		expect("default" in withDefault({ ...on, default: "x" }, "")).toBe(false)
	})

	it("optionalKeys copies the keys verbatim (invalid ones too) and is {} for other bindings", () => {
		expect(optionalKeys({ node: "a", optional: "yes", default: { x: 1 } })).toEqual({ optional: "yes", default: { x: 1 } })
		expect(optionalKeys({ node: "a", path: "" })).toEqual({})
		for (const b of ["lit", { entity: "ip" }, { item: "x" }, null, [], { node: 3, optional: true }]) expect(optionalKeys(b)).toEqual({})
	})

	it("defaultText reads a string, a number and a bool; '' when unset", () => {
		expect(defaultText({ node: "a", optional: true, default: "x" })).toBe("x")
		expect(defaultText({ node: "a", optional: true, default: 42 })).toBe("42")
		expect(defaultText({ node: "a", optional: true, default: false })).toBe("false")
		expect(defaultText({ node: "a", optional: true })).toBe("")
		expect(defaultText("literal")).toBe("")
	})
})

function n(id: string, type = "format", bindings: Record<string, unknown> = {}, extra: Partial<OptionalNode["data"]> = {}): OptionalNode {
	return { id, data: { def: { type, risk: type === "velociraptor_command" ? "change" : "read" }, bindings, ...extra } }
}
const e = (source: string, target: string, branch?: string): OptionalEdge & { branch?: string } => ({ source, target, ...(branch ? { branch } : {}) })

describe("changeAncestors", () => {
	const cmd = n("cmd", "velociraptor_command")
	it("flags the reader through a binding, a for-each source and edges of every branch, through a Join", () => {
		expect(changeAncestors([n("r"), n("c", "velociraptor_command", { command: { node: "r", path: "" } })], [])).toEqual(new Set(["r"]))
		expect(changeAncestors([n("r"), n("c", "velociraptor_command", {}, { foreach: { node: "r", path: "items" } })], [])).toEqual(new Set(["r"]))
		for (const branch of [undefined, "true", "false", "failure"]) expect(changeAncestors([n("r"), cmd], [e("r", "cmd", branch)])).toEqual(new Set(["r"]))
		expect(changeAncestors([n("a"), n("j", "join"), cmd], [e("a", "j"), e("j", "cmd")])).toEqual(new Set(["a", "j"]))
	})

	it("leaves out blocks after the change, on a sibling branch, terminals, derived edges and self-references", () => {
		const nodes = [n("r"), cmd, n("after"), n("sib"), n("__start__")]
		const edges: OptionalEdge[] = [e("r", "cmd"), e("cmd", "after"), e("r", "sib"), e("__start__", "cmd"), { id: "derived:x", source: "sib", target: "cmd" }]
		expect(changeAncestors(nodes, edges)).toEqual(new Set(["r"]))
		expect(changeAncestors([n("c", "velociraptor_command", { command: { node: "c" } })], [e("c", "c")])).toEqual(new Set())
	})
})

const allowed = { name: "value1", kind: "entity", optional_allowed: true }

describe("optionalSwitchState", () => {
	it("is hidden for a change block, a choice, optional_allowed false or absent, and non block-output bindings", () => {
		const ref = { node: "a", path: "text" }
		expect(optionalSwitchState(n("c", "velociraptor_command", { value1: ref }), allowed, new Set()).show).toBe(false)
		expect(optionalSwitchState(n("f", "format", { value1: ref }), { ...allowed, kind: "select" }, new Set()).show).toBe(false)
		expect(optionalSwitchState(n("f", "format", { value1: ref }), { ...allowed, optional_allowed: false }, new Set()).show).toBe(false)
		expect(optionalSwitchState(n("f", "format", { value1: ref }), { name: "value1" }, new Set()).show).toBe(false)
		for (const b of [{ entity: "ip" }, { item: "" }, "literal"]) expect(optionalSwitchState(n("f", "format", { value1: b }), allowed, new Set()).show).toBe(false)
	})

	it("is shown and enabled for a block-output binding that feeds no change", () => {
		const s = optionalSwitchState(n("f", "format", { value1: { node: "a", path: "text" } }), allowed, new Set())
		expect(s).toEqual({ show: true, on: false, disabled: false, reason: "", stray: false, strayText: "" })
	})

	it("is disabled on block_status / block_error and on a reader that feeds a change, unless already on", () => {
		for (const path of ["block_status", "block_error", "block_status.x"]) {
			const s = optionalSwitchState(n("f", "format", { value1: { node: "a", path } }), allowed, new Set())
			expect(s).toMatchObject({ show: true, disabled: true, reason: OPTIONAL_TEXTS.optional_meta_path })
		}
		const feeding = new Set(["f"])
		expect(optionalSwitchState(n("f", "format", { value1: { node: "a", path: "" } }), allowed, feeding)).toMatchObject({
			disabled: true,
			reason: OPTIONAL_TEXTS.optional_reaches_change
		})
		const on = optionalSwitchState(n("f", "format", { value1: { node: "a", path: "", optional: true } }), allowed, feeding)
		expect(on).toMatchObject({ on: true, disabled: false, reason: OPTIONAL_TEXTS.optional_reaches_change })
	})

	it("calls stray a non-bool flag, a default without optional, and keys on a change block", () => {
		expect(optionalSwitchState(n("f", "format", { value1: { node: "a", optional: "yes" } }), allowed, new Set())).toMatchObject({
			stray: true,
			strayText: OPTIONAL_TEXTS.invalid_optional_flag
		})
		expect(optionalSwitchState(n("f", "format", { value1: { node: "a", default: "x" } }), allowed, new Set())).toMatchObject({
			stray: true,
			strayText: OPTIONAL_TEXTS.default_without_optional
		})
		expect(optionalSwitchState(n("c", "velociraptor_command", { value1: { node: "a", optional: true } }), allowed, new Set())).toMatchObject({
			show: false,
			stray: true,
			strayText: OPTIONAL_TEXTS.optional_not_allowed_on_change
		})
		expect(optionalSwitchState(n("f", "format", { value1: { node: "a", optional: true, default: "ok" } }), allowed, new Set()).stray).toBe(false)
		expect(optionalSwitchState(n("f", "format", { value1: { node: "a", optional: false } }), allowed, new Set()).stray).toBe(false)
	})
})

describe("optionalIssues", () => {
	it("produces each kind in the server's order, with its input", () => {
		const node = n("f", "format", { value1: { node: "a", optional: "yes", default: "a\tb" } })
		expect(optionalIssues(node, new Set())).toEqual([
			{ kind: "invalid-optional-flag", input: "value1" },
			{ kind: "invalid-binding-default", input: "value1" },
			{ kind: "default-without-optional", input: "value1" }
		])
		const change = n("c", "velociraptor_command", { command: { node: "a", optional: true, default: "x" } })
		expect(optionalIssues(change, new Set())).toEqual([{ kind: "optional-on-change", input: "command" }])
		const reach = n("f", "format", { value1: { node: "a", path: "text", optional: true }, value2: { node: "a", path: "block_status", optional: true } })
		expect(optionalIssues(reach, new Set(["f"]))).toEqual([{ kind: "optional-reaches-change", input: "value1" }])
		// a for-each list's keys are the server's alone to judge (the canvas drops them on load): no client row
		const fe = n("f", "format", {}, { foreach: { node: "a", path: "items", optional: true } })
		expect(optionalIssues(fe, new Set())).toEqual([])
		expect(Object.keys(OPTIONAL_KIND_CODE)).not.toContain("optional-foreach")
		for (const kind of Object.keys(OPTIONAL_KIND_CODE)) expect(Object.keys(OPTIONAL_TEXTS)).toContain(OPTIONAL_KIND_CODE[kind as keyof typeof OPTIONAL_KIND_CODE])
	})

	it("gives nothing for a valid optional binding, a meta path, items and ordinary bindings", () => {
		const ok = n("f", "format", {
			value1: { node: "a", path: "text", optional: true, default: "A did not run" },
			value2: { node: "a", path: "block_status", optional: true },
			value3: { item: "x", optional: true },
			value4: { node: "a", path: "" }
		})
		expect(optionalIssues(ok, new Set())).toEqual([])
		expect(optionalIssues(n("f", "format", {}, { foreach: { node: "a", path: "items", optional: false } }), new Set())).toEqual([])
	})

	it("judges a default against the max it is given (the catalogue's binding_default_max)", () => {
		const node = n("f", "format", { value1: { node: "a", path: "text", optional: true, default: "z".repeat(51) } })
		expect(optionalIssues(node, new Set())).toEqual([])
		expect(optionalIssues(node, new Set(), 50)).toEqual([{ kind: "invalid-binding-default", input: "value1" }])
	})
})
