/**
 * RB-29D: reading a stored result's size cut (`result_cut`, RB-29) without trusting its shape: the note (the server's,
 * else the mirrored fixed one), the limit in human units, how many values were shortened, a for-each's `items` cut, and
 * the items each cut to their own limit. Pure; nothing is cut further.
 */
import { describe, expect, it } from "vitest"
import {
	byteLimitText,
	itemsCutOf,
	listCutFor,
	listCutText,
	noteSentence,
	RESULT_CUT_NOTE,
	resultCutDetails,
	resultCutLine,
	resultCutOf
} from "../resultShape"
import { BACKEND_RESULT_UNSTORABLE_NOTE } from "./fixtures/backendTexts"

const MB2 = 2 * 1024 * 1024
const KB64 = 64 * 1024

describe("byteLimitText", () => {
	it("writes a limit in binary units, as the builder's other limits read", () => {
		expect(byteLimitText(MB2)).toBe("2 MB")
		expect(byteLimitText(KB64)).toBe("64 KB")
		expect(byteLimitText(1500)).toBe("1,500 bytes")
		expect(byteLimitText(1)).toBe("1 byte")
	})
})

describe("resultCutOf", () => {
	it("reads a valid marker", () => {
		expect(resultCutOf({ result_cut: { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 2 } })).toEqual({
			note: RESULT_CUT_NOTE,
			limitBytes: MB2,
			limitText: "2 MB",
			shortened: 2,
			list: null
		})
	})

	it("falls back to the fixed note for a missing or blank one, and keeps the server's other note as sent", () => {
		expect(resultCutOf({ result_cut: { limit_bytes: MB2 } })?.note).toBe(RESULT_CUT_NOTE)
		expect(resultCutOf({ result_cut: { note: "   ", limit_bytes: MB2 } })?.note).toBe(RESULT_CUT_NOTE)
		expect(resultCutOf({ result_cut: { note: BACKEND_RESULT_UNSTORABLE_NOTE, limit_bytes: MB2, shortened: 4 } })?.note).toBe(
			BACKEND_RESULT_UNSTORABLE_NOTE
		)
	})

	it("gives no limit for a bad, negative, zero or boolean limit_bytes, and no count for a bad shortened", () => {
		for (const bad of ["2097152", -1, 0, true, 1.5, null, Number.NaN]) {
			const c = resultCutOf({ result_cut: { note: RESULT_CUT_NOTE, limit_bytes: bad, shortened: "x" } })
			expect(c?.limitBytes).toBeNull()
			expect(c?.limitText).toBe("")
			expect(c?.shortened).toBeNull()
		}
	})

	it("is null for a non-record or a missing marker", () => {
		for (const d of [null, undefined, 3, "x", [], [{ result_cut: {} }], {}, { result_cut: "cut" }, { result_cut: [1] }]) {
			expect(resultCutOf(d)).toBeNull()
		}
	})

	it("names a for-each's items cut only when kept is below of", () => {
		const base = { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1 }
		expect(resultCutOf({ result_cut: { ...base, field: "items", kept: 37, of: 200 } })?.list).toEqual({ field: "items", kept: 37, of: 200 })
		expect(resultCutOf({ result_cut: { ...base, field: "items", kept: 0, of: 200 } })?.list).toEqual({ field: "items", kept: 0, of: 200 })
		expect(resultCutOf({ result_cut: { ...base, field: "items", kept: 200, of: 200 } })?.list).toBeNull()
		expect(resultCutOf({ result_cut: { ...base, field: "", kept: 1, of: 2 } })?.list).toBeNull()
		expect(resultCutOf({ result_cut: { ...base, field: "items", kept: "1", of: 2 } })?.list).toBeNull()
	})
})

describe("listCutFor / listCutText", () => {
	const cut = resultCutOf({ result_cut: { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1, field: "items", kept: 37, of: 200 } })

	it("matches only the top-level path of the list it names", () => {
		expect(listCutFor(cut, ["items"])).toEqual({ field: "items", kept: 37, of: 200 })
		expect(listCutFor(cut, ["results"])).toBeNull()
		expect(listCutFor(cut, ["a", "items"])).toBeNull()
		expect(listCutFor(cut, [])).toBeNull()
		expect(listCutFor(null, ["items"])).toBeNull()
	})

	it("says how many of the list were kept within the limit", () => {
		expect(listCutText({ field: "items", kept: 37, of: 200 }, "2 MB")).toBe("37 of 200 items kept within the stored result's 2 MB size limit")
		expect(listCutText({ field: "items", kept: 1200, of: 2000 }, "")).toBe("1,200 of 2,000 items kept within the stored result's size limit")
	})
})

describe("itemsCutOf", () => {
	function forEach(items: unknown[]) {
		return { items, results: items.map(() => ({ status: "ok" })), count: items.length }
	}
	const cutItem = { stdout: "x", result_cut: { note: RESULT_CUT_NOTE, limit_bytes: KB64, shortened: 1 } }

	it("counts a for-each's items that each carry their own cut", () => {
		expect(itemsCutOf(forEach([cutItem, { stdout: "y" }, cutItem, "plain"]))).toEqual({ count: 2, total: 4, limitText: "64 KB" })
	})

	it("is null when no item was cut, or the data isn't for-each shaped", () => {
		expect(itemsCutOf(forEach([{ a: 1 }]))).toBeNull()
		expect(itemsCutOf({ items: [cutItem] })).toBeNull()
		expect(itemsCutOf(null)).toBeNull()
	})
})

describe("resultCutDetails / resultCutLine", () => {
	it("is empty when nothing was cut", () => {
		expect(resultCutDetails({ events: [1, 2] })).toEqual([])
		expect(resultCutLine({ events: [1, 2] })).toBe("")
		expect(resultCutLine(undefined)).toBe("")
	})

	it("lists the limit, how much, and the list for a cut result", () => {
		const data = { items: [], results: [], count: 200, result_cut: { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 2, field: "items", kept: 37, of: 200 } }
		expect(resultCutDetails(data)).toEqual([
			"The limit is 2 MB",
			"1 value shortened or left out",
			"37 of 200 items kept within the stored result's 2 MB size limit"
		])
		expect(resultCutLine(data)).toBe(`${RESULT_CUT_NOTE} (2 MB limit).`)
	})

	it("says a for-each's items were each cut to their own limit", () => {
		const cutItem = { result_cut: { note: RESULT_CUT_NOTE, limit_bytes: KB64, shortened: 1 } }
		const data = { items: [cutItem, cutItem, { ok: 1 }], results: [{}, {}, {}], count: 3 }
		expect(resultCutDetails(data)).toEqual(["2 of 3 items were each cut to their 64 KB size limit"])
		expect(resultCutLine(data)).toBe("2 of 3 items were each cut to their 64 KB size limit.")
	})

	it("one value shortened reads in the singular", () => {
		expect(resultCutDetails({ result_cut: { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1 } })).toContain("1 value shortened or left out")
	})
})

describe("the shortened count and the note's sentence (RB-29D review)", () => {
	it("a for-each whose only cut was its items counts no extra value: the list has its own sentence", () => {
		const data = { items: [], results: [], count: 200, result_cut: { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1, field: "items", kept: 37, of: 200 } }
		expect(resultCutDetails(data)).toEqual(["The limit is 2 MB", "37 of 200 items kept within the stored result's 2 MB size limit"])
	})

	it("a single result with a D21 note may count its list: the count says values or lists", () => {
		const data = { events: [], truncated: { field: "events", kept: 37, total: 412 }, result_cut: { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1 } }
		expect(resultCutDetails(data)).toEqual(["The limit is 2 MB", "1 value or list shortened or left out"])
	})

	it("a count of 0 says nothing about values", () => {
		expect(resultCutDetails({ result_cut: { note: RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 0 } })).toEqual(["The limit is 2 MB"])
	})

	it("noteSentence adds a full stop only when the note has none", () => {
		expect(noteSentence(RESULT_CUT_NOTE)).toBe(`${RESULT_CUT_NOTE}.`)
		expect(noteSentence("Cut here.  ")).toBe("Cut here.")
		expect(noteSentence("Cut?")).toBe("Cut?")
	})
})
