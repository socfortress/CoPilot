import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * The Connectors page in sections (#1392): Core SIEM, SOCFortress and Third-party, each connector's state in
 * words, filters by state, search, links to one card or one section, a logo for every connector, and a save
 * that says what the check after it found. `E2E_SHOTS=<dir>` saves the page in both themes.
 */

const LEGACY = "Legacy Provisioning"

interface Seed {
	name: string
	url?: string
	verified?: boolean
	description?: string
	extra?: string
	accepts?: "api_key" | "username_password" | "host_only" | "file"
}

const SEED: Seed[] = [
	{ name: "Wazuh-Indexer", accepts: "username_password" },
	{ name: "Wazuh-Manager", accepts: "username_password" },
	{ name: "Graylog", accepts: "username_password", verified: false },
	{ name: "Shuffle" },
	{
		name: "Velociraptor",
		accepts: "file",
		url: "",
		verified: false,
		description: "Make sure you have generated the api file first."
	},
	{ name: "Sublime" },
	{ name: "InfluxDB", extra: "SOCFORTRESS,telegraf" },
	{ name: "Grafana", accepts: "username_password" },
	{
		name: "Wazuh Worker Provisioning",
		accepts: "host_only",
		description:
			"Make sure you have deployed the Wazuh Worker Provisioning Application provided by SOCFortress: https://github.com/socfortress/Customer-Provisioning-Worker"
	},
	{ name: "Event Shipper", accepts: "host_only", extra: "12201" },
	{ name: "HAProxy Provisioning", accepts: "host_only", url: "", verified: false },
	{ name: "VirusTotal" },
	{ name: "Portainer", accepts: "username_password", extra: "2", verified: false },
	{ name: "Graylog-Network", accepts: "username_password" },
	{ name: "Resend", extra: "alerts@example.com" },
	{ name: "Talon" },
	{
		name: "OpenCTI",
		url: "",
		verified: false,
		description:
			"Set the URL to the platform address (e.g. http://opencti:8080) and the API key to an OpenCTI user's API token."
	},
	{ name: "SOCFortress UBA" },
	{
		name: "Talon Phoenix",
		url: "",
		verified: false,
		description:
			"Set the URL to Phoenix on CoPilot's Docker network (e.g. http://talon-analyst-phoenix:6006) and the API key to a Phoenix VIEWER user's key."
	},
	// A row this version doesn't know: a retired connector before startup deletes it, say.
	{
		name: LEGACY,
		accepts: "host_only",
		description: "Connection to Legacy Provisioning."
	}
]

function connectors() {
	return SEED.map((seed, index) => {
		const accepts = seed.accepts ?? "api_key"
		const url = seed.url ?? "https://service.internal"
		return {
			id: index + 1,
			connector_name: seed.name,
			connector_type: "3",
			connector_url: url,
			connector_last_updated: "2026-12-01T09:00:00",
			connector_username: accepts === "username_password" ? "admin" : null,
			connector_password: accepts === "username_password" ? "not-a-real-password" : null,
			// A file connector's stored file path, once one was uploaded.
			connector_api_key:
				accepts === "api_key" ? "not-a-real-key" : accepts === "file" ? "file-keys/api.config.yaml" : null,
			connector_description: seed.description ?? `Connection to ${seed.name}.`,
			connector_supports: "Not specified.",
			connector_configured: true,
			connector_verified: seed.verified ?? !!url,
			connector_enabled: false,
			connector_accepts_host_only: accepts === "host_only",
			connector_accepts_api_key: accepts === "api_key",
			connector_accepts_username_password: accepts === "username_password",
			connector_accepts_file: accepts === "file",
			connector_accepts_extra_data: seed.extra !== undefined || seed.name === "OpenCTI",
			connector_extra_data: seed.extra ?? null,
			history_logs: []
		}
	})
}

async function installConnectorsMock(context: BrowserContext) {
	const saves: { id: string; body: unknown }[] = []
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })

	await context.route(
		url => url.pathname.startsWith("/api/connectors"),
		async route => {
			const path = new URL(route.request().url()).pathname.replace(/^\/api/, "")
			const method = route.request().method()
			if (path === "/connectors" && method === "GET") {
				return json(route, {
					success: true,
					message: "Connectors fetched successfully",
					connectors: connectors()
				})
			}
			const put = /^\/connectors\/(\d+)$/.exec(path)
			if (put && method === "PUT") {
				saves.push({ id: put[1], body: route.request().postDataJSON() })
				const connector = connectors()[Number(put[1]) - 1]
				return json(route, {
					success: true,
					message: "Connector saved, but the check failed: 401 Unauthorized",
					connector: { ...connector, connector_verified: false }
				})
			}
			return route.fallback()
		}
	)
	return saves
}

async function open(context: BrowserContext, page: Page, query = "") {
	await installMockBackend(context)
	const saves = await installConnectorsMock(context)
	await signIn(page)
	await page.goto(`/connectors${query}`)
	await expect(page.locator("[data-connector]").first()).toBeVisible()
	return saves
}

function card(page: Page, name: string) {
	return page.locator(`[data-connector="${name}"]`)
}

async function setTheme(page: Page, theme: "light" | "dark") {
	await page.evaluate(dark => {
		const app = (document.querySelector("#app") as unknown as { __vue_app__: any }).__vue_app__
		const store = app.config.globalProperties.$pinia._s.get("theme")
		if (dark) store.setThemeDark()
		else store.setThemeLight()
	}, theme === "dark")
	await page.waitForTimeout(400)
}

async function shot(page: Page, name: string) {
	const dir = process.env.E2E_SHOTS
	if (!dir) return
	// The app scrolls inside its own layout, so a full-page shot is the viewport: make it tall.
	const size = page.viewportSize()
	await page.setViewportSize({ width: 1440, height: 2000 })
	await page.waitForTimeout(500)
	await page.screenshot({ path: `${dir}/${name}.png` })
	if (size) await page.setViewportSize(size)
}

test.describe("connectors page", () => {
	test("three sections in order, Other for a connector the catalog doesn't know, states in words", async ({
		context,
		page
	}) => {
		await open(context, page)

		await expect(page.locator("section[data-section] h2")).toHaveText([
			"Core SIEM",
			"SOCFortress",
			"Third-party",
			"Other"
		])
		await expect(page.getByTestId("section-count")).toHaveText([
			"7 of 11 verified",
			"3 of 5 verified",
			"3 of 3 verified",
			"1 of 1 verified"
		])
		await expect(page.locator("section[data-section=core] [data-connector]")).toHaveCount(11)
		await expect(card(page, LEGACY)).toBeVisible()

		await expect(card(page, "Talon Phoenix").getByTestId("connector-state")).toHaveText("Not set up")
		await expect(card(page, "Graylog").getByTestId("connector-state")).toHaveText("Not verified")
		await expect(card(page, "Talon").getByTestId("connector-state")).toHaveText("Verified")
		// Velociraptor takes a file, not a URL: without a URL it is set up once its file is there.
		await expect(card(page, "Velociraptor").getByTestId("connector-state")).toHaveText("Not verified")
		await expect(card(page, "InfluxDB").getByTestId("connector-setting")).toHaveText(
			"Organization, bucket: SOCFORTRESS,telegraf"
		)

		await setTheme(page, "light")
		await shot(page, "connectors-light")
		await setTheme(page, "dark")
		await shot(page, "connectors-dark")
	})

	test("every catalog connector's logo loads; one it doesn't know gets the placeholder", async ({
		context,
		page
	}) => {
		await open(context, page)

		const logos = page.locator("[data-connector] [data-testid=connector-logo] img")
		await expect(logos).toHaveCount(SEED.length)
		const broken = await logos.evaluateAll(
			(images, legacy) =>
				images
					.map(image => image as HTMLImageElement)
					.filter(image => image.closest("[data-connector]")?.getAttribute("data-connector") !== legacy)
					.filter(
						image => !image.complete || image.naturalWidth === 0 || image.src.endsWith("img-not-found.svg")
					)
					.map(image => image.closest("[data-connector]")?.getAttribute("data-connector")),
			LEGACY
		)
		expect(broken).toEqual([])

		// No file is named after it, so the tile shows the placeholder rather than a broken image.
		const legacy = card(page, LEGACY).locator("[data-testid=connector-logo] img")
		await expect(legacy).toHaveAttribute("src", /img-not-found\.svg$/)
		await expect.poll(() => legacy.evaluate(image => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
	})

	test("filters by state and searches", async ({ context, page }) => {
		await open(context, page)

		const notSetUp = page.locator('[data-filter="not-set-up"]')
		await expect(notSetUp).toContainText("3")
		await notSetUp.click()
		await expect(notSetUp).toHaveAttribute("aria-pressed", "true")
		await expect(page.locator("[data-connector]")).toHaveCount(3)
		await notSetUp.click()
		await expect(page.locator("[data-connector]")).toHaveCount(SEED.length)

		await page.getByRole("textbox", { name: "Search connectors" }).fill("graylog")
		await expect(page.locator("[data-connector]")).toHaveText([/Graylog/, /Graylog-Network/, /Event Shipper/])
		await page.getByRole("textbox", { name: "Search connectors" }).fill("nothing like it")
		await page.getByTestId("connectors-clear").click()
		await expect(page.locator("[data-connector]")).toHaveCount(SEED.length)
	})

	test("a link to one connector scrolls to its card and highlights it", async ({ context, page }) => {
		await open(context, page, "?connector=Talon%20Phoenix")

		const target = card(page, "Talon Phoenix")
		await expect(target.locator(".card-entity")).toHaveClass(/highlighted/)
		await expect(target).toBeInViewport()
		await expect(page.locator(".card-entity.highlighted")).toHaveCount(1)
	})

	test("a link to a section scrolls to it", async ({ context, page }) => {
		await page.setViewportSize({ width: 1440, height: 700 })
		await open(context, page, "?section=third-party")

		await expect(page.locator("section[data-section=third-party] h2")).toBeInViewport()
	})

	test("the dialog shows the setup notes, and a save says what the check found", async ({ context, page }) => {
		const saves = await open(context, page)

		await card(page, "Talon Phoenix").getByTestId("connector-set-up").click()
		const notes = page.getByTestId("connector-setup-notes")
		await expect(notes).toContainText("Set the URL to Phoenix")
		await expect(notes.locator("code")).toHaveText(["http://talon-analyst-phoenix:6006"])
		await expect(notes.locator("a")).toHaveCount(0)
		await page.getByRole("button", { name: "Cancel" }).click()

		await card(page, "Wazuh Worker Provisioning").getByTestId("connector-edit").click()
		await expect(page.getByTestId("connector-setup-notes").locator("a")).toHaveAttribute(
			"href",
			"https://github.com/socfortress/Customer-Provisioning-Worker"
		)
		await page.getByRole("button", { name: "Cancel" }).click()

		await card(page, "Graylog").getByTestId("connector-edit").click()
		await page.getByTestId("connector-save").click()
		await expect(page.getByText("Connector saved, but the check failed: 401 Unauthorized")).toBeVisible()
		expect(saves).toEqual([
			{
				id: "3",
				body: {
					connector_url: "https://service.internal",
					connector_username: "admin",
					connector_password: "not-a-real-password"
				}
			}
		])
	})

	test("on a 360 px phone the cards take one column and nothing scrolls sideways", async ({ context, page }) => {
		await page.setViewportSize({ width: 360, height: 780 })
		await open(context, page)

		const noSidewaysScroll = () =>
			page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)
		expect(await noSidewaysScroll()).toBe(true)
		const first = await card(page, "Wazuh-Indexer").boundingBox()
		const second = await card(page, "Wazuh-Manager").boundingBox()
		expect(second?.y ?? 0).toBeGreaterThan(first?.y ?? 0)
		expect(second?.x).toBe(first?.x)
	})
})
