/**
 * RB-40: the top bar's plain banners are said through two live regions: only "a change may have run live" as an alert,
 * the rest (CoPilot Actions unavailable included) politely. bannerAnnouncements keeps every banner's full text, in order.
 */
import type { Banner } from "../workspace"
import { describe, expect, it } from "vitest"
import { bannerAnnouncements, NOTICE_LIVE, NOTICE_TONE } from "../noticeStack"

describe("how each banner kind is said, NOTICE_LIVE (RB-40)", () => {
	it("is an alert only for a change that may have run live", () => {
		for (const kind of Object.keys(NOTICE_LIVE) as Banner["kind"][]) {
			expect(NOTICE_LIVE[kind], kind).toBe(kind === "simulated-run-live" ? "alert" : "status")
		}
		// CoPilot Actions unavailable keeps its error colour, but is said politely
		expect(NOTICE_TONE.actions).toBe("error")
		expect(NOTICE_LIVE.actions).toBe("status")
		expect(NOTICE_LIVE["simulated-run-live"]).toBe("alert")
		expect(NOTICE_LIVE["simulated-run"]).toBe("status")
		expect(NOTICE_LIVE.simulate).toBe("status")
	})
})

describe("bannerAnnouncements (RB-40)", () => {
	it("splits the banners by how they are said, full texts in order", () => {
		const long = `Simulated run: a change may have run live. ${"x".repeat(400)}`
		const out = bannerAnnouncements([
			{ kind: "simulate", text: "Simulation mode on" },
			{ kind: "simulated-run-live", text: long },
			{ kind: "artifacts", text: "Velociraptor unreachable" },
			{ kind: "actions", text: "CoPilot Actions unavailable" }
		])
		expect(out.alert).toBe(long)
		expect(out.status).toBe("Simulation mode on Velociraptor unreachable CoPilot Actions unavailable")
	})

	it("gives an empty string for a group with nothing", () => {
		expect(bannerAnnouncements([])).toEqual({ alert: "", status: "" })
		expect(bannerAnnouncements([{ kind: "simulated-run", text: "Simulated run" }])).toEqual({ alert: "", status: "Simulated run" })
	})
})
