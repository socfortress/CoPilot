import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import CustomerAiNotificationRouteForm from "@/components/customers/aiNotifications/CustomerAiNotificationRoutes/CustomerAiNotificationRouteForm.vue"
import NotificationTemplateForm from "@/components/notifications/NotificationTemplateForm.vue"
import { variablesForTrigger } from "@/components/notifications/templateVariables"
import { ATTACK_SURFACE_TRIGGERS, INTERNAL_TRIGGERS, isInternalTrigger } from "@/types/notifications"

/**
 * What a scan of a customer's external attack surface found new (`attack_surface_new_services`,
 * `attack_surface_new_exposures`; #1468) is the SOC's to hear: the route form offers both triggers on
 * internal routes and never on a customer's; templates can be scoped to them and list their
 * `context.attack_surface` variables, never an alert's or its AI report's.
 */

const RESEND = {
	key: "resend",
	display_name: "Email (Resend)",
	supports_recipient_modes: ["static", "assignee"],
	supports_internal_scope: true,
	config_schema: {}
}

// Every endpoint the forms touch answers an empty, successful payload; the catalog
// answers one email channel.
vi.mock("@/api", () => {
	const ok = (data: Record<string, unknown> = {}) => Promise.resolve({ data: { success: true, ...data } })
	const endpoint = (name: string) => () =>
		name === "getChannels"
			? ok({ channels: [RESEND] })
			: ok({ templates: [], integrations: [], customers: [], notifications: [], apps: [] })
	const anyEndpoint = () => new Proxy({}, { get: (_, name: string) => endpoint(name) })
	return {
		default: new Proxy(
			{},
			{
				get: (_, area: string) =>
					area === "incidentManagement" ? { notification: anyEndpoint() } : anyEndpoint()
			}
		)
	}
})

/** The options of the form's select that offers `value`, as {value: label}. */
async function offered(form: unknown, props: Record<string, unknown>, value: string) {
	const wrapper = mount(
		defineComponent({ setup: () => () => h(NMessageProvider, null, { default: () => h(form as never, props) }) })
	)
	await flushPromises()
	for (const select of wrapper.findAllComponents(NSelect)) {
		const options = (select.props("options") ?? []) as { value: string; label: string }[]
		if (options.some(option => option.value === value)) {
			return Object.fromEntries(options.map(option => [option.value, option.label]))
		}
	}
	throw new Error(`no select offers ${value}`)
}

beforeEach(() => setActivePinia(createPinia()))

describe("the attack surface triggers", () => {
	it("are offered on internal routes", async () => {
		const props = { editingRoute: null, scope: "internal" }
		expect(await offered(CustomerAiNotificationRouteForm, props, "alert_assigned")).toMatchObject({
			attack_surface_new_services: "An external scan finds new services",
			attack_surface_new_exposures: "An external scan finds new exposures"
		})
	})

	it("are never offered on a customer's route", async () => {
		const props = { editingRoute: null, scope: "customer", customerCode: "ACME" }
		const options = await offered(CustomerAiNotificationRouteForm, props, "alert_created")
		for (const trigger of ATTACK_SURFACE_TRIGGERS) expect(options).not.toHaveProperty(trigger)
	})

	it("are internal", () => {
		expect(ATTACK_SURFACE_TRIGGERS).toEqual(["attack_surface_new_services", "attack_surface_new_exposures"])
		for (const trigger of ATTACK_SURFACE_TRIGGERS) {
			expect(INTERNAL_TRIGGERS).toContain(trigger)
			expect(isInternalTrigger(trigger)).toBe(true)
		}
	})

	it("can scope a template", async () => {
		expect(await offered(NotificationTemplateForm, { editingTemplate: null }, "alert_assigned")).toMatchObject({
			attack_surface_new_services: "External scan: new services",
			attack_surface_new_exposures: "External scan: new exposures"
		})
	})

	it("list the scan's variables, and no alert's or AI report's", () => {
		for (const trigger of ATTACK_SURFACE_TRIGGERS) {
			const names = variablesForTrigger(trigger).map(variable => variable.name)
			expect(names).toEqual(
				expect.arrayContaining([
					"summary",
					"context.title",
					"context.attack_surface.found_by",
					"context.attack_surface.count",
					"context.attack_surface.services",
					"context.attack_surface.exposures",
					"context.attack_surface.page_url"
				])
			)
			expect(names).not.toContain("context.asset_name")
			expect(names.some(name => name.startsWith("context.ai_report"))).toBe(false)
			expect(names).toHaveLength(new Set(names).size)
		}
	})
})
