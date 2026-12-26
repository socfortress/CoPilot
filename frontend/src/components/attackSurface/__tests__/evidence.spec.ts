/**
 * An exposure's evidence as lines (#1468): CoPilot's labels, a host's values as text, nothing hidden.
 */
import { describe, expect, it } from "vitest"
import { evidenceEntries, labelOf, valueText } from "../evidence"

describe("an exposure's evidence", () => {
	it("words each value: lists joined, flags in words, anything else as JSON", () => {
		expect(valueText("dialects", ["2.0.2", "3.1.1"])).toBe("2.0.2, 3.1.1")
		expect(valueText("smb1", true)).toBe("Yes")
		expect(valueText("writable", false)).toBe("No")
		expect(valueText("identified", false)).toBe("No, named only by its port's number")
		expect(valueText("port", 3389)).toBe("3389")
		expect(valueText("offers", [{ name: "TLSv1.0" }])).toBe('[{"name":"TLSv1.0"}]')
	})

	it("labels a key CoPilot names, and shows one it doesn't as it is", () => {
		expect(labelOf("answered")).toBe("Answered without a password")
		expect(labelOf("without_authentication")).toBe("Without a password")
		expect(labelOf("tls_versions_seen")).toBe("Tls versions seen")
	})

	it("leaves out what holds nothing, and keeps a host's value as text", () => {
		expect(evidenceEntries({ port: 23, product: null, version: "", host_name: "<b>WEB01</b>" })).toEqual([
			{ key: "port", label: "Port", value: "23" },
			{ key: "host_name", label: "Computer", value: "<b>WEB01</b>" }
		])
		expect(evidenceEntries(null)).toEqual([])
	})
})
