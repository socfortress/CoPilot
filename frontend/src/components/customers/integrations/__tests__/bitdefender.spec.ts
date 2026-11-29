import type { VNode } from "vue"
import type { CustomerIntegration } from "@/types/integrations"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import BitdefenderDeployResult from "../BitdefenderDeployResult.vue"
import CustomerIntegrationActions from "../CustomerIntegrationActions.vue"
import { authKeyPlaceholder, bitdefenderReceiverUrl } from "../utils"

const api = vi.hoisted(() => ({ bitdefenderProvision: vi.fn(), bitdefenderPushSettings: vi.fn() }))
const dialog = vi.hoisted(() => ({ warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }))
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))

vi.mock("@/api", () => ({ default: { integrations: api } }))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useDialog: () => dialog,
	useMessage: () => message
}))
// CodeSource highlights through a directive and Icon fetches its SVG: neither matters here.
vi.mock("@/components/common/CodeSource.vue", () => ({
	default: { props: ["code"], template: "<pre data-testid='code'>{{ code }}</pre>" }
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { template: "<i />" } }))

const RECEIVER = "https://firehose.example.com:3200/api"
const COMPOSE = "/opt/CoPilot/data/data/ACME_Corp/ACME_Corp_bitdefender_docker-compose.yml"

function bitdefender(
	deployed: boolean,
	keys: Record<string, string> = { WEBSERVER_HOSTNAME: "firehose.example.com", WEBSERVER_PORT: "3200" }
): CustomerIntegration {
	return {
		customer_code: "ACME",
		id: 1,
		deployed,
		customer_name: "ACME Corp",
		integration_service_id: 3,
		integration_service_name: "BitDefender",
		instance_name: null,
		integration_subscriptions: [
			{
				id: 1,
				customer_id: 1,
				integration_service_id: 3,
				integration_service: { id: 3, service_name: "BitDefender", auth_type: "API_KEY" },
				integration_auth_keys: Object.entries(keys).map(([auth_key_name, auth_value], index) => ({
					id: index + 1,
					auth_key_name,
					auth_value,
					subscription_id: 1
				}))
			}
		]
	}
}

function actions(integration: CustomerIntegration) {
	return mount(CustomerIntegrationActions, { props: { integration, hideDeleteButton: true } })
}

function findButton(wrapper: ReturnType<typeof actions>, label: string) {
	return wrapper.findAll("button").find(b => b.text().includes(label))
}

function button(wrapper: ReturnType<typeof actions>, label: string) {
	const found = findButton(wrapper, label)
	if (!found) throw new Error(`no ${label} button`)
	return found
}

/** The text a dialog's render function shows. */
function dialogText(options: { content: () => VNode }) {
	return mount({ render: options.content }).text()
}

describe("the Bitdefender helpers", () => {
	it("builds the URL GravityZone will push to as the backend does", () => {
		expect(bitdefenderReceiverUrl(bitdefender(true))).toBe(RECEIVER)
		expect(
			bitdefenderReceiverUrl(
				bitdefender(true, { WEBSERVER_HOSTNAME: " firehose.example.com ", WEBSERVER_PORT: "03200" })
			)
		).toBe(RECEIVER)
		expect(bitdefenderReceiverUrl(bitdefender(true, { WEBSERVER_HOSTNAME: "firehose.example.com" }))).toBeNull()
	})

	it("says what the host name and the ports are", () => {
		expect(authKeyPlaceholder("BitDefender", "WEBSERVER_HOSTNAME")).toContain("no https://")
		expect(authKeyPlaceholder("BitDefender", "WEBSERVER_PORT")).toContain("CoPilot host")
		expect(authKeyPlaceholder("BitDefender", "API_KEY")).toContain("Event Push Service")
	})
})

describe("the Bitdefender deploy result dialog", () => {
	it("gives the command to start the connector, the address GravityZone must reach and the next step", () => {
		const wrapper = mount(BitdefenderDeployResult, {
			props: { message: "Bitdefender provisioned.", composeFile: COMPOSE, receiverUrl: RECEIVER }
		})

		expect(wrapper.get("[data-testid='code']").text()).toBe(`docker compose -f ${COMPOSE} up -d`)
		expect(wrapper.get("[data-testid='bitdefender-receiver']").text()).toContain(RECEIVER)
		expect(wrapper.text()).toContain("Send to GravityZone")
	})

	it("shows every warning", () => {
		const wrapper = mount(BitdefenderDeployResult, {
			props: { message: "Bitdefender provisioned.", warnings: ["Graylog did not start the stream"] }
		})

		expect(wrapper.text()).toContain("Graylog did not start the stream")
	})
})

describe("the Bitdefender integration's actions", () => {
	beforeEach(() => {
		for (const fn of [...Object.values(api), ...Object.values(dialog), ...Object.values(message)]) fn.mockReset()
	})

	it("deploys without asking GravityZone, then says what to start", async () => {
		api.bitdefenderProvision.mockResolvedValue({
			data: {
				success: true,
				message: "Bitdefender provisioned.",
				compose_file: COMPOSE,
				receiver_url: RECEIVER,
				warnings: []
			}
		})
		const wrapper = actions(bitdefender(false))

		expect(findButton(wrapper, "Send to GravityZone")).toBeUndefined()
		await button(wrapper, "Deploy").trigger("click")
		await flushPromises()

		expect(api.bitdefenderProvision).toHaveBeenCalledWith("ACME", "BitDefender")
		expect(api.bitdefenderPushSettings).not.toHaveBeenCalled()
		expect(wrapper.emitted("deployed")).toHaveLength(1)
		const [options] = dialog.info.mock.calls[0]
		expect(options.title).toBe("Bitdefender deployed")
		expect(dialogText(options)).toContain(`docker compose -f ${COMPOSE} up -d`)
	})

	it("shows a deploy that needs a hand as a warning", async () => {
		api.bitdefenderProvision.mockResolvedValue({
			data: {
				success: true,
				message: "Bitdefender provisioned.",
				compose_file: COMPOSE,
				receiver_url: RECEIVER,
				warnings: ["start the stream"]
			}
		})
		await button(actions(bitdefender(false)), "Deploy").trigger("click")
		await flushPromises()

		expect(dialog.info).not.toHaveBeenCalled()
		expect(dialogText(dialog.warning.mock.calls[0][0])).toContain("start the stream")
	})

	it("sends the push settings only once confirmed, naming the address", async () => {
		api.bitdefenderPushSettings.mockResolvedValue({
			data: {
				success: true,
				message: `GravityZone saved the push settings: events go to ${RECEIVER}.`,
				receiver_url: RECEIVER
			}
		})
		const wrapper = actions(bitdefender(true))

		expect(findButton(wrapper, "Deploy")).toBeUndefined()
		await button(wrapper, "Send to GravityZone").trigger("click")

		const [confirm] = dialog.warning.mock.calls[0]
		expect(dialogText(confirm)).toContain(RECEIVER)
		expect(dialogText(confirm)).toContain("replacing any Event Push Service settings")
		expect(api.bitdefenderPushSettings).not.toHaveBeenCalled()

		confirm.onPositiveClick()
		await flushPromises()

		expect(api.bitdefenderPushSettings).toHaveBeenCalledWith("ACME")
		expect(message.success).toHaveBeenCalledWith(`GravityZone saved the push settings: events go to ${RECEIVER}.`, {
			duration: 8000
		})
	})

	it("shows GravityZone's reason in a dialog when it does not save them", async () => {
		api.bitdefenderPushSettings.mockRejectedValue({
			response: {
				status: 502,
				data: {
					success: false,
					message: "GravityZone did not answer within 40 seconds. GravityZone checks the connector first."
				}
			}
		})
		await button(actions(bitdefender(true)), "Send to GravityZone").trigger("click")
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()

		const [failure] = dialog.error.mock.calls[0]
		expect(failure.title).toBe("GravityZone did not save the push settings")
		expect(failure.content).toContain("did not answer within 40 seconds")
		expect(message.success).not.toHaveBeenCalled()
	})
})
