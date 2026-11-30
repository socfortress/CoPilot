import type { CustomerIntegration } from "@/types/integrations"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import CustomerIntegrationDetails from "../CustomerIntegrationDetails.vue"
import { isWriteOnlyAuthKey, READABLE_AUTH_KEYS, REDACTED_AUTH_VALUE } from "../utils"

const api = vi.hoisted(() => ({ updateIntegration: vi.fn() }))
const dialog = vi.hoisted(() => ({ warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }))
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))

vi.mock("@/api", () => ({ default: { integrations: api } }))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useDialog: () => dialog,
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { template: "<i />" } }))

const TYPED_SECRET = "a-new-client-secret"

function office365(): CustomerIntegration {
	// What the API returns: the secret already masked, the identifiers as stored.
	const keys: Record<string, string> = {
		TENANT_ID: "11111111-2222-3333-4444-555555555555",
		CLIENT_ID: "app-registration-id",
		CLIENT_SECRET: REDACTED_AUTH_VALUE
	}
	return {
		customer_code: "ACME",
		id: 1,
		deployed: false,
		customer_name: "ACME Corp",
		integration_service_id: 3,
		integration_service_name: "Office365",
		instance_name: null,
		integration_subscriptions: Object.entries(keys).map(([auth_key_name, auth_value], index) => ({
			id: index + 1,
			customer_id: 1,
			integration_service_id: 3,
			integration_service: { id: 3, service_name: "Office365", auth_type: "Wazuh" },
			integration_auth_keys: [{ id: index + 1, auth_key_name, auth_value, subscription_id: index + 1 }]
		}))
	}
}

function details() {
	return mount(CustomerIntegrationDetails, { props: { integration: office365() } })
}

function button(wrapper: ReturnType<typeof details>, label: string) {
	const found = wrapper.findAll("button").find(b => b.text().includes(label))
	if (!found) throw new Error(`no ${label} button`)
	return found
}

describe("which auth keys are write-only", () => {
	it("treats every integration's secrets as write-only", () => {
		for (const key of [
			"CLIENT_SECRET",
			"APP_KEY",
			"ACCESS_KEY",
			"SECRET_KEY",
			"API_KEY",
			"USER_KEY",
			"API_SECRET",
			"INTEGRATION_KEY",
			"PUBLIC_TOKEN",
			"PRIVATE_TOKEN",
			"BASIC_AUTH_PASSWORD",
			"SECRET_ACCESS_KEY",
			// The MDR server authenticates forwarded alerts by it.
			"COLLECTOR_UUID"
		]) {
			expect(isWriteOnlyAuthKey(key)).toBe(true)
		}
	})

	it("treats a key it does not know as write-only", () => {
		expect(isWriteOnlyAuthKey("SOME_FUTURE_TOKEN")).toBe(true)
	})

	it("reads back only identifiers and settings", () => {
		for (const key of READABLE_AUTH_KEYS) {
			expect(isWriteOnlyAuthKey(key)).toBe(false)
		}
		expect(READABLE_AUTH_KEYS).toContain("TENANT_ID")
		expect(READABLE_AUTH_KEYS).toContain("WEBSERVER_HOSTNAME")
	})
})

describe("an integration's write-only keys in its details", () => {
	beforeEach(() => {
		api.updateIntegration.mockReset()
		api.updateIntegration.mockResolvedValue({ data: { success: true, message: "updated", additional_info: null } })
	})

	it("shows the secret masked and the identifiers as they are", () => {
		const wrapper = details()

		expect(wrapper.text()).toContain(REDACTED_AUTH_VALUE)
		expect(wrapper.text()).toContain("11111111-2222-3333-4444-555555555555")
	})

	it("edits the secret in a password field that leaving alone keeps", async () => {
		const wrapper = details()
		await button(wrapper, "Edit").trigger("click")

		const secret = wrapper.findAll("input").find(input => input.attributes("type") === "password")
		expect(secret).toBeDefined()
		expect(wrapper.findAll("input").filter(input => input.attributes("type") === "password")).toHaveLength(1)

		await button(wrapper, "Submit").trigger("click")
		await flushPromises()

		const [[payload]] = api.updateIntegration.mock.calls
		const sent = Object.fromEntries(
			payload.integration_auth_keys.map((key: { auth_key_name: string; auth_value: string }) => [
				key.auth_key_name,
				key.auth_value
			])
		)
		// The placeholder goes back, which the backend reads as "keep the stored secret".
		expect(sent.CLIENT_SECRET).toBe(REDACTED_AUTH_VALUE)
	})

	it("never shows a secret just typed once it is saved", async () => {
		const wrapper = details()
		await button(wrapper, "Edit").trigger("click")

		const secret = wrapper.findAll("input").find(input => input.attributes("type") === "password")
		if (!secret) throw new Error("no password field for the secret")
		await secret.setValue(TYPED_SECRET)
		await button(wrapper, "Submit").trigger("click")
		await flushPromises()

		const [[payload]] = api.updateIntegration.mock.calls
		expect(payload.integration_auth_keys).toContainEqual({
			auth_key_name: "CLIENT_SECRET",
			auth_value: TYPED_SECRET
		})

		const [[updated]] = wrapper.emitted("updated") as [[CustomerIntegration]]
		const values = updated.integration_subscriptions.flatMap(s => s.integration_auth_keys.map(k => k.auth_value))
		expect(values).not.toContain(TYPED_SECRET)
		expect(values).toContain(REDACTED_AUTH_VALUE)

		await button(wrapper, "Back").trigger("click")
		expect(wrapper.text()).not.toContain(TYPED_SECRET)
	})
})
