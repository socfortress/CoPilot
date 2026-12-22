/**
 * Seeds and exclusions in words (#1468): a registry's answer stays its own untrusted piece, and an import
 * says what happened to each value.
 */
import { describe, expect, it } from "vitest"
import { seed } from "../../__tests__/fixtures"
import { importable, importSummary, registrationSegments, seedDoubt, suggestionKey } from "../seeds"

function read(segments: { text: string; untrusted?: boolean }[]): string {
	return segments.map(segment => (segment.untrusted ? `[${segment.text}]` : segment.text)).join("")
}

describe("seeds", () => {
	it("says who a range is registered to, a registry's words kept apart", () => {
		expect(
			read(
				registrationSegments({ registry: "RIPE NCC", organisation: "Example Ltd", name: "EXAMPLE-NET", handle: "ORG-EX1-RIPE", country: "GB" })
			)
		).toBe("Registered at RIPE NCC to [Example Ltd] ([ORG-EX1-RIPE]), [GB]")
		expect(read(registrationSegments({ registry: "ARIN", name: "EXAMPLE-NET" }))).toBe("Registered at ARIN to [EXAMPLE-NET]")
		expect(registrationSegments(null)).toEqual([])
	})

	it("flags a seed that may not be the customer's", () => {
		expect(seedDoubt(seed())).toBe(false)
		expect(seedDoubt(seed({ source_gone: true }))).toBe(true)
		expect(seedDoubt(seed({ hints: { claimed_elsewhere: true } }))).toBe(true)
		expect(seedDoubt(seed({ hints: { entra: "differs" } }))).toBe(true)
		expect(seedDoubt(seed({ hints: { entra: "match", claimed_elsewhere: null } }))).toBe(false)
	})

	it("imports only what isn't a seed yet and has nothing wrong with it, and says how it went", () => {
		const base = { source: "waf", source_ref: "3", source_name: "Edge", label: null, kind: "domain", value: "example.com" } as const
		expect(suggestionKey(base)).toBe("waf:3:example.com")
		expect(importable({ ...base, added: false, problem: null })).toBe(true)
		expect(importable({ ...base, added: true, problem: null })).toBe(false)
		expect(importable({ ...base, added: false, problem: "A private address" })).toBe(false)
		const result = (outcome: "added" | "already" | "refused") => ({ ...base, outcome })
		expect(importSummary([result("added"), result("added"), result("already"), result("refused")])).toBe(
			"2 added, 1 already a seed, 1 refused"
		)
		expect(importSummary([result("already"), result("already")])).toBe("0 added, 2 already seeds")
	})
})
