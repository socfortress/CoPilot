import type { CustomerIntegration } from "@/types/integrations"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import CustomerIntegrationActions from "../CustomerIntegrationActions.vue"

const api = vi.hoisted(() => ({ acronisProvision: vi.fn() }))
const dialog = vi.hoisted(() => ({ warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }))
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))

vi.mock("@/api", () => ({ default: { integrations: api } }))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useDialog: () => dialog,
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { template: "<i />" } }))

function acronis(deployed: boolean): CustomerIntegration {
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

function deployButton(integration: CustomerIntegration) {
	const wrapper = mount(CustomerIntegrationActions, { props: { integration, hideDeleteButton: true } })
	return { wrapper, button: wrapper.findAll("button").find(b => b.text().includes("Deploy")) }
}

describe("deploying the Acronis integration", () => {
	beforeEach(() => {
		vi.clearAllMocks()
	})

	it("offers Deploy until the integration is deployed", () => {
		expect(deployButton(acronis(false)).button).toBeDefined()
		expect(deployButton(acronis(true)).button).toBeUndefined()
	})

	it("deploys the customer's integration and says so", async () => {
		api.acronisProvision.mockResolvedValue({
			data: { success: true, message: "Acronis integration provisioned successfully." }
		})
		const { wrapper, button } = deployButton(acronis(false))
		if (!button) throw new Error("no Deploy button")

		await button.trigger("click")
		await flushPromises()

		expect(api.acronisProvision).toHaveBeenCalledWith("ACME")
		expect(message.success).toHaveBeenCalledWith("Acronis integration provisioned successfully.")
		expect(wrapper.emitted("deployed")).toHaveLength(1)
	})
})
