import type { Connector } from "@/types/connectors"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import ConfigForm from "../ConfigForm"

const update = vi.fn()
const upload = vi.fn()
const toast = { success: vi.fn(), warning: vi.fn(), error: vi.fn() }

vi.mock("@/api", () => ({
	default: {
		connectors: {
			update: (...args: unknown[]) => update(...args),
			upload: (...args: unknown[]) => upload(...args)
		}
	}
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => toast
}))

const OPENCTI_NOTES =
	"Set the URL to the platform address (e.g. http://opencti:8080) and the API key to a token. See https://docs.opencti.io/latest/ for details. Run `opencti-setup` first."

function openCti(overrides: Partial<Connector> = {}): Connector {
	return {
		id: 17,
		connector_name: "OpenCTI",
		connector_type: "7",
		connector_url: "https://opencti.internal:8080",
		connector_api_key: "token-one",
		connector_last_updated: "2026-12-01T09:00:00",
		connector_description: OPENCTI_NOTES,
		connector_supports: "Not specified.",
		connector_configured: true,
		connector_verified: true,
		connector_accepts_api_key: true,
		connector_accepts_host_only: false,
		connector_accepts_file: false,
		connector_accepts_username_password: false,
		connector_accepts_extra_data: true,
		connector_extra_data: "",
		connectionSuccessful: false,
		name: "OpenCTI",
		history_logs: [],
		...overrides
	}
}

function render(connector: Connector) {
	return mount(ConfigForm, { props: { connector } })
}

/** Rendered with the connector's values in the form, as the dialog is by the time anyone clicks Save. */
async function opened(connector: Connector) {
	const wrapper = render(connector)
	await flushPromises()
	return wrapper
}

beforeEach(() => {
	update.mockReset()
	upload.mockReset()
	Object.values(toast).forEach(fn => fn.mockReset())
})

/** The connector dialog (#1392). */
describe("connector dialog", () => {
	it("shows the setup notes as text, links and code, never as markup", () => {
		const wrapper = render(openCti())
		const notes = wrapper.get("[data-testid=connector-setup-notes]")

		const links = notes.findAll("a")
		expect(links.map(link => link.attributes("href"))).toEqual(["https://docs.opencti.io/latest/"])
		expect(links[0].attributes("target")).toBe("_blank")
		expect(links[0].attributes("rel")).toBe("noopener noreferrer")
		// An example address names a host on the deployment's network: shown, not linked.
		expect(notes.findAll("code").map(code => code.text())).toEqual(["http://opencti:8080", "opencti-setup"])
		expect(notes.text()).toContain("for details.")
	})

	it("renders markup in a description as text", () => {
		const wrapper = render(openCti({ connector_description: '<img src=x onerror="alert(1)"> plain' }))
		const notes = wrapper.get("[data-testid=connector-setup-notes]")

		expect(notes.find("img").exists()).toBe(false)
		expect(notes.text()).toContain("<img src=x")
	})

	it("names the connector's extra setting", () => {
		const influx = openCti({
			connector_name: "InfluxDB",
			connector_description: "Connection to InfluxDB.",
			connector_extra_data: "SOCFORTRESS,telegraf"
		})
		expect(render(influx).text()).toContain("Organization, bucket")
		expect(render(openCti()).text()).toContain("Public URL (for links)")
	})

	it("saves with a PUT even when the row says it was never configured, and says it verified", async () => {
		update.mockResolvedValue({
			data: { success: true, message: "Connector saved and verified.", connector: { connector_verified: true } }
		})
		const wrapper = await opened(openCti({ connector_configured: false }))

		await wrapper.get("[data-testid=connector-save]").trigger("click")
		await flushPromises()

		expect(update).toHaveBeenCalledWith(17, {
			connector_url: "https://opencti.internal:8080",
			connector_api_key: "token-one",
			connector_extra_data: ""
		})
		expect(toast.success).toHaveBeenCalledWith("Connector saved and verified.")
		expect(wrapper.emitted("close")).toEqual([[true]])
	})

	it("says the check failed, and why, when the new settings don't work", async () => {
		update.mockResolvedValue({
			data: {
				success: true,
				message: "Connector saved, but the check failed: AUTH_REQUIRED",
				connector: { connector_verified: false }
			}
		})
		const wrapper = await opened(openCti())

		await wrapper.get("[data-testid=connector-save]").trigger("click")
		await flushPromises()

		expect(toast.success).not.toHaveBeenCalled()
		expect(toast.warning).toHaveBeenCalledWith("Connector saved, but the check failed: AUTH_REQUIRED", {
			duration: 10000
		})
		expect(wrapper.emitted("close")).toEqual([[true]])
	})

	it("shows the API's reason when the save is refused", async () => {
		update.mockRejectedValue({ response: { status: 500, data: { detail: "Failed to update the connector" } } })
		const wrapper = await opened(openCti())

		await wrapper.get("[data-testid=connector-save]").trigger("click")
		await flushPromises()

		expect(toast.error).toHaveBeenCalledWith("Failed to update the connector.")
		expect(wrapper.emitted("close")).toEqual([[false]])
	})
})
