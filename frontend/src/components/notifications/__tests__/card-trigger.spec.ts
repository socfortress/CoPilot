import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import CustomerAiNotificationRouteForm from "@/components/customers/aiNotifications/CustomerAiNotificationRoutes/CustomerAiNotificationRouteForm.vue"
import NotificationTemplateForm from "@/components/notifications/NotificationTemplateForm.vue"
import { variablesForTrigger } from "@/components/notifications/templateVariables"
import { CARD_TRIGGERS, INTERNAL_TRIGGERS, isInternalTrigger } from "@/types/notifications"

/**
 * An automatic investigation's card triggers (`talon_card_waiting`, `talon_card_expiring`;
 * talon-analyst AP-5-6) are internal only: the route form offers them on internal routes and never on
 * a customer's; templates can be scoped to them and list their `context.talon_card` variables, never
 * an alert's or its AI report's.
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
	talon_card_waiting: "Talon card waiting for a decision",
	talon_card_expiring: "Talon card expiring soon"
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
		expect(offered).not.toContain("talon_card_waiting")
		expect(offered).not.toContain("talon_card_expiring")
	})
})

describe("the triggers", () => {
	it("are internal", () => {
		expect(CARD_TRIGGERS).toEqual(["talon_card_waiting", "talon_card_expiring"])
		for (const trigger of CARD_TRIGGERS) {
			expect(INTERNAL_TRIGGERS).toContain(trigger)
			expect(isInternalTrigger(trigger)).toBe(true)
		}
	})

	it("list the card's variables, and no alert's or AI report's", () => {
		for (const trigger of CARD_TRIGGERS) {
			const names = variablesForTrigger(trigger).map(v => v.name)
			expect(names).toEqual(
				expect.arrayContaining([
					"context.talon_card.state",
					"context.talon_card.alert_id",
					"context.talon_card.level",
					"context.talon_card.artifact",
					"context.talon_card.hostname",
					"context.talon_card.downgrade",
					"context.talon_card.expires_at",
					"context.talon_card.approvals_url"
				])
			)
			expect(names).not.toContain("context.asset_name")
			expect(names.some(name => name.startsWith("context.ai_report"))).toBe(false)
			expect(names).not.toContain("context.automation.level")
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
		expect(labels.talon_card_waiting).toBe("Talon card waiting")
		expect(labels.talon_card_expiring).toBe("Talon card expiring")
	})
})
