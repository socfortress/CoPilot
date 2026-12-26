/**
 * Times on the Attack Surface pages (#1468): a customer's next window by its own clocks, whatever the reader's
 * do, and how long a job took or when it ended.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { dateText, jobTime, zonedTime, zoneParts } from "../format"

const FORMAT = "MM/DD/YYYY HH:mm"

afterEach(() => {
	vi.useRealTimers()
	vi.unstubAllEnvs()
})

describe("a day", () => {
	it("is the same wherever the reader is", () => {
		for (const zone of ["Pacific/Honolulu", "UTC", "Pacific/Auckland"]) {
			vi.stubEnv("TZ", zone)
			expect(dateText("2026-12-18", "MM/DD/YYYY")).toBe("12/18/2026")
		}
	})
})

describe("a time by a customer's clocks", () => {
	it("is told in their zone, summer and winter, and names it as the settings do", () => {
		expect(zonedTime("2026-12-22T06:00:00Z", "America/New_York", FORMAT)).toEqual({
			text: "12/22/2026 01:00",
			zone: "America/New York"
		})
		expect(zonedTime("2026-07-22T05:00:00Z", "America/New_York", FORMAT).text).toBe("07/22/2026 01:00")
		expect(zonedTime("2026-12-21T19:30:00Z", "Asia/Kolkata", FORMAT).text).toBe("12/22/2026 01:00")
		expect(zonedTime("2026-12-22T00:00:00Z", "UTC", FORMAT)).toEqual({ text: "12/22/2026 00:00", zone: "UTC" })
	})

	it("doesn't move with an hour the reader's own clocks skip", () => {
		vi.stubEnv("TZ", "Europe/London")
		// The night London's clocks go from 01:00 to 02:00.
		expect(new Date(2026, 2, 29, 1).getHours()).toBe(2)
		expect(zonedTime("2026-03-29T05:00:00Z", "America/New_York", FORMAT).text).toBe("03/29/2026 01:00")
	})

	it("is told in UTC, and says so, when the browser doesn't know the zone", () => {
		const utc = { text: "12/22/2026 06:00", zone: "UTC" }
		expect(zonedTime("2026-12-22T06:00:00Z", "Mars/Olympus_Mons", FORMAT)).toEqual(utc)
		expect(zonedTime("2026-12-22T06:00:00Z", null, FORMAT)).toEqual(utc)
	})
})

describe("a zone's name", () => {
	it("may wrap after each slash, and loses nothing", () => {
		expect(zoneParts("America/Argentina/Buenos Aires")).toEqual(["America/", "Argentina/", "Buenos Aires"])
		expect(zoneParts("UTC")).toEqual(["UTC"])
		expect(zoneParts("")).toEqual([])
	})
})

describe("a job's time", () => {
	const started = "2026-12-22T01:00:00Z"
	const never = { started_at: null, finished_at: null, ended_at: null }

	it("is how long copilot-easm took, or until it was stopped", () => {
		expect(
			jobTime({ started_at: started, finished_at: "2026-12-22T01:19:00Z", ended_at: "2026-12-22T01:20:00Z" })
		).toBe("took 19 minutes")
		expect(jobTime({ started_at: started, finished_at: null, ended_at: "2026-12-22T01:05:00Z" })).toBe(
			"ended after 5 minutes"
		)
	})

	it("counts from now while it runs, and for one that never started", () => {
		vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-22T01:10:00Z") })
		expect(jobTime({ ...never, started_at: started })).toBe("started 10 minutes ago")
		expect(jobTime({ ...never, ended_at: "2026-12-22T01:07:00Z" })).toBe("ended 3 minutes ago")
		expect(jobTime(never)).toBe("")
	})
})
