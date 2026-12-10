/**
 * resultExport (D06): copies and downloads hold every row on screen and every value raw, CSV cells
 * are quoted and defused against spreadsheet formulas, and file names are safe.
 */
import { saveAs } from "file-saver"
import { describe, expect, it, vi } from "vitest"
import { csvCell, downloadText, exportFileName, toCsv, viewCsv, viewJson } from "../resultExport"
import { tableModel, valueAt } from "../resultShape"
import { bigResult, EVENT_COUNT, RLO } from "./fixtures/bigResult"

vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

describe("csvCell", () => {
	it("quotes commas, quotes, line breaks and edge spaces, doubling quotes", () => {
		expect(csvCell("a,b")).toBe("\"a,b\"")
		expect(csvCell("say \"hi\"")).toBe("\"say \"\"hi\"\"\"")
		expect(csvCell("a\nb")).toBe("\"a\nb\"")
		expect(csvCell("a\r\nb")).toBe("\"a\r\nb\"")
		expect(csvCell(" pad ")).toBe("\" pad \"")
		expect(csvCell("plain")).toBe("plain")
	})

	it("defuses formula-like strings but never numbers", () => {
		expect(csvCell("=SUM(A1)")).toBe("'=SUM(A1)")
		expect(csvCell("+1")).toBe("'+1")
		expect(csvCell("@x")).toBe("'@x")
		expect(csvCell("-cmd")).toBe("'-cmd")
		expect(csvCell("\tx")).toBe("'\tx")
		expect(csvCell(-5)).toBe("-5")
	})

	it("writes nested values as compact JSON and null as empty", () => {
		expect(csvCell({ a: [1, 2] })).toBe("\"{\"\"a\"\":[1,2]}\"")
		expect(csvCell(null)).toBe("")
		expect(csvCell(undefined)).toBe("")
		expect(csvCell(true)).toBe("true")
	})
})

describe("viewCsv and viewJson", () => {
	const data = bigResult()
	const model = tableModel(valueAt(data, ["events"]))

	it("exports every row on screen with CRLF line ends", () => {
		const csv = viewCsv(model, model.rows, model.columns)
		const lines = csv.split("\r\n")
		expect(lines).toHaveLength(EVENT_COUNT + 1)
		expect(lines[0].split(",")).toEqual(model.columns)
		expect(lines[1].startsWith("0,e0-f1,")).toBe(true)
		expect(lines[EVENT_COUNT].endsWith(",the last key")).toBe(true)
		expect(lines[8]).toContain(`evil${RLO}txt.exe`)
	})

	it("adds the item column for items that are not records", () => {
		const mixed = tableModel([{ a: 1 }, "x"])
		expect(toCsv(["h"], [["v"]])).toBe("h\r\nv")
		expect(viewCsv(mixed, mixed.rows, ["a"])).toBe("a,(item)\r\n1,\r\n,x")
	})

	it("round-trips the raw records, hidden characters kept, and picks only visible keys", () => {
		const parsed = JSON.parse(viewJson(model, model.rows, model.columns))
		expect(parsed).toHaveLength(EVENT_COUNT)
		expect(parsed).toEqual(data.events)
		expect(parsed[7].field_03).toBe(`evil${RLO}txt.exe`)
		const picked = JSON.parse(viewJson(model, model.rows.slice(0, 2), ["field_01", "process"]))
		expect(picked).toEqual([
			{ field_01: "e0-f1", process: (data.events as Record<string, unknown>[])[0].process },
			{ field_01: "e1-f1", process: (data.events as Record<string, unknown>[])[1].process }
		])
		const mixed = tableModel([{ a: 1, b: 2 }, "x"])
		expect(JSON.parse(viewJson(mixed, mixed.rows, ["a"]))).toEqual([{ a: 1 }, "x"])
	})

	it("keeps a __proto__ column when another column is hidden", () => {
		const m = tableModel(JSON.parse("[{\"host\":\"a\",\"__proto__\":{\"evil\":1},\"user\":\"u\"}]"))
		expect(m.columns).toEqual(["host", "__proto__", "user"])
		const text = viewJson(m, m.rows, ["host", "__proto__"])
		expect(text).toContain("\"__proto__\"")
		const parsed = JSON.parse(text)
		expect(Object.keys(parsed[0])).toEqual(["host", "__proto__"])
		expect(Object.getOwnPropertyDescriptor(parsed[0], "__proto__")?.value).toEqual({ evil: 1 })
		expect((parsed[0] as Record<string, unknown>).evil).toBeUndefined()
	})
})

describe("files", () => {
	it("makes ASCII-only file names with no path separators", () => {
		const name = exportFileName(`VirusTotal ${RLO}/..\\x`, "events", "csv")
		expect(name).toMatch(/^[\w.-]+\.csv$/)
		expect(name).not.toMatch(/[/\\]/)
		expect(exportFileName("", "", "json")).toBe("result.json")
		expect(exportFileName("x".repeat(200), "events", "json").length).toBeLessThanOrEqual(85)
	})

	it("saves the whole text, a CSV with a byte-order mark", async () => {
		downloadText("a,b\r\n1,2", "t.csv", "text/csv;charset=utf-8")
		const blob = vi.mocked(saveAs).mock.calls[0][0] as Blob
		expect(vi.mocked(saveAs).mock.calls[0][1]).toBe("t.csv")
		// Blob.text() drops a leading byte-order mark, so read the bytes.
		const bytes = new Uint8Array(await blob.arrayBuffer())
		expect([...bytes.subarray(0, 3)]).toEqual([0xEF, 0xBB, 0xBF])
		expect(new TextDecoder("utf-8", { ignoreBOM: true }).decode(bytes).substring(1)).toBe("a,b\r\n1,2")
		downloadText("{}", "t.json", "application/json")
		expect(await (vi.mocked(saveAs).mock.calls[1][0] as Blob).text()).toBe("{}")
	})
})
