/**
 * resultShape (D06): every list of records becomes a full table (every row, the union of every
 * row's keys), nested values never read as "{...}", search finds values deep in the tree, and
 * datapaths are what the engine follows. Also the cases D01 pinned for the old result card, ported here.
 */
import type { TableRow } from "../resultShape"
import { describe, expect, it } from "vitest"
import {
	ancestorKeys,
	BY_INDEX,
	cellText,
	cellValue,
	columnsButtonLabel,
	countLabel,
	datapathOf,
	discoverPaths,
	filterRows,
	formatCount,
	hiddenCount,
	isForEachShape,
	isReachable,
	keyText,
	listFields,
	listNoteText,
	noteForPath,
	pageToInclude,
	pathKey,
	pretty,
	qualifiedDatapath,
	queryMatcher,
	reportedTotal,
	sameResult,
	searchMatches,
	sortRows,
	tableCaption,
	tableModel,
	truncationNote,
	truncationText,
	typeOf,
	valueAt
} from "../resultShape"
import { bigResult, EVENT_COUNT, RLO } from "./fixtures/bigResult"
import { alertCommentResult, velociraptorCommandResult } from "./fixtures/truncation"

const STAND_IN = /\{\.\.\.\}|\{…\}|\[object Object\]/

function records(n: number, keys: number) {
	return Array.from({ length: n }, (_, i) => Object.fromEntries(Array.from({ length: keys }, (_, k) => [`col${k}`, `r${i}c${k}`])))
}

function modelOf(data: unknown, name: string) {
	const f = listFields(data).find(x => x.label === name)
	if (!f) throw new Error(`no list ${name}`)
	return tableModel(valueAt(data, f.parts))
}

function texts(rows: TableRow[], col: string) {
	return rows.map(r => cellText(cellValue(r, col)))
}

describe("listFields", () => {
	it("lists events (1,284) first, then meta.hits and a.b.x; never depth 3, scalar lists or lists inside items", () => {
		const data = bigResult()
		const fields = listFields(data)
		expect(fields.map(f => f.label)).toEqual(["events", "meta.hits", "a.b.x"])
		expect(fields[0]).toMatchObject({ count: EVENT_COUNT, depth: 0, key: pathKey(["events"]) })
		expect(fields[1].depth).toBe(1)
		expect(fields[2].depth).toBe(2)
		expect(fields.some(f => f.label.includes("tags"))).toBe(false)
		expect(fields.some(f => f.label === "a.b.c.x")).toBe(false)
	})

	it("reads a root list as '(output)' and counts a mixed list in full", () => {
		expect(listFields([{ a: 1 }, "x", null])).toEqual([{ parts: [], key: "[]", label: "(output)", count: 3, depth: 0 }])
		expect(listFields({ mixed: [1, { a: 1 }, "z"] })[0].count).toBe(3)
	})

	it("puts preferred names first, then document order", () => {
		const fields = listFields({ hosts: [{ a: 1 }], results: [{ b: 1 }], events: [{ c: 1 }] })
		expect(fields.map(f => f.label)).toEqual(["events", "results", "hosts"])
	})

	it("finds no list in null, a scalar list, a list of numbers or an empty list", () => {
		expect(listFields(null)).toEqual([])
		expect(listFields([1, 2])).toEqual([])
		expect(listFields({ items: [1, 2, 3] })).toEqual([])
		expect(listFields({ events: [] })).toEqual([])
	})
})

describe("tableModel", () => {
	it("1,284 rows: every row, every key (the last row's own key last), captioned from the model", () => {
		const m = modelOf(bigResult(), "events")
		expect(m.columns).toHaveLength(24)
		expect(m.columns[m.columns.length - 1]).toBe("zz_last")
		expect(m.rows).toHaveLength(EVENT_COUNT)
		expect(m.rows[m.rows.length - 1].i).toBe(EVENT_COUNT - 1)
		expect(cellText(cellValue(m.rows[EVENT_COUNT - 1], "zz_last"))).toBe("the last key")
		// 23 keys per event, plus zz_last on the last one: the caption counts the union.
		expect(tableCaption(m.rows.length, m.rows.length, m.columns.length, m.columns.length)).toBe("1,284 rows · 24 columns")
	})

	it("keeps all 13 rows and 6 columns (past the old 12 x 5 cap)", () => {
		const m = tableModel(records(13, 6))
		expect(m.rows).toHaveLength(13)
		expect(m.columns).toEqual(["col0", "col1", "col2", "col3", "col4", "col5"])
		expect(cellValue(m.rows[12], "col5")).toBe("r12c5")
	})

	it("keeps 30 records with 8 keys, the union of heterogeneous keys, and nested values in full", () => {
		const list = records(30, 8).map((r, i) => (i === 29 ? { ...r, extra: { deep: [1, 2, { x: "y" }] }, tags: ["a", "b", "c"] } : r))
		const m = tableModel(list)
		expect(m.rows).toHaveLength(30)
		expect(m.columns).toHaveLength(10)
		expect(m.columns.slice(-2)).toEqual(["extra", "tags"])
		expect(cellText(cellValue(m.rows[29], "extra"))).toBe("{\"deep\":[1,2,{\"x\":\"y\"}]}")
		expect(cellText(cellValue(m.rows[29], "tags"))).toBe("[\"a\",\"b\",\"c\"]")
		expect(cellText(cellValue(m.rows[0], "extra"))).toBe("")
		for (const row of m.rows) {
			for (const c of m.columns) expect(cellText(cellValue(row, c))).not.toMatch(STAND_IN)
		}
	})

	it("never shows a nested value of the big result as a stand-in", () => {
		const m = modelOf(bigResult(), "events")
		for (const c of ["process", "tags"]) {
			for (const row of m.rows) expect(cellText(cellValue(row, c))).not.toMatch(STAND_IN)
		}
		expect(cellText(cellValue(m.rows[1000], "process"))).toContain("needle.exe")
	})

	it("treats prototype-named keys as plain data", () => {
		const m = tableModel([JSON.parse("{\"constructor\":\"c\",\"toString\":\"t\",\"__proto__\":{\"x\":1}}"), { other: 1 }])
		expect(m.columns).toEqual(["constructor", "toString", "__proto__", "other"])
		expect(cellValue(m.rows[0], "constructor")).toBe("c")
		expect(cellValue(m.rows[0], "toString")).toBe("t")
		expect(cellValue(m.rows[0], "__proto__")).toEqual({ x: 1 })
		expect(cellValue(m.rows[1], "__proto__")).toBeUndefined()
		expect(cellValue(m.rows[1], "constructor")).toBeUndefined()
	})

	it("keeps items that are not records, in their own column", () => {
		const m = tableModel([{ a: 1 }, "x", null])
		expect(m.rows).toHaveLength(3)
		expect(m.itemColumn).toBe(true)
		expect(cellValue(m.rows[1], null)).toBe("x")
		expect(cellValue(m.rows[0], null)).toBeUndefined()
		expect(cellText(cellValue(m.rows[2], null))).toBe("null")
	})

	it("is empty for something that is not a list", () => {
		expect(tableModel(null)).toEqual({ columns: [], rows: [], itemColumn: false })
	})
})

describe("captions", () => {
	it("counts rows and columns, filtered and singular", () => {
		expect(tableCaption(37, EVENT_COUNT, 12, 23)).toBe("37 of 1,284 rows · 12 of 23 columns")
		expect(tableCaption(1, 1, 1, 1)).toBe("1 row · 1 column")
		expect(tableCaption(0, 5, 2, 2)).toBe("0 of 5 rows · 2 columns")
		expect(columnsButtonLabel(23, 23)).toBe("Columns (23)")
		expect(columnsButtonLabel(12, 23)).toBe("Columns (12 of 23)")
		expect(formatCount(1284)).toBe("1,284")
	})

	it("reports the block's own total when the list holds fewer items", () => {
		const data = bigResult()
		expect(reportedTotal(data, listFields(data)[0])).toEqual({ key: "total", value: 3000 })
		expect(reportedTotal({ count: 2, hosts: [{ a: 1 }, { a: 2 }] }, listFields({ count: 2, hosts: [{ a: 1 }, { a: 2 }] })[0])).toBeNull()
		expect(reportedTotal([{ a: 1 }], { parts: [], count: 1 })).toBeNull()
	})
})

describe("sortRows and filterRows", () => {
	const m = tableModel([{ v: 10 }, { v: 2 }, { v: null }, { w: 1 }, { v: "" }, { v: 2 }, { v: 33 }])

	it("sorts numbers numerically, blanks last both ways, stable on ties", () => {
		expect(sortRows(m.rows, "v", "ascend").map(r => r.i)).toEqual([1, 5, 0, 6, 2, 3, 4])
		expect(sortRows(m.rows, "v", "descend").map(r => r.i)).toEqual([6, 0, 1, 5, 2, 3, 4])
	})

	it("sorts text with numeric collation and booleans false first", () => {
		const t = tableModel([{ v: "host10" }, { v: "host2" }, { v: "Host1" }])
		expect(texts(sortRows(t.rows, "v", "ascend"), "v")).toEqual(["Host1", "host2", "host10"])
		const b = tableModel([{ v: true }, { v: false }])
		expect(sortRows(b.rows, "v", "ascend").map(r => r.i)).toEqual([1, 0])
	})

	it("restores the list's own order by index, either way", () => {
		const sorted = sortRows(m.rows, "v", "ascend")
		expect(sortRows(sorted, BY_INDEX, "ascend").map(r => r.i)).toEqual([0, 1, 2, 3, 4, 5, 6])
		expect(sortRows(sorted, BY_INDEX, "descend").map(r => r.i)).toEqual([6, 5, 4, 3, 2, 1, 0])
		expect(sortRows(sorted, "v", false).map(r => r.i)).toEqual([0, 1, 2, 3, 4, 5, 6])
	})

	it("finds the U+202E row by its marker, in visible columns only", () => {
		const big = modelOf(bigResult(), "events")
		const hits = filterRows(big.rows, big.columns, false, queryMatcher("U+202E"))
		expect(hits.map(r => r.i)).toEqual([7])
		expect(filterRows(big.rows, ["field_01"], false, queryMatcher("U+202E"))).toEqual([])
		expect(filterRows(big.rows, big.columns, false, null)).toHaveLength(EVENT_COUNT)
	})

	it("searches the item column when the list has one", () => {
		const mixed = tableModel([{ a: 1 }, "needle"])
		expect(filterRows(mixed.rows, ["a"], true, queryMatcher("needle")).map(r => r.i)).toEqual([1])
	})
})

describe("queryMatcher", () => {
	it("is case-insensitive, literal, and null for a blank query", () => {
		const m = queryMatcher("A.B")
		expect(m?.test("xa.by")).toBe(true)
		expect(m?.test("xaxby")).toBe(false)
		expect(queryMatcher("   ")).toBeNull()
	})

	it("cuts text into segments that rejoin to it, even with İ", () => {
		for (const [q, text] of [
			["İ", "İstanbul and iİi"],
			["needle", "NEEDLE in a needle"],
			["x", "no match here"]
		]) {
			const segs = queryMatcher(q)?.segments(text) ?? []
			expect(segs.map(s => s.text).join("")).toBe(text)
		}
		expect(queryMatcher("needle")?.segments("a NEEDLE b")).toEqual([
			{ text: "a ", hit: false },
			{ text: "NEEDLE", hit: true },
			{ text: " b", hit: false }
		])
	})
})

describe("search and paths", () => {
	it("finds needle.exe four levels below events, past the first page, and the way to open it", () => {
		const data = bigResult()
		const m = queryMatcher("NEEDLE")
		if (!m) throw new Error("matcher")
		const found = searchMatches(data, m)
		expect(found).toHaveLength(1)
		expect(found[0].part).toBe("value")
		expect(found[0].parts).toEqual(["events", 1000, "process", "parent", "name"])
		expect(found[0].positions).toEqual([1, 1000, 21, 1, 0])
		expect(ancestorKeys(found[0].parts)).toEqual([
			pathKey([]),
			pathKey(["events"]),
			pathKey(["events", 1000]),
			pathKey(["events", 1000, "process"]),
			pathKey(["events", 1000, "process", "parent"])
		])
		expect(pageToInclude(1000)).toBe(1200)
		expect(pageToInclude(0)).toBe(200)
		expect(pageToInclude(199)).toBe(200)
		expect(pageToInclude(200)).toBe(400)
	})

	it("matches keys, never array indices, and lists matches in render order", () => {
		const data = { a: [{ took: 1 }, "took"], took_ms: 5 }
		const m = queryMatcher("took")
		if (!m) throw new Error("matcher")
		expect(searchMatches(data, m).map(x => [x.part, datapathOf(x.parts)])).toEqual([
			["key", "a.0.took"],
			["value", "a.1"],
			["key", "took_ms"]
		])
		const idx = queryMatcher("1")
		if (!idx) throw new Error("matcher")
		expect(searchMatches({ list: ["a", "b"] }, idx)).toEqual([])
	})

	it("builds dotted and qualified datapaths, and says when the engine can't follow one", () => {
		expect(datapathOf(["events", 1000, "process", "parent", "name"])).toBe("events.1000.process.parent.name")
		expect(qualifiedDatapath("event_search_1", ["events", 0, "agent_name"])).toBe("event_search_1:events.0.agent_name")
		expect(isReachable(["a.b"])).toBe(false)
		expect(isReachable([""])).toBe(false)
		expect(isReachable(["events", 3, ""])).toBe(true)
		expect(isReachable(["events", 3, "name"])).toBe(true)
	})

	it("reads values at own properties and in-range indices only", () => {
		const data = bigResult()
		expect(valueAt(data, ["events", 1000, "process", "parent", "name"])).toBe("needle.exe")
		expect(valueAt(data, ["events", 5000])).toBeUndefined()
		expect(valueAt(data, ["constructor"])).toBeUndefined()
		expect(valueAt(data, [])).toBe(data)
	})
})

describe("discoverPaths", () => {
	it("lists events[] with its count and the union of its records' keys as events[].key", () => {
		const paths = discoverPaths(bigResult())
		const list = paths.find(p => p.display === "events[]")
		expect(list).toMatchObject({ path: "events", type: "list", count: EVENT_COUNT })
		const deep = paths.find(p => p.display === "events[].process.parent.name")
		expect(deep).toMatchObject({ path: "events.0.process.parent.name", itemPath: "process.parent.name", type: "string", depth: 4 })
		expect(paths.some(p => p.display === "events[].zz_last")).toBe(true)
		expect(paths.some(p => p.display === "events[].tags[]")).toBe(true)
		for (const p of paths) {
			expect(p.display).not.toContain("*")
			expect(p.path).not.toContain("*")
		}
	})

	it("stops at maxDepth", () => {
		const shallow = discoverPaths(bigResult(), 1)
		expect(shallow.some(p => p.display === "events[]")).toBe(true)
		expect(shallow.some(p => p.display.startsWith("events[]."))).toBe(false)
	})

	it("lists a list record's own __proto__ key like any other key", () => {
		const data = JSON.parse("{\"items\":[{\"host\":\"a\",\"__proto__\":{\"evil\":1}},{\"other\":2}]}")
		const paths = discoverPaths(data)
		expect(paths.map(p => p.display)).toEqual(["items[]", "items[].host", "items[].__proto__", "items[].__proto__.evil", "items[].other"])
	})
})

describe("small helpers", () => {
	it("types every value", () => {
		expect([typeOf("a"), typeOf(1), typeOf(true), typeOf(null), typeOf({}), typeOf([])]).toEqual([
			"string",
			"number",
			"boolean",
			"null",
			"object",
			"list"
		])
	})

	it("labels containers by their size", () => {
		expect(countLabel({ a: 1, b: 2, c: 3, d: 4, e: 5, f: 6 })).toBe("{6 keys}")
		expect(countLabel({ a: 1 })).toBe("{1 key}")
		expect(countLabel(Array.from({ length: EVENT_COUNT }))).toBe("[1,284 items]")
		expect(countLabel([1])).toBe("[1 item]")
		expect(countLabel([])).toBe("[0 items]")
	})

	it("quotes a key that is empty or edged with whitespace", () => {
		expect(keyText("")).toBe("\"\"")
		expect(keyText(" x")).toBe("\" x\"")
		expect(keyText("name")).toBe("name")
		expect(keyText(3)).toBe("3")
	})

	it("counts hidden characters in keys and values", () => {
		expect(hiddenCount(bigResult())).toBe(1)
		expect(hiddenCount({ [`k${RLO}`]: "v", list: [`a${RLO}`] })).toBe(2)
		expect(hiddenCount({ a: "plain\ttext\n" })).toBe(0)
		// Windows line ends are line breaks, not hidden characters; a lone CR still counts.
		expect(hiddenCount({ out: "line 1\r\nline 2\r\n", lines: ["a\r\nb"] })).toBe(0)
		expect(hiddenCount({ out: "over\rwrite" })).toBe(1)
	})

	it("compares two polls of a result deeply", () => {
		const a = { status: "ok", summary: "s", started_at: "t0", finished_at: "t1", data: bigResult() }
		const clone = JSON.parse(JSON.stringify(a))
		expect(sameResult(a, clone)).toBe(true)
		clone.data.events[1000].process.parent.name = "other.exe"
		expect(sameResult(a, clone)).toBe(false)
		expect(sameResult(a, { ...a, status: "error" })).toBe(false)
		expect(sameResult(a, { ...a, finished_at: "t2" })).toBe(false)
		expect(sameResult(null, null)).toBe(true)
		expect(sameResult(a, null)).toBe(false)
	})

	it("indents JSON and survives a value JSON cannot hold", () => {
		expect(pretty({ a: 1 })).toBe("{\n  \"a\": 1\n}")
		const loop: Record<string, unknown> = {}
		loop.self = loop
		expect(typeof pretty(loop)).toBe("string")
		expect(pretty(undefined)).toBe("undefined")
	})
})

describe("truncation notes (D21)", () => {
	it("reads R46's note from a velociraptor_command result and words it", () => {
		const data = { ...velociraptorCommandResult().data, truncated: { field: "results", kept: 100, total: 412, extra: "x" } }
		const note = truncationNote(data)
		expect(note).toEqual({ field: "results", kept: 100, total: 412 })
		expect(note && Object.keys(note)).toEqual(["field", "kept", "total"])
		expect(noteForPath(note, ["results"])).toBe(note)
		expect(note && truncationText(note)).toBe("Showing 100 of 412 results")
	})

	it("ignores the comment write-backs' boolean truncated", () => {
		expect(truncationNote(alertCommentResult().data)).toBeNull()
		expect(truncationNote({ truncated: false })).toBeNull()
		expect(truncationNote({ case_id: 3, comment: "x", truncated: true })).toBeNull()
	})

	it("is strict about the note's shape", () => {
		const good = { field: "x", kept: 1, total: 2 }
		const bad: unknown[] = [
			{ truncated: null },
			{ truncated: [] },
			{ truncated: "x" },
			{ truncated: 412 },
			{ truncated: {} },
			{ truncated: { field: "x", total: 2 } },
			{ truncated: { ...good, field: 3 } },
			{ truncated: { ...good, field: "" } },
			{ truncated: { ...good, kept: "100" } },
			{ truncated: { ...good, kept: Number.NaN } },
			{ truncated: { ...good, kept: Number.POSITIVE_INFINITY } },
			{ truncated: { ...good, kept: -1 } },
			{ truncated: { ...good, kept: 1.5 } },
			{ truncated: { ...good, kept: 2 ** 60 } },
			{ truncated: { ...good, total: Number.POSITIVE_INFINITY } },
			{ truncated: { field: "x", kept: 100, total: 100 } },
			{ truncated: { field: "x", kept: 101, total: 100 } },
			null,
			[],
			"truncated",
			Object.create({ truncated: good })
		]
		for (const data of bad) expect(truncationNote(data), JSON.stringify(data)).toBeNull()
		expect(truncationNote({ truncated: good })).toEqual(good)
	})

	it("matches only the top-level list the note names", () => {
		const note = { field: "results", kept: 1, total: 2 }
		expect(noteForPath(note, ["a", "results"])).toBeNull()
		expect(noteForPath(note, [])).toBeNull()
		expect(noteForPath(note, ["events"])).toBeNull()
		expect(noteForPath(note, ["results"])).toBe(note)
		const dotted = { field: "a.results", kept: 1, total: 2 }
		expect(noteForPath(dotted, ["a.results"])).toBe(dotted)
		expect(noteForPath(dotted, ["a", "results"])).toBeNull()
		expect(noteForPath(null, ["results"])).toBeNull()
	})

	it("covers a for-each's results with its note on items, and nothing else's", () => {
		const note = { field: "items", kept: 200, total: 250 }
		const forEach = { count: 200, ok: 200, failed: 0, items: [], results: [] }
		expect(isForEachShape(forEach)).toBe(true)
		expect(noteForPath(note, ["results"], forEach)).toBe(note)
		expect(noteForPath(note, ["items"], forEach)).toBe(note)
		expect(noteForPath(note, ["results"])).toBeNull()
		expect(isForEachShape({ items: [], results: [] })).toBe(false)
		expect(noteForPath(note, ["results"], { items: [], results: [] })).toBeNull()
		expect(noteForPath({ field: "results", kept: 1, total: 2 }, ["items"], forEach)).toBeNull()
		expect(noteForPath(note, ["a", "results"], forEach)).toBeNull()
		expect(listNoteText(note, ["items"], 200)).toBe("Showing 200 of 250 items")
		expect(listNoteText(note, ["results"], 201)).toBe("Showing 200 of 250 items")
		expect(listNoteText(note, ["items"], 3)).toBe("The block kept 200 of 250 items; this list holds 3")
	})

	it("words the note with counts, a disagreeing list and untrusted names", () => {
		expect(truncationText({ field: "items", kept: 200, total: 250 })).toBe("Showing 200 of 250 items")
		expect(truncationText({ field: "events", kept: 1000, total: 12345 })).toBe("Showing 1,000 of 12,345 events")
		expect(truncationText({ field: "results", kept: 5, total: 9 }, 3)).toBe("The block kept 5 of 9 results; this list holds 3")
		const rlo = truncationText({ field: `a${RLO}b`, kept: 1, total: 2 })
		expect(rlo).toContain("⟨U+202E⟩")
		expect(rlo).not.toContain(RLO)
		expect(truncationText({ field: " results", kept: 1, total: 2 })).toBe("Showing 1 of 2 \" results\"")
	})
})
