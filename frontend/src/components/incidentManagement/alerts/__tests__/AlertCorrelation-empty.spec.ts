/**
 * What the Correlation tab says about an alert in no incident. The backend answers whether the scheduled engine
 * runs on this CoPilot (off unless CORRELATION_ENGINE_ENABLED), over how many days of alerts and how often, so
 * the tab never promises a run that will not come.
 */
import type { CorrelationAlertIncident } from "@/types/correlation.d"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import AlertCorrelation from "../AlertCorrelation.vue"

const incidentForAlert = vi.hoisted(() => vi.fn())
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))

vi.mock("@/api", () => ({ default: { correlation: { incidentForAlert } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("@/composables/useNavigation", () => ({ useNavigation: () => ({ routeEventSearch: vi.fn() }) }))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

const NOT_FOUND: CorrelationAlertIncident = { found: false, run_id: null, incident: null }

async function emptyText() {
	const wrapper = mount(AlertCorrelation, { props: { alertId: 7, customerCode: "ACME" } })
	await flushPromises()
	expect(incidentForAlert).toHaveBeenCalledWith("ACME", 7)
	return wrapper.get("[data-testid='correlation-empty']").text()
}

describe("an alert in no correlated incident", () => {
	beforeEach(() => {
		vi.clearAllMocks()
	})

	it("says the engine is off, and how an admin turns it on", async () => {
		incidentForAlert.mockResolvedValue({
			data: { ...NOT_FOUND, engine_enabled: false, window_days: 7, interval_minutes: 60 }
		})

		const text = await emptyText()

		expect(text).toContain("The correlation engine is off on this CoPilot")
		expect(text).toContain("CORRELATION_ENGINE_ENABLED")
	})

	it("says what the engine correlates and when the alert can show up", async () => {
		incidentForAlert.mockResolvedValue({
			data: { ...NOT_FOUND, engine_enabled: true, window_days: 7, interval_minutes: 60 }
		})

		expect(await emptyText()).toBe(
			"Not part of a correlated incident. The engine correlates the alerts raised from Graylog events in the last 7 days, every hour, so a newer one shows here after its next run."
		)
	})

	it("words another window and interval", async () => {
		incidentForAlert.mockResolvedValue({
			data: { ...NOT_FOUND, engine_enabled: true, window_days: 1, interval_minutes: 30 }
		})

		expect(await emptyText()).toContain("in the last 1 day, every 30 minutes")
	})

	it("promises nothing when an older backend doesn't say", async () => {
		incidentForAlert.mockResolvedValue({ data: NOT_FOUND })

		expect(await emptyText()).toBe("Not part of a correlated incident.")
	})

	it("says so when the correlation can't be read", async () => {
		incidentForAlert.mockRejectedValue(new Error("Network Error"))

		expect(await emptyText()).toBe("The correlation couldn't be loaded.")
	})
})
