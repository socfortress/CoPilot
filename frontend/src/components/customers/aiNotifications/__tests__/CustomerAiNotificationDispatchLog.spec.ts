import type { NotificationDispatchLogEntry } from "@/types/notifications"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import CustomerAiNotificationDispatchLog from "@/components/customers/aiNotifications/CustomerAiNotificationDispatchLog.vue"

/** Each row says what it was about and which trigger sent it, not only alerts' and investigations'. */

const api = vi.hoisted(() => ({ listDispatchLog: vi.fn() }))
vi.mock("@/api", () => ({ default: { notifications: api } }))

function entry(id: number, trigger: string, entity_type: string, entity_id: number) {
	return {
		id,
		trigger,
		entity_type,
		entity_id,
		customer_code: "ACME",
		dispatched_at: "2026-12-24T02:10:00Z",
		status: "sent",
		trigger_source: "automatic"
	} as NotificationDispatchLogEntry
}

async function rows(...entries: NotificationDispatchLogEntry[]) {
	api.listDispatchLog.mockResolvedValue({ data: { success: true, message: "", entries } })
	const wrapper = mount(
		defineComponent({
			setup: () => () =>
				h(NMessageProvider, null, {
					default: () => h(CustomerAiNotificationDispatchLog, { customerCode: "ACME" })
				})
		})
	)
	await flushPromises()
	// When, Source, Entity, Trigger, Status, Latency, Error / Preview
	return wrapper.findAll("tbody tr[class*='tr']").map(row => row.findAll("td").map(cell => cell.text()))
}

beforeEach(() => setActivePinia(createPinia()))

it("names what each notification was about and its trigger", async () => {
	const shown = await rows(
		entry(1, "attack_surface_new_exposures", "attack_surface_scan", 318),
		entry(2, "alert_created", "alert", 4821),
		entry(3, "case_task_assigned", "case_task", 12),
		entry(4, "talon_card_waiting", "talon_card", 4821),
		entry(5, "investigation_complete", "alert", 4822)
	)
	expect(shown.map(cells => cells.slice(2, 4))).toEqual([
		["External scan #318", "External scan: new exposures"],
		["#4821", "Alert created"],
		["Task #12", "Case task assigned"],
		["Talon card, alert #4821", "Talon card waiting"],
		["#4822", "AI investigation complete"]
	])
})

it("shows a trigger or a kind it doesn't know as stored, and an old route's by what it fired on", async () => {
	const shown = await rows(
		entry(1, "something_newer", "something", 7),
		entry(2, "severity_critical_or_high", "alert", 8)
	)
	expect(shown.map(cells => cells.slice(2, 4))).toEqual([
		["something #7", "something_newer"],
		["#8", "Critical / High only"]
	])
})
