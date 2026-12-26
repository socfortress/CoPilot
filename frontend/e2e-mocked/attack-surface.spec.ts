import type { BrowserContext, Route } from "@playwright/test"
import type { AttackSurfaceSettingsResponse, AttackSurfaceSettingsUpdate } from "../src/types/attack-surface"
import { expect, test } from "@playwright/test"
import {
	asset,
	assetDetail,
	counts,
	customer,
	event,
	exclusion,
	finding,
	fix,
	fixList,
	HOSTILE_TITLE,
	ref,
	seed,
	serviceDetail,
	settings,
	settingsResponse,
	unsavedResponse
} from "../src/components/attackSurface/__tests__/fixtures"
import { openCustomerSection } from "./customer-sections"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * External attack surface (#1468) in a real browser: the page's place in the URL (a customer opened from its
 * row, a service's drawer from its row, browser Back closing the drawer, then back to every customer), what a
 * scanned host sent shown as text with its hidden characters shown, the next window by the customer's clocks,
 * the Nmap notice, the customer's Attack Surface section switching scanning on only once the end customer's
 * approval is ticked, and a phone's width. Tenancy and the API are the backend's tests.
 */

const SITE = serviceDetail({
	asset: ref({ id: 7, kind: "dns_domain", value: "www.example.com" }),
	http: { scheme: "https", status_code: 200, title: HOSTILE_TITLE, server: "nginx/1.24.0" },
	scripts: [{ id: "http-title", outcome: "output", output: "Site: \u202Efdp.exe" }]
})

const ACME = customer({ next_window_at: "2026-12-22T04:00:00Z", timezone: "America/Argentina/Buenos_Aires" })

const GLOBEX = customer({
	customer_code: "GLOBEX",
	customer_name: "Globex",
	set_up: false,
	blocked_by: ["customer_off", "not_acknowledged"],
	last_scan: null,
	open_findings: counts(),
	candidates: 0,
	changes: 0
})

interface Mock {
	saves: AttackSurfaceSettingsUpdate[]
}

async function installAttackSurfaceMock(context: BrowserContext): Promise<Mock> {
	const mock: Mock = { saves: [] }
	let stored: AttackSurfaceSettingsResponse = unsavedResponse()
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })
	const ok = { success: true, message: "" }

	// Registered after the generic mock, so these run first; anything else falls back to it.
	await context.route(
		url => url.pathname.startsWith("/api/"),
		async route => {
			const url = new URL(route.request().url())
			const path = url.pathname.replace(/^\/api/, "")
			const method = route.request().method()

			if (path === "/attack_surface/runner") {
				return json(route, {
					...ok,
					problem: null,
					runner: {
						runner_version: "0.2.0",
						nmap_version: "7.993",
						running: 0,
						max_concurrent: 2,
						packet_budget: 2000,
						process_rate: 300,
						public_addresses: ["198.51.100.7"],
						warnings: []
					}
				})
			}
			if (path === "/attack_surface/global") {
				return json(route, { ...ok, scanning_enabled: true, updated_at: null, updated_by_username: null })
			}
			if (path === "/attack_surface/overview") {
				const codes = url.searchParams.getAll("customer_codes")
				const customers = [ACME, GLOBEX].filter(item => !codes.length || codes.includes(item.customer_code))
				return json(route, { ...ok, customers, changes_days: 7 })
			}
			if (path === "/attack_surface/fixes") return json(route, fixList([fix()]))
			if (path === "/attack_surface/assets") {
				const names = asset({ id: 7, kind: "dns_domain", value: "www.example.com", open_ports: 1, open_findings: counts() })
				return json(route, { ...ok, assets: [asset(), names], total: 2 })
			}
			if (path === "/attack_surface/services") return json(route, { ...ok, services: [SITE], total: 1 })
			if (path === "/attack_surface/findings") {
				const findings = url.searchParams.get("asset_id") ? [] : [finding()]
				return json(route, { ...ok, findings, total: findings.length, severities: counts({ high: findings.length }), rules: [] })
			}
			if (path === "/attack_surface/events") {
				const triaged = event({
					id: 2,
					kind: "triage_changed",
					actor_username: "admin",
					detail: { before: { status: "untriaged", assignee: null }, after: { status: "investigating", assignee: "admin" } }
				})
				return json(route, { ...ok, events: [triaged], more: false })
			}
			if (path === "/attack_surface/scans") return json(route, { ...ok, runs: [], more: false })
			if (path === "/attack_surface/ACME/services/2") return json(route, { ...ok, service: SITE })
			if (path === "/attack_surface/ACME/assets/7") {
				return json(route, { ...ok, asset: assetDetail({ ...SITE.asset, services: [SITE], findings: [] }) })
			}
			if (path === "/attack_surface/ACME/settings" && method === "GET") return json(route, stored)
			if (path === "/attack_surface/ACME/settings" && method === "PUT") {
				const body = route.request().postDataJSON() as AttackSurfaceSettingsUpdate
				mock.saves.push(body)
				stored = settingsResponse({
					settings: settings({
						enabled: body.enabled,
						version: body.expected_version + 1,
						extra_ports: body.extra_ports,
						acknowledgement: { text_version: 1, username: "admin", at: "2026-12-22T10:00:00Z" }
					})
				})
				return json(route, { ...stored, message: "Scan settings saved" })
			}
			if (path === "/attack_surface/ACME/seeds") {
				return json(route, { ...ok, seeds: [seed(), seed({ id: 2, kind: "range", value: "192.0.2.0/28" })], limit: 500, lookups_enabled: false })
			}
			if (path === "/attack_surface/ACME/exclusions") return json(route, { ...ok, exclusions: [exclusion()], limit: 500 })
			if (path === "/customers/ACME/full") {
				return json(route, {
					success: true,
					customer: { customer_code: "ACME", customer_name: "Acme Corp", contact_first_name: "A", contact_last_name: "B" }
				})
			}
			if (path === "/customers/ACME/sections/status") {
				return json(route, { ...ok, customer_code: "ACME", sections: { attack_surface: { on: stored.settings.enabled } } })
			}
			return route.fallback()
		}
	)
	return mock
}

test.describe("Attack Surface", () => {
	let mock: Mock

	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		mock = await installAttackSurfaceMock(context)
		await signIn(page)
	})

	test("a customer and a service open from their rows, Back closes the drawer, then returns to every customer", async ({ page }) => {
		await page.goto("/attack-surface")
		await expect(page.getByTestId("attack-surface-runner-version")).toHaveText("copilot-easm 0.2.0 · Nmap 7.993")
		const notice = page.getByTestId("attack-surface-nmap-notice")
		await expect(notice).toContainText("Port scanning by the Nmap Security Scanner")
		await expect(notice.locator("a")).toHaveAttribute("href", "https://nmap.org")
		await expect(page.getByTestId("attack-surface-row-GLOBEX")).toContainText("Not set up")
		await expect(page.getByTestId("attack-surface-row-ACME")).toContainText(
			"12/22/2026 01:00America/Argentina/Buenos Aires"
		)

		await page.getByTestId("attack-surface-row-ACME").click()
		await expect(page).toHaveURL(/customer=ACME/)
		await expect(page.getByTestId("attack-surface-customer-next")).toContainText("12/22/2026 01:00")
		await expect(page.getByTestId("attack-surface-fixes")).toContainText("Remote Desktop is open to the internet")

		const tabs = page.getByTestId("attack-surface-tabs")
		await tabs.getByText("Assets", { exact: true }).click()
		await expect(page.getByTestId("attack-surface-asset-1")).toContainText("192.0.2.10")
		await tabs.getByText("Services", { exact: true }).click()
		await expect(page).toHaveURL(/tab=services/)
		await page.getByTestId("attack-surface-service-2").click()
		await expect(page).toHaveURL(/service=2/)
		const web = page.getByTestId("attack-surface-service-web")
		await expect(web).toContainText("<img src=x onerror=alert(1)> Welcome ⟨U+202E⟩txt.exe")
		await expect(web.locator("img")).toHaveCount(0)
		await expect(page.getByTestId("attack-surface-service-scripts").locator("pre")).toHaveText("Site: ⟨U+202E⟩fdp.exe")
		expect(await page.evaluate(() => document.body.textContent?.includes("\u202E"))).toBe(false)

		await page.goBack()
		await expect(page).not.toHaveURL(/service=/)
		await expect(page.getByTestId("attack-surface-service-drawer")).toHaveCount(0)
		await expect(page).toHaveURL(/tab=services/)

		await page.goBack()
		await expect(page.getByTestId("attack-surface-overview")).toBeVisible()
		await expect(page).not.toHaveURL(/customer=/)
	})

	test("an admin switches a customer's scanning on only once the end customer's approval is ticked", async ({ page }) => {
		await page.goto("/customers/ACME")
		await openCustomerSection(page, "Attack Surface")
		const card = page.getByTestId("attack-surface-settings")
		await expect(card.getByTestId("attack-surface-settings-state")).toHaveText("Not set up")
		await expect(page.getByTestId("attack-surface-seeds")).toContainText("192.0.2.0/28")
		await expect(page.getByTestId("attack-surface-exclusions")).toContainText("A printer that falls over when scanned")

		await card.getByTestId("attack-surface-switch-on").click()
		const dialog = page.getByTestId("attack-surface-approval")
		await expect(dialog.getByTestId("attack-surface-approval-text")).toContainText("Always seek approval from the end customer")
		await expect(dialog).toContainText("Daily: every day from 01:00 for 6 hours")
		await expect(dialog.getByTestId("attack-surface-approval-submit")).toBeDisabled()

		await dialog.getByTestId("attack-surface-approval-confirm").click()
		await dialog.getByTestId("attack-surface-approval-submit").click()
		await expect.poll(() => mock.saves.length).toBe(1)
		expect(mock.saves[0]).toMatchObject({ expected_version: 0, enabled: true, acknowledge_text_version: 1 })
		await expect(dialog).toHaveCount(0)
		await expect(card.getByTestId("attack-surface-settings-state")).toHaveText("On")
		await expect(card.getByTestId("attack-surface-acknowledged")).toContainText("The end customer's approval was confirmed by admin")
	})

	test("at a phone's width nothing scrolls sideways", async ({ page }) => {
		await page.setViewportSize({ width: 360, height: 800 })
		for (const path of ["/attack-surface", "/attack-surface?customer=ACME", "/attack-surface?customer=ACME&tab=changes"]) {
			await page.goto(path)
			await expect(page.getByTestId("attack-surface-page")).toBeVisible()
			await page.waitForLoadState("networkidle")
			const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
			expect(overflow, path).toBeLessThanOrEqual(0)
		}
		await expect(page.getByTestId("attack-surface-changes")).toContainText("Untriaged → Investigating, assigned to admin")
	})
})
