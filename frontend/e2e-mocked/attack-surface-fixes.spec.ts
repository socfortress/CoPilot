import type { BrowserContext, Page, Route } from "@playwright/test"
import type { AttackSurfaceFix } from "../src/types/attack-surface"
import { expect, test } from "@playwright/test"
import {
	assetDetail,
	customer,
	exposedAgent,
	fix,
	fixList,
	fixPlace,
	fixSoftware,
	HOSTILE_TITLE,
	ref,
	serviceDetail,
	softwareFix,
	vulnerability
} from "../src/components/attackSurface/__tests__/fixtures"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * What to fix first (#1468) in a real browser: the list of every customer narrowed to the most urgent, a row opened to
 * its reasons, one of its ports opened from it and Back to the list as it was, down to where it was scrolled to, a
 * vulnerability followed to its finding on the agent, and a phone's width. What is ranked how is the backend's tests.
 */

const LONG = "a-server-with-a-name-that-is-far-too-long-for-any-column.internal.example.com"

const NGINX = softwareFix()

/** On CISA's list, and used by ransomware: with both tags, the longest row there is. */
const EXPLOITED = softwareFix({
	id: 12,
	start: "P1",
	basis: "kev",
	epss: 0.0004,
	software: fixSoftware({
		names: ["Example Mail Gateway"],
		version: "15.02.1544.004",
		packages: [{ name: "example-mail-gateway", version: "15.02.1544.004" }],
		kev: 1,
		listed: [
			vulnerability({ cve: "CVE-2026-100234", epss: 0.0004, kev: { added: "2026-12-18", ransomware: true } })
		],
		listed_by: "kev"
	}),
	places: [fixPlace({ service_id: 12, port: 25, severity: null, evidence: null, opened_at: null })],
	places_total: 1
})

const RDP = fix({
	customer_code: "GLOBEX",
	customer_name: "Globex",
	agents: [{ agent: exposedAgent({ hostname: LONG, criticality: "Critical" }), state: "matched" }],
	facing: exposedAgent({ hostname: LONG, criticality: "Critical" }),
	places: [fixPlace({ triage_assignee: "ana" })]
})

/** On ports without number, somebody's already, and with what a hostile host calls itself. */
const TLS = fix({
	id: 9,
	priority: "P4",
	start: "P3",
	severity: "medium",
	change: "lowered",
	criticality: "Low",
	rule: "weak_tls",
	title: "The service offers outdated encryption",
	triage: { untriaged: 9, investigating: 202, not_ours: 3 },
	agents: [
		{ agent: exposedAgent({ agent_id: "020", hostname: "file-01", criticality: "Low" }), state: "matched" },
		{ agent: exposedAgent({ agent_id: "021", hostname: HOSTILE_TITLE, criticality: "Low" }), state: "matched" },
		{ agent: exposedAgent({ agent_id: "022", hostname: "file-03", criticality: "Low" }), state: "matched" }
	],
	agents_total: 3,
	places: [443, 8443, 9443].map(port =>
		fixPlace({
			service_id: port,
			port,
			asset: ref({
				id: port,
				kind: "dns_domain",
				value: `a-very-long-name-of-a-website-${port}.shop.example.com`
			}),
			severity: "medium",
			evidence: { port, offers: ["TLS 1.0", "TLS 1.1"] },
			triage_status: "investigating",
			triage_assignee: "rita"
		})
	),
	places_total: 214
})

async function installBackend(context: BrowserContext, listed: () => AttackSurfaceFix[]) {
	const asked: URLSearchParams[] = []
	const json = (route: Route, body: object) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ success: true, message: "", ...body })
		})

	await context.route(
		url => url.pathname.startsWith("/api/"),
		async route => {
			const url = new URL(route.request().url())
			const path = url.pathname.replace(/^\/api/, "")
			if (path === "/attack_surface/runner") return json(route, { problem: null, runner: null })
			if (path === "/attack_surface/global")
				return json(route, { scanning_enabled: true, updated_at: null, updated_by_username: null })
			if (path === "/attack_surface/overview") {
				return json(route, {
					customers: [customer(), customer({ customer_code: "GLOBEX", customer_name: "Globex" })],
					changes_days: 7
				})
			}
			if (path === "/attack_surface/fixes") {
				asked.push(url.searchParams)
				const codes = url.searchParams.getAll("customer_codes")
				const priorities = url.searchParams.getAll("priority")
				const theirs = listed().filter(one => !codes.length || codes.includes(one.customer_code))
				const shown = theirs.filter(one => !priorities.length || priorities.includes(one.priority))
				return json(route, { ...fixList(theirs, { unknown_ports: 3 }), fixes: shown, total: shown.length })
			}
			const opened = /^\/attack_surface\/(?:ACME|GLOBEX)\/services\/(\d+)$/.exec(path)
			if (opened) return json(route, { service: serviceDetail({ id: Number(opened[1]) }) })
			if (path.endsWith("/assets/1")) return json(route, { asset: assetDetail() })
			if (path === "/vulnerabilities/search") {
				const found = {
					cve_id: url.searchParams.get("cve_id"),
					severity: "High",
					title: "nginx",
					agent_name: "web-01",
					agent_id: "014",
					customer_code: "ACME",
					package_name: "nginx",
					package_version: "1.24.0-2ubuntu7",
					base_score: 7.5,
					epss_score: "0.042"
				}
				return json(route, { vulnerabilities: [found], total_count: 1 })
			}
			return route.fallback()
		}
	)
	return asked
}

function row(page: Page, one: { kind: string; id: number }) {
	return page.getByTestId(`attack-surface-fix-${one.kind}-${one.id}`)
}

test.describe("what to fix first", () => {
	let asked: URLSearchParams[]
	let listed: AttackSurfaceFix[]

	test.beforeEach(async ({ context, page }) => {
		listed = [EXPLOITED, NGINX, RDP, TLS]
		await installMockBackend(context)
		asked = await installBackend(context, () => listed)
		await signIn(page)
	})

	test("the most urgent of every customer, one opened to its reasons, its port, and back to the list as it was", async ({
		page
	}) => {
		await page.goto("/attack-surface")
		await page.getByTestId("attack-surface-views").getByText("Fix first", { exact: true }).click()
		await expect(page).toHaveURL(/view=fixes/)
		await expect(page.locator("[data-testid^=attack-surface-fix-] > button")).toHaveCount(4)
		await expect(row(page, RDP)).toContainText("Globex")
		await expect(row(page, EXPLOITED)).toContainText("Known exploited")
		await expect(page.getByTestId("attack-surface-fixes-notes")).toContainText("3 of the 12 open ports")

		await page.getByTestId("attack-surface-fixes-P1").click()
		await expect(row(page, RDP)).toHaveCount(0)
		await row(page, NGINX)
			.getByRole("button", { name: /NGINX 1\.24\.0 is vulnerable/ })
			.click()
		await expect(page.getByTestId("attack-surface-fix-reasons").locator("li")).toHaveText([
			"Starts at P2: one of its vulnerabilities is likelier than most to be exploited in the next 30 days (EPSS 4.2%).",
			"Raised one step: web-01 is Critical."
		])

		await page.getByTestId("attack-surface-fix-place-4").click()
		await expect
			.poll(() => Object.fromEntries(new URL(page.url()).searchParams))
			.toEqual({ view: "fixes", customer: "ACME", service: "4" })
		await expect(page.getByTestId("attack-surface-service-drawer")).toBeVisible()
		const reads = asked.length
		await page.goBack()
		await expect(page.getByTestId("attack-surface-service-drawer")).toHaveCount(0)
		await expect(page.getByTestId("attack-surface-fix-reasons")).toBeVisible()
		await expect(page.getByTestId("attack-surface-fixes-P1")).toHaveAttribute("aria-pressed", "true")
		await expect(row(page, RDP)).toHaveCount(0)
		await expect.poll(() => asked.length).toBeGreaterThan(reads)
		expect(asked.at(-1)?.getAll("priority")).toEqual(["P1"])

		await page.getByRole("link", { name: "CVE-2026-1001" }).click()
		await expect(page).toHaveURL(/\/agents\/vulnerability-overview\/web-01\/CVE-2026-1001\?.*agent=014/)
		await expect(page.getByText("Package Information")).toBeVisible()
	})

	test("a look at a port far down leads back to it, in the list of every customer and in a customer's own", async ({
		page
	}) => {
		listed = [...Array.from({ length: 22 }, (_, index) => fix({ id: 100 + index })), NGINX]
		const port = page.getByTestId("attack-surface-fix-place-4")
		const drawer = page.getByTestId("attack-surface-service-drawer")
		const scrolled = () =>
			page.evaluate(() =>
				Math.max(...[...document.querySelectorAll(".n-scrollbar-container")].map(one => one.scrollTop))
			)
		const look = async () => {
			await row(page, NGINX)
				.getByRole("button", { name: /NGINX 1\.24\.0 is vulnerable/ })
				.click()
			await port.click()
			await expect(drawer).toBeVisible()
			// The page behind goes to its top meanwhile.
			await expect(port).not.toBeInViewport()
			await expect.poll(scrolled).toBe(0)
		}

		await page.goto("/attack-surface?view=fixes")
		await look()
		await page.goBack()
		await expect(drawer).toHaveCount(0)
		await expect(port).toBeInViewport()

		await page.goto("/attack-surface?customer=ACME")
		await look()
		await page.keyboard.press("Escape")
		await expect(drawer).toHaveCount(0)
		await expect(port).toBeInViewport()
		// And stays there.
		await page.waitForTimeout(700)
		await expect(port).toBeInViewport()
	})

	test("at a phone's width nothing scrolls sideways, opened rows included", async ({ page }) => {
		await page.setViewportSize({ width: 360, height: 800 })
		for (const path of ["/attack-surface?view=fixes", "/attack-surface?customer=ACME"]) {
			await page.goto(path)
			const rows = page.locator("[data-testid^=attack-surface-fix-] > button")
			await expect(rows).toHaveCount(path.includes("customer") ? 3 : 4)
			if (path.includes("view")) await expect(row(page, RDP).getByText("ana", { exact: true })).toBeVisible()
			for (const one of await rows.all()) await one.click()
			await expect(page.getByTestId("attack-surface-fix-detail")).toHaveCount(await rows.count())
			await expect(row(page, EXPLOITED).getByText("Ransomware", { exact: true })).toBeVisible()
			const overflow = await page.evaluate(
				() => document.documentElement.scrollWidth - document.documentElement.clientWidth
			)
			expect(overflow, path).toBeLessThanOrEqual(0)
			// The list cuts off what is wider than itself, which the page doesn't notice.
			const cutOff = await page.getByTestId("attack-surface-fixes").evaluate(list => {
				const { right } = list.getBoundingClientRect()
				return [...list.querySelectorAll("*")]
					.filter(one => one.getBoundingClientRect().right > right + 1)
					.map(one => one.outerHTML.slice(0, 160))
			})
			expect(cutOff, path).toEqual([])
		}
		expect(await page.evaluate(() => document.body.textContent?.includes("\u202E"))).toBe(false)
	})
})
