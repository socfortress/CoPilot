import { describe, expect, it } from "vitest"
import { collectorNames, collectorNote, endpointHostOs } from "../alertAssets"

describe("pB-8: collector assets", () => {
	it("lists each collector's hostname once, in order, and skips endpoints and blanks", () => {
		const assets = [
			{ hostname: "soc-grlog02", role: "collector" },
			{ hostname: "WS-01", role: null, os: "Windows 11" },
			{ hostname: " soc-grlog02 ", role: "collector" },
			{ hostname: "", role: "collector" },
			{ hostname: "ashwzhma", role: "collector" }
		] as any
		expect(collectorNames(assets)).toEqual(["soc-grlog02", "ashwzhma"])
		expect(endpointHostOs(assets)).toBe("Windows 11")
		expect(collectorNames(null)).toEqual([])
	})

	it("explains why a collector is not offered as the host", () => {
		expect(collectorNote([])).toBe("")
		expect(collectorNote(["soc-grlog02"])).toBe(
			"soc-grlog02 is the server that received this alert's log, not the device it is about, so it is not offered as the host."
		)
		expect(collectorNote(["a", "b", "c"])).toBe(
			"a, b and c are the servers that received this alert's log, not the device it is about, so it is not offered as the host."
		)
	})
})
