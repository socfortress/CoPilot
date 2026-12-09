import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import CustomerAiNotificationRouteForm from "@/components/customers/aiNotifications/CustomerAiNotificationRoutes/CustomerAiNotificationRouteForm.vue"
import NotificationTemplateForm from "@/components/notifications/NotificationTemplateForm.vue"
import { variablesForTrigger } from "@/components/notifications/templateVariables"
import { AUTOMATION_TRIGGERS, INTERNAL_TRIGGERS, isInternalTrigger } from "@/types/notifications"

/**
 * Talon automation's agreement-gate triggers (`talon_automation_earned`, `talon_automation_demoted`;
 * talon-analyst AP-2b, D104) are internal only: the route form offers them on internal routes and never
 * on a customer's; templates can be scoped to them and list their `context.automation` variables.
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

function mountInProvider(component: unknown, props: Record<string, unknown>) {
	return mount(
		defineComponent({
			setup: () => () => h(NMessageProvider, null, { default: () => h(component as never, props) })
		})
	)
}

function selectOffering(wrapper: ReturnType<typeof mount>, value: string) {
	const select = wrapper
		.findAllComponents(NSelect)
		.find(candidate =>
			((candidate.props("options") as { value: string }[]) ?? []).some(option => option.value === value)
		)
	if (!select) throw new Error(`no select offers ${value}`)
	return select
}

function values(select: { props: (name: string) => unknown }) {
	return (select.props("options") as { value: string }[]).map(option => option.value)
}

beforeEach(() => setActivePinia(createPinia()))

const LABELS = {
	talon_automation_earned: "Talon automation earns auto for a level",
	talon_automation_demoted: "Talon automation is demoted to propose"
}

describe("route form", () => {
	it("offers both triggers on internal routes", async () => {
		const wrapper = mountInProvider(CustomerAiNotificationRouteForm, { editingRoute: null, scope: "internal" })
		await flushPromises()
		const options = selectOffering(wrapper, "alert_assigned").props("options") as { value: string; label: string }[]
		for (const [value, label] of Object.entries(LABELS)) {
			expect(options.find(o => o.value === value)?.label).toBe(label)
		}
	})

	it("never offers them on a customer's route", async () => {
		const wrapper = mountInProvider(CustomerAiNotificationRouteForm, {
			editingRoute: null,
			scope: "customer",
			customerCode: "ACME"
		})
		await flushPromises()
		const offered = values(selectOffering(wrapper, "alert_created"))
		expect(offered).not.toContain("talon_automation_earned")
		expect(offered).not.toContain("talon_automation_demoted")
	})
})

describe("the triggers", () => {
	it("are internal", () => {
		expect(AUTOMATION_TRIGGERS).toEqual(["talon_automation_earned", "talon_automation_demoted"])
		for (const trigger of AUTOMATION_TRIGGERS) {
			expect(INTERNAL_TRIGGERS).toContain(trigger)
			expect(isInternalTrigger(trigger)).toBe(true)
		}
	})

	it("list the automation variables and no alert's", () => {
		for (const trigger of AUTOMATION_TRIGGERS) {
			const names = variablesForTrigger(trigger).map(v => v.name)
			expect(names).toEqual(
				expect.arrayContaining([
					"context.automation.level",
					"context.automation.state",
					"context.automation.reason",
					"context.automation.lower_bound",
					"context.automation.settings_url"
				])
			)
			expect(names).not.toContain("context.asset_name")
			expect(names).not.toContain("context.ops_finding.why")
			expect(names.filter(name => name === "context.title")).toHaveLength(1)
		}
	})
})

describe("template form", () => {
	it("can scope a template to either trigger", async () => {
		const wrapper = mountInProvider(NotificationTemplateForm, { editingTemplate: null })
		await flushPromises()
		const trigger = selectOffering(wrapper, "alert_assigned")
		const labels = Object.fromEntries(
			(trigger.props("options") as { value: string; label: string }[]).map(o => [o.value, o.label])
		)
		expect(labels.talon_automation_earned).toBe("Talon automation earned")
		expect(labels.talon_automation_demoted).toBe("Talon automation demoted")
	})
})
