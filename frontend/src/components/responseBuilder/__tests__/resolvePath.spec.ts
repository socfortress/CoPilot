/**
 * resolvePath (D16): the pure TS port of the engine's datapath resolution. Every case below is the
 * hand-computed output of backend executor `_path_into` / `_resolve_node_ref` / `_scalar_str`, so the
 * picker resolves a `{node, path}` binding exactly as the backend will. Pure; no Vue, no I/O.
 */
import { describe, expect, it } from "vitest"
import { asText, isIndex, matchesIndicator, pathInto, resolvePath, scalarStr, validate, valueType } from "../resolvePath"

describe("resolvePath — dict keys", () => {
	it("reads a nested dict key (executor: cur = cur[part])", () => {
		expect(asText({ a: { b: 3 } }, "a.b")).toBe("3")
		expect(resolvePath({ a: { b: 3 } }, "a.b")).toEqual({ found: true, value: 3 })
	})

	it("a missing key is NOT found and resolves to '' (executor returns None → '')", () => {
		expect(resolvePath({ a: { b: 3 } }, "a.z")).toEqual({ found: false, value: undefined })
		expect(asText({ a: { b: 3 } }, "a.z")).toBe("")
		expect(pathInto({ a: 1 }, "z")).toBeUndefined()
	})

	it("a dict numeric key wins over a list index (executor tries `part in cur` first)", () => {
		expect(asText({ 0: "a", 1: "b" }, "0")).toBe("a")
	})

	it("an empty path is the whole data, JSON-encoded", () => {
		expect(asText({ malicious: 3 }, "")).toBe("{\"malicious\":3}")
		expect(resolvePath({ malicious: 3 }, "").found).toBe(true)
	})
})

describe("resolvePath — list indices", () => {
	const data = { items: [{ x: 1 }, { x: 2 }] }
	it("a positive index reads that element (executor: -len <= i < len)", () => {
		expect(asText(data, "items.1.x")).toBe("2")
	})
	it("a negative index wraps from the end", () => {
		expect(asText(data, "items.-1.x")).toBe("2")
		expect(asText(data, "items.-2.x")).toBe("1")
	})
	it("an out-of-bounds index is NOT found", () => {
		expect(resolvePath(data, "items.5")).toEqual({ found: false, value: undefined })
		expect(asText(data, "items.5")).toBe("")
		expect(asText(data, "items.-5")).toBe("")
	})
	it("a non-digit segment into a list is NOT found", () => {
		expect(asText(data, "items.x")).toBe("")
	})
	it("isIndex accepts a signed integer only", () => {
		expect(isIndex("0")).toBe(true)
		expect(isIndex("-1")).toBe(true)
		expect(isIndex("1a")).toBe(false)
		expect(isIndex("")).toBe(false)
	})
})

describe("resolvePath — scalar stringification (executor _scalar_str)", () => {
	it("an object/list leaf is compact JSON", () => {
		expect(asText({ last_analysis_stats: { malicious: 3 } }, "last_analysis_stats")).toBe("{\"malicious\":3}")
		expect(asText({ list: [1, 2] }, "list")).toBe("[1,2]")
	})
	it("a genuine null leaf is found (value null) yet stringifies to '' — distinct from a missing key", () => {
		expect(resolvePath({ a: null }, "a")).toEqual({ found: true, value: null })
		expect(asText({ a: null }, "a")).toBe("")
		// a missing key is found:false — the two are told apart
		expect(resolvePath({ a: null }, "b").found).toBe(false)
	})
	it("bool / number stringify like the engine", () => {
		expect(scalarStr(true)).toBe("true")
		expect(scalarStr(false)).toBe("false")
		expect(scalarStr(5)).toBe("5")
		expect(scalarStr(null)).toBe("")
		expect(scalarStr(undefined)).toBe("")
		expect(scalarStr("x")).toBe("x")
	})
})

describe("validate", () => {
	it("reports whether a path resolves in the last run, and the value it reaches", () => {
		expect(validate({ a: { b: 7 } }, "a.b")).toEqual({ resolves: true, value: "7" })
		expect(validate({ a: { b: 7 } }, "a.z")).toEqual({ resolves: false, value: "" })
	})
})

describe("valueType", () => {
	it("names each type, with list and null explicit", () => {
		expect(valueType("x")).toBe("string")
		expect(valueType(3)).toBe("number")
		expect(valueType(true)).toBe("boolean")
		expect(valueType([1])).toBe("list")
		expect(valueType({ a: 1 })).toBe("object")
		expect(valueType(null)).toBe("null")
		expect(valueType(undefined)).toBe("null")
	})
})

describe("matchesIndicator", () => {
	it("matches an IP, domain, hash, URL and CVE and rejects a non-match", () => {
		expect(matchesIndicator("203.0.113.5", "ip")).toBe(true)
		expect(matchesIndicator("not-an-ip", "ip")).toBe(false)
		expect(matchesIndicator("sdk.netnut.io", "domain")).toBe(true)
		expect(matchesIndicator("spaces here", "domain")).toBe(false)
		expect(matchesIndicator("d41d8cd98f00b204e9800998ecf8427e", "hash")).toBe(true)
		expect(matchesIndicator("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "hash")).toBe(true)
		expect(matchesIndicator("abc", "hash")).toBe(false)
		expect(matchesIndicator("https://evil.example/x", "url")).toBe(true)
		expect(matchesIndicator("ftp://x", "url")).toBe(false)
		expect(matchesIndicator("CVE-2021-44228", "cve")).toBe(true)
		expect(matchesIndicator("2021-44228", "cve")).toBe(false)
	})
	it("coerces a non-string value before testing", () => {
		expect(matchesIndicator(203, "ip")).toBe(false)
	})
})
