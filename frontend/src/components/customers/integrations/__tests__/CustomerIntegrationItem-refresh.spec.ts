import type { CustomerIntegration } from "@/types/integrations"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import CustomerIntegrationItem from "../CustomerIntegrationItem.vue"

vi.mock("@/api", () => ({ default: { integrations: {} } }))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useDialog: () => ({}),
	useMessage: () => ({})
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { template: "<i />" } }))

function integration(deployed: boolean): CustomerIntegration {
	return {
		customer_code: "ACME",
		id: 1,
		deployed,
		customer_name: "ACME Corp",
		integration_service_id: 14,
		integration_service_name: "Acronis",
		instance_name: null,
		integration_subscriptions: []
	}
}

function hasDeployButton(wrapper: ReturnType<typeof mount>) {
	return wrapper.findAll("button").some(b => b.text().trim() === "Deploy")
}

describe("an integration card after the list is read again", () => {
	it("shows the integration as deployed without a page reload", async () => {
		const wrapper = mount(CustomerIntegrationItem, {
			props: { integration: integration(false) },
			global: { stubs: { CustomerIntegrationMetaButton: true, CustomerIntegrationDetails: true } }
		})
		expect(hasDeployButton(wrapper)).toBe(true)
		expect(wrapper.text()).not.toContain("Deployed")

		// What the list does once Deploy succeeds: it reads the integrations again and hands the
		// card the same integration (same id, so the card is reused) now marked deployed.
		await wrapper.setProps({ integration: integration(true) })

		expect(wrapper.text()).toContain("Deployed")
		expect(hasDeployButton(wrapper)).toBe(false)
	})
})
