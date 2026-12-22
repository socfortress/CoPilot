/**
 * The customer's scan settings as a form (#1468): every setting goes back on every save with the version
 * read, the approval only when switching on, and nothing at all while the form is wrong.
 */
import { describe, expect, it } from "vitest"
import { settings, windows } from "../../__tests__/fixtures"
import { draftChanged, draftOf, draftProblem, nothingScheduled, updateOf, windowsOf } from "../settingsForm"

describe("the settings form", () => {
	it("starts from what was read and gives it back unchanged", () => {
		const read = settings({ extra_ports: [8443, 9000], max_rate: 500 })
		const draft = draftOf(read)
		expect(draft.extraPorts).toBe("8443, 9000")
		expect(windowsOf(draft)).toEqual(read.windows)
		expect(draftChanged(read, draft)).toBe(false)
		expect(updateOf(read, draft, true)).toEqual({
			expected_version: 3,
			enabled: true,
			daily_enabled: true,
			weekly_enabled: true,
			udp_enabled: false,
			ssl_enum_ciphers: false,
			extra_ports: [8443, 9000],
			max_rate: 500,
			windows: windows()
		})
	})

	it("sends the approval's version only when switching on", () => {
		const read = settings({ enabled: false, version: 0 })
		expect(updateOf(read, draftOf(read), true, 1)?.acknowledge_text_version).toBe(1)
		expect(updateOf(read, draftOf(read), false, 1)).not.toHaveProperty("acknowledge_text_version")
	})

	it("says what is wrong, and sends nothing then", () => {
		const read = settings()
		const cases: [Partial<ReturnType<typeof draftOf>>, RegExp][] = [
			[{ extraPorts: "8443, http" }, /Extra ports: numbers from 1 to 65535/],
			[{ extraPorts: Array.from({ length: 257 }, (_, index) => index + 1).join(",") }, /at most 256/],
			[{ maxRate: 0 }, /Rate: a whole number/],
			[{ maxRate: 100_001 }, /Rate: a whole number/],
			[{ timezone: "" }, /time zone/],
			[{ dailyHours: null }, /daily window lasts 1 to 24 hours/],
			[{ weeklyHours: 73 }, /weekly window lasts 1 to 72 hours/]
		]
		for (const [change, problem] of cases) {
			const draft = { ...draftOf(read), ...change }
			expect(draftProblem(draft)).toMatch(problem)
			expect(updateOf(read, draft, true)).toBeNull()
		}
		expect(draftProblem({ ...draftOf(read), maxRate: null })).toBeNull()
	})

	it("sees a change, but not ports typed in another order", () => {
		const read = settings({ extra_ports: [8443, 9000] })
		expect(draftChanged(read, { ...draftOf(read), extraPorts: "9000 8443" })).toBe(false)
		expect(draftChanged(read, { ...draftOf(read), extraPorts: "9000" })).toBe(true)
		expect(draftChanged(read, { ...draftOf(read), udp_enabled: true })).toBe(true)
		expect(draftChanged(read, { ...draftOf(read), dailyStart: "02:00" })).toBe(true)
	})

	it("knows when nothing would ever be scanned", () => {
		const draft = draftOf(settings())
		expect(nothingScheduled(draft)).toBe(false)
		expect(nothingScheduled({ ...draft, daily_enabled: false, weekly_enabled: false })).toBe(true)
	})
})
