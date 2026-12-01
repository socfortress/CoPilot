import type { Connector } from "@/types/connectors"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive } from "vue"
import { routeLocationKey } from "vue-router"
import { CONNECTOR_CATALOG } from "../catalog"
import ConnectorsList from "../ConnectorsList.vue"

const getAll = vi.fn()
const verify = vi.fn()

vi.mock("@/api", () => ({
	default: {
		connectors: {
			getAll: (...args: unknown[]) => getAll(...args),
			verify: (...args: unknown[]) => verify(...args),
			update: vi.fn(),
			upload: vi.fn()
		}
	}
}))
vi.mock("@/composables/useOpenCTIAvailability", () => ({ useOpenCTIAvailability: () => ({ refresh: vi.fn() }) }))

function connector(name: string, index: number, overrides: Partial<Connector> = {}): Connector {
	return {
		id: index + 1,
		connector_name: name,
		connector_type: "3",
		connector_url: "https://service.internal",
		connector_last_updated: "2026-12-01T09:00:00",
		connector_description: `Connection to ${name}.`,
		connector_supports: "Not specified.",
		connector_configured: true,
		connector_verified: true,
		connector_accepts_api_key: true,
		connector_accepts_host_only: false,
		connector_accepts_file: false,
		connector_accepts_username_password: false,
		connector_accepts_extra_data: false,
		connectionSuccessful: false,
		name,
		history_logs: [],
		...overrides
	}
}

const NOT_SET_UP = new Set(["Talon Phoenix", "OpenCTI", "HAProxy Provisioning"])
const NOT_VERIFIED = new Set(["Graylog", "Portainer"])

// Seed order, as the API answers it: related connectors far apart.
const SEED_ORDER = [
	"Wazuh-Indexer",
	"Wazuh-Manager",
	"Graylog",
	"Shuffle",
	"Velociraptor",
	"Sublime",
	"InfluxDB",
	"Grafana",
	"Wazuh Worker Provisioning",
	"Event Shipper",
	"HAProxy Provisioning",
	"VirusTotal",
	"Portainer",
	"Graylog-Network",
	"Resend",
	"Talon",
	"OpenCTI",
	"SOCFortress UBA",
	"Talon Phoenix"
]

function seeded(): Connector[] {
	return SEED_ORDER.map((name, index) =>
		connector(name, index, {
			connector_verified: !NOT_SET_UP.has(name) && !NOT_VERIFIED.has(name),
			connector_url: NOT_SET_UP.has(name) ? "" : "https://service.internal"
		})
	)
}

const route = reactive<{ query: Record<string, string> }>({ query: {} })
const scrolled: Element[] = []

function render() {
	const Host = defineComponent({ render: () => h(NMessageProvider, () => h(ConnectorsList)) })
	return mount(Host, {
		attachTo: document.body,
		global: { stubs: { Icon: true }, provide: { [routeLocationKey as symbol]: route } }
	})
}

function cardNames(wrapper: ReturnType<typeof render>) {
	return wrapper.findAll("[data-connector]").map(card => card.attributes("data-connector"))
}

beforeEach(() => {
	getAll.mockReset().mockResolvedValue({ data: { success: true, message: "", connectors: seeded() } })
	verify.mockReset()
	route.query = {}
	scrolled.length = 0
	Element.prototype.scrollIntoView = function (this: Element) {
		scrolled.push(this)
	}
})

afterEach(() => {
	document.body.replaceChildren()
})

/** The Connectors page (#1392). */
describe("connectors page", () => {
	it("groups the connectors into the three sections, in catalog order, with their counts", async () => {
		const wrapper = render()
		await flushPromises()

		const sections = wrapper.findAll("section[data-section]")
		expect(sections.map(section => section.find("h2").text())).toEqual(["Core SIEM", "SOCFortress", "Third-party"])
		expect(sections.map(section => section.get("[data-testid=section-count]").text())).toEqual([
			"8 of 11 verified",
			"3 of 5 verified",
			"3 of 3 verified"
		])
		expect(cardNames(wrapper)).toEqual(CONNECTOR_CATALOG.map(entry => entry.name))
		wrapper.unmount()
	})

	it("says each connector's state in words and offers the action that state needs", async () => {
		const wrapper = render()
		await flushPromises()

		const card = (name: string) => wrapper.get(`[data-connector="${name}"]`)
		expect(card("Talon Phoenix").get("[data-testid=connector-state]").text()).toBe("Not set up")
		expect(card("Talon Phoenix").find("[data-testid=connector-set-up]").exists()).toBe(true)
		expect(card("Talon Phoenix").find("[data-testid=connector-edit]").exists()).toBe(false)

		expect(card("Graylog").get("[data-testid=connector-state]").text()).toBe("Not verified")
		expect(card("Graylog").find("[data-testid=connector-verify]").exists()).toBe(true)
		expect(card("Graylog").find("[data-testid=connector-edit]").exists()).toBe(true)

		expect(card("Talon").get("[data-testid=connector-state]").text()).toBe("Verified")
		expect(card("Talon").find("[data-testid=connector-verify]").exists()).toBe(false)
		expect(card("Talon").find("[data-testid=connector-edit]").exists()).toBe(true)
		wrapper.unmount()
	})

	it("filters by state from the counts, and a second click shows everything again", async () => {
		const wrapper = render()
		await flushPromises()

		const filter = (key: string) => wrapper.get(`[data-filter="${key}"]`)
		expect(filter("not-set-up").text()).toContain("3")

		await filter("not-set-up").trigger("click")
		expect(cardNames(wrapper)).toEqual(["OpenCTI", "Talon Phoenix", "HAProxy Provisioning"])
		expect(filter("not-set-up").attributes("aria-pressed")).toBe("true")
		expect(filter("all").attributes("aria-pressed")).toBe("false")
		// A section with nothing left hides; the counts still describe the whole section.
		expect(wrapper.find("section[data-section=third-party]").exists()).toBe(false)
		expect(wrapper.get("section[data-section=core] [data-testid=section-count]").text()).toBe("8 of 11 verified")

		await filter("not-set-up").trigger("click")
		expect(cardNames(wrapper)).toHaveLength(SEED_ORDER.length)
		wrapper.unmount()
	})

	it("searches, and offers to show everything when nothing matches", async () => {
		const wrapper = render()
		await flushPromises()

		const search = wrapper.get("[data-testid=connectors-search] input")
		await search.setValue("graylog")
		expect(cardNames(wrapper)).toEqual(["Graylog", "Graylog-Network", "Event Shipper"])

		await search.setValue("no such connector")
		expect(cardNames(wrapper)).toEqual([])
		await wrapper.get("[data-testid=connectors-clear]").trigger("click")
		expect(cardNames(wrapper)).toHaveLength(SEED_ORDER.length)
		wrapper.unmount()
	})

	it("follows ?connector= to the card, whatever was filtered, and highlights it", async () => {
		route.query = { connector: "talon" }
		const wrapper = render()
		await flushPromises()

		const talon = wrapper.get('[data-connector="Talon"]')
		expect(talon.find(".card-entity").classes()).toContain("highlighted")
		expect(scrolled).toEqual([talon.element])
		expect(wrapper.findAll(".card-entity.highlighted")).toHaveLength(1)

		// A later link, while the page is open and filtered, still reaches its card.
		await wrapper.get('[data-filter="not-set-up"]').trigger("click")
		route.query = { connector: "Resend" }
		await flushPromises()
		expect(cardNames(wrapper)).toHaveLength(SEED_ORDER.length)
		expect(scrolled.at(-1)).toBe(wrapper.get('[data-connector="Resend"]').element)
		wrapper.unmount()
	})

	it("follows ?section= to the section", async () => {
		route.query = { section: "third-party" }
		const wrapper = render()
		await flushPromises()

		expect(scrolled).toEqual([wrapper.get("section[data-section=third-party]").element])
		wrapper.unmount()
	})

	it("ignores a link to a connector that isn't there", async () => {
		route.query = { connector: "Nope" }
		const wrapper = render()
		await flushPromises()

		expect(scrolled).toEqual([])
		expect(wrapper.findAll(".card-entity.highlighted")).toHaveLength(0)
		wrapper.unmount()
	})

	it("verifies a connector and reads the list again", async () => {
		verify.mockResolvedValue({ data: { success: true, message: "Graylog connection successful" } })
		const wrapper = render()
		await flushPromises()

		await wrapper.get('[data-connector="Graylog"] [data-testid=connector-verify]').trigger("click")
		await flushPromises()

		expect(verify).toHaveBeenCalledWith(3)
		expect(getAll).toHaveBeenCalledTimes(2)
		wrapper.unmount()
	})
})
