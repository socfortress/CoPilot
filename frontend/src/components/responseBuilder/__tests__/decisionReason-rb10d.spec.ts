/**
 * RB-10D: the Deny / Withdraw reason's local check mirrors backend domain/decision_reason.py clean_decision_reason (the
 * same order, limits and fixed texts, pinned against the .py), and a decided block's reason is read only from a denied or
 * withdrawn row.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { checkDecisionReason, DECISION_REASON_MAX, decisionReasonOf, REASON_HIDDEN_CHARS, REASON_TOO_LONG } from "../decisionReason"

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const REASON_PY = readFileSync(join(BACKEND, "domain/decision_reason.py"), "utf8").replace(/\r\n/g, "\n")
/** A character by its code point (kept out of the source as a literal: some are invisible or end a line). */
const ch = (code: number) => String.fromCharCode(code)

describe("checkDecisionReason (RB-10D)", () => {
	it("reads an empty or blank reason as none", () => {
		expect(checkDecisionReason("", 500)).toEqual({ ok: true, reason: null, count: 0 })
		expect(checkDecisionReason("   \n ", 500)).toEqual({ ok: true, reason: null, count: 0 })
	})

	it("folds CRLF and a lone CR, keeps tabs and new lines inside, and trims", () => {
		expect(checkDecisionReason("  false positive\r\nsee ticket\r12\tok  ", 500)).toEqual({
			ok: true,
			reason: "false positive\nsee ticket\n12\tok",
			count: 31
		})
	})

	it("refuses control, format, surrogate, line and paragraph separator characters, an edge one too (before the trim)", () => {
		for (const bad of [`a${ch(0x200B)}b`, `a${ch(0x202E)}b`, `reason${ch(0x2028)}`, `${ch(0x2029)}reason`, `x${ch(0x1F)}`, `x${ch(0xD800)}y`, `${ch(0xFEFF)}x`, `a${ch(0x85)}b`]) {
			const r = checkDecisionReason(bad, 500)
			expect(r.ok, JSON.stringify(bad)).toBe(false)
			if (!r.ok) expect(r.message).toBe(REASON_HIDDEN_CHARS)
		}
	})

	it("counts code points: 500 astral characters fit (1000 UTF-16 units), 501 do not", () => {
		const fits = "\u{1F600}".repeat(500)
		expect(fits.length).toBe(1000)
		const ok = checkDecisionReason(fits, 500)
		expect(ok).toMatchObject({ ok: true, count: 500 })
		const over = checkDecisionReason(`${fits}x`, 500)
		expect(over).toEqual({ ok: false, message: REASON_TOO_LONG(500), count: 501 })
		expect(checkDecisionReason("abc", 3)).toMatchObject({ ok: true, reason: "abc" })
		expect(checkDecisionReason("abcd", 3)).toMatchObject({ ok: false, message: "A reason is at most 3 characters" })
	})

	it("refuses a raw value over four times the limit unscanned, even when its trimmed text would fit", () => {
		const raw = `x${" ".repeat(2000)}`
		expect([...raw].length).toBe(2001)
		const r = checkDecisionReason(raw, 500)
		expect(r).toMatchObject({ ok: false, message: REASON_TOO_LONG(500) })
		// the raw cap comes first: a hidden character in it is not what is reported
		expect(checkDecisionReason(`${ch(0x202E)}${" ".repeat(2000)}`, 500)).toMatchObject({ ok: false, message: REASON_TOO_LONG(500) })
		expect(checkDecisionReason(`x${" ".repeat(1999)}`, 500)).toMatchObject({ ok: true, reason: "x" })
	})

	it("falls back to DECISION_REASON_MAX for a limit that isn't a positive whole number", () => {
		expect(checkDecisionReason("a".repeat(501), 0)).toMatchObject({ ok: false, message: REASON_TOO_LONG(DECISION_REASON_MAX) })
		expect(checkDecisionReason("a".repeat(500), Number.NaN)).toMatchObject({ ok: true })
	})
})

describe("decisionReasonOf (RB-10D)", () => {
	it("is the trimmed error of a denied or withdrawn row only", () => {
		expect(decisionReasonOf({ status: "denied", error: "  FP: test host " })).toBe("FP: test host")
		expect(decisionReasonOf({ status: "withdrawn", error: "wrong host" })).toBe("wrong host")
		expect(decisionReasonOf({ status: "withdrawn", error: null })).toBeNull()
		expect(decisionReasonOf({ status: "denied", error: "   " })).toBeNull()
		expect(decisionReasonOf({ status: "error", error: "boom" })).toBeNull()
		expect(decisionReasonOf({ status: "expired", error: "x" })).toBeNull()
		expect(decisionReasonOf(null)).toBeNull()
	})
})

describe("decision_reason.py drift (RB-10D)", () => {
	it("keeps the limit, the raw cap and the fixed texts equal to the backend", () => {
		expect(Number(/^DECISION_REASON_MAX\s*=\s*(\d+)/m.exec(REASON_PY)?.[1])).toBe(DECISION_REASON_MAX)
		expect(/^_RAW_CAP = (\S[^\n]*)$/m.exec(REASON_PY)?.[1].trim()).toBe("4 * DECISION_REASON_MAX")
		const tooLong = /^REASON_TOO_LONG = f"([^"]*)"$/m.exec(REASON_PY)?.[1]
		expect(tooLong?.replace("{DECISION_REASON_MAX}", String(DECISION_REASON_MAX))).toBe(REASON_TOO_LONG(DECISION_REASON_MAX))
		const hidden = /^REASON_HIDDEN_CHARS\s*=\s*\(\s*"(.*)"\s*\)/m.exec(REASON_PY)?.[1]
		expect(hidden).toBe(REASON_HIDDEN_CHARS)
	})

	it("refuses the same categories, allowing only tab and newline", () => {
		const cats = /^_REFUSED_CATEGORIES\s*=\s*frozenset\(\{([^}]*)\}\)/m.exec(REASON_PY)?.[1] ?? ""
		expect([...cats.matchAll(/"(\w+)"/g)].map(m => m[1]).sort()).toEqual(["Cc", "Cf", "Cs", "Zl", "Zp"])
		const allowed = /^_ALLOWED_CONTROLS\s*=\s*frozenset\(\{([^}]*)\}\)/m.exec(REASON_PY)?.[1] ?? ""
		expect(allowed.replace(/\s/g, "")).toBe(String.raw`"\t","\n"`)
		// one representative of each category is refused here, a tab and a newline are not
		for (const code of [0x07, 0x200D, 0xDC00, 0x2028, 0x2029]) expect(checkDecisionReason(`a${ch(code)}b`, 500).ok).toBe(false)
		expect(checkDecisionReason("a\tb\nc", 500).ok).toBe(true)
	})
})
