import type { BrowserContext, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { ALERT, ALERT_ID, ASSET, installMockBackend, signIn } from "./mock-backend"
import {
	UBA_ALERT,
	UBA_ALERT_ID,
	UBA_ENTITY,
	UBA_ENTITY_KEY,
	UBA_ENTITY_NAME,
	UBA_RISK_HISTORY,
	UBA_TIMELINE
} from "./uba-fixtures"

/**
 * The UBA alert and entity pages, reached from the CoPilot incident alert UBA raised: its
 * "user behavior" links open the pages (not the /uba drawers), the alert's page leads to its
 * entity's, and browser back retraces the way. What is asserted is the URL each step lands on
 * and the header the page shows for it.
 */

const CUSTOMER = ALERT.customer_code

async function installUbaMock(context: BrowserContext) {
	const json = (route: Route, body: unknown) =>
		route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })

	// Registered after the generic mock, so these run first; anything else falls back to it.
	await context.route(
		url => url.pathname.startsWith("/api/"),
		async route => {
			const path = new URL(route.request().url()).pathname.replace(/^\/api/, "")
			const ubaBase = `/uba/${CUSTOMER}`

			if (path === `/incidents/db_operations/alert/${ALERT_ID}`) {
				return json(route, {
					success: true,
					alerts: [{ ...ALERT, source: "uba", alert_name: `UBA: ${UBA_ENTITY_NAME}` }]
				})
			}
			if (path === `/incidents/db_operations/alert/context/${ASSET.alert_context_id}`) {
				return json(route, {
					success: true,
					alert_context: {
						id: ASSET.alert_context_id,
						source: "uba",
						context: {
							uba_alert_id: UBA_ALERT_ID,
							uba_entity_key: UBA_ENTITY_KEY,
							uba_entity_name: UBA_ENTITY_NAME
						}
					}
				})
			}
			if (path === `${ubaBase}/alerts/${UBA_ALERT_ID}`) return json(route, UBA_ALERT)
			if (path === `${ubaBase}/entity`) return json(route, UBA_ENTITY)
			if (path === `${ubaBase}/entity/risk-history`) return json(route, UBA_RISK_HISTORY)
			if (path === `${ubaBase}/entity/timeline`) return json(route, UBA_TIMELINE)
			return route.fallback()
		}
	)
}

test.describe("UBA alert and entity pages", () => {
	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		await installUbaMock(context)
		await signIn(page)
	})

	test("an admin can unlink the local account from its incorrect owner on a computer", async ({ page }) => {
		const host = "host:041"
		const account = {
			id: "9007199254740993",
			type: "local",
			value: "laptop-07\\alex",
			identity_id: UBA_ENTITY_KEY,
			display_name: UBA_ENTITY_NAME,
			source: "observed",
			confidence: 1,
			last_seen: null
		}
		await page.route(`**/api/uba/${CUSTOMER}/entity?*`, route => {
			const owner = new URL(route.request().url()).searchParams.get("entity_key")
			return route.fulfill({
				json:
					owner === host
						? {
								...UBA_ENTITY,
								entity_key: host,
								entity_type: "host",
								entity_name: "LAPTOP-07",
								identity: null,
								host: { name: "LAPTOP-07", agent_id: "041", groups: [], reporting: "reporting" },
								host_accounts: [account]
							}
						: {
								...UBA_ENTITY,
								identity: {
									...UBA_ENTITY.identity,
									aliases: [account, { ...UBA_ENTITY.identity.aliases[0], id: "42" }]
								}
							}
			})
		})
		const submitted: { owner: string | null; body: unknown }[] = []
		await page.route(`**/api/uba/${CUSTOMER}/identities/unlink?*`, route => {
			submitted.push({
				owner: new URL(route.request().url()).searchParams.get("identity_id"),
				body: route.request().postDataJSON()
			})
			return route.fulfill({ status: 202, json: { success: true, status: "queued" } })
		})
		await page.goto(`/uba/${CUSTOMER}/entities/${encodeURIComponent(host)}`)
		await page.getByRole("button", { name: "Correct link" }).click()
		const dialog = page.getByRole("dialog")
		await expect(dialog).toContainText(account.value)
		await expect(dialog).toContainText(UBA_ENTITY_NAME)
		await dialog.getByRole("button", { name: "Unlink", exact: true }).click()
		await expect(dialog).toBeHidden()
		expect(submitted).toEqual([{ owner: UBA_ENTITY_KEY, body: { alias_ids: [account.id], into: null } }])
	})

	test("the incident alert opens the UBA alert's page, which opens its entity's", async ({ page }) => {
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)

		const alertLink = page.getByTestId("alert-uba-alert-link")
		await expect(alertLink).toHaveAttribute("href", `/uba/${CUSTOMER}/alerts/${UBA_ALERT_ID}`)
		await alertLink.click()

		await expect(page).toHaveURL(new RegExp(`/uba/${CUSTOMER}/alerts/${UBA_ALERT_ID}$`))
		const hero = page.getByTestId("uba-detail-hero")
		await expect(hero.getByTestId("uba-drawer-kind")).toHaveText(/UBA alert/i)
		await expect(hero.getByTestId("uba-drawer-title")).toHaveText(UBA_ENTITY_NAME)
		await expect(page.getByTestId("uba-detail-customer")).toHaveText(CUSTOMER)

		await page.getByTestId("uba-alert-entity").click()
		await expect(page).toHaveURL(new RegExp(`/uba/${CUSTOMER}/entities/${UBA_ENTITY_KEY}$`))
		await expect(hero.getByTestId("uba-drawer-kind")).toHaveText(/Entity/i)
		await expect(hero.getByTestId("uba-drawer-title")).toHaveText(UBA_ENTITY_NAME)

		await page.goBack()
		await expect(page).toHaveURL(new RegExp(`/uba/${CUSTOMER}/alerts/${UBA_ALERT_ID}$`))
		await page.goBack()
		await expect(page).toHaveURL(new RegExp(`/incident-management/alerts/${ALERT_ID}$`))
	})

	test("the entity link goes straight to the entity's page", async ({ page }) => {
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		const entityLink = page.getByTestId("alert-uba-entity-link")
		await expect(entityLink).toContainText(UBA_ENTITY_NAME)
		await entityLink.click()

		await expect(page).toHaveURL(new RegExp(`/uba/${CUSTOMER}/entities/${UBA_ENTITY_KEY}$`))
		await expect(page.getByTestId("uba-detail-hero").getByTestId("uba-drawer-title")).toHaveText(UBA_ENTITY_NAME)
	})

	test("shows the same opening score and source evidence on the incident and UBA alert", async ({ page }) => {
		const detail = `**/api/uba/${CUSTOMER}/alerts/${UBA_ALERT_ID}`
		const rule = "process.first_seen_on_host"
		const score = {
			prior_risk: 221.58,
			added_points: 20,
			opening_risk: 241.58,
			trigger_rule_id: "wazuh:23505",
			top_contributors: [{ rule_id: rule, points: 75, evidence: ["source-1", "source-2"] }]
		}
		await page.route(detail, async route => {
			await route.fulfill({
				json: {
					...UBA_ALERT,
					alert: { ...UBA_ALERT.alert, risk: score.opening_risk, opening_score: score }
				}
			})
		})
		await page.route(`${detail}/evidence?*`, async route => {
			await route.fulfill({
				json: {
					alert_id: UBA_ALERT_ID,
					rule_id: rule,
					events: [
						{
							gl2_message_id: "source-1",
							index: "wazuh-demo",
							timestamp: "2026-11-13T14:00:00Z",
							source: { gl2_message_id: "source-1", message: "Process started" }
						}
					],
					missing: ["source-2"],
					note: null
				}
			})
		})

		async function checkOpening() {
			const panel = page.getByTestId("uba-opening-score")
			await expect(panel.locator("dd")).toHaveText(["221.58", "20", "241.58"])
			await expect(panel.getByText(rule)).toBeVisible()
			const evidenceRequest = page.waitForRequest(request =>
				new URL(request.url()).pathname.endsWith("/evidence")
			)
			await panel.getByRole("button", { name: "Show events (2)" }).click()
			expect(new URL((await evidenceRequest).url()).searchParams.get("rule_id")).toBe(rule)
			await expect(panel.getByText(/wazuh-demo/)).toBeVisible()
			await expect(panel.getByText("source-2")).toBeVisible()
		}
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		await checkOpening()
		await page.getByTestId("alert-uba-alert-link").click()
		await expect(page).toHaveURL(new RegExp(`/uba/${CUSTOMER}/alerts/${UBA_ALERT_ID}$`))
		await checkOpening()
	})
})
