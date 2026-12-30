import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { ALERT, ALERT_ID, ASSET, installMockBackend, signIn } from "./mock-backend"

/**
 * Text CoPilot didn't write, in a real browser: a log line of a monitored server (one web request is enough to
 * choose it), the name a portal user gives a case. Script in it must never run in the session of whoever reads
 * it. Each page shows it as text, and `window.ran` stays empty.
 */

const MARKUP = "<img src=x onerror=window.ran.push('x')>"
const LOG_LINE = `203.0.113.7 - - [27/Dec/2026:16:13:38 +0000] "GET /a?b=1&c=2 HTTP/1.1" 404 153 "-" "${MARKUP}"`
const CASE = {
	id: 7,
	case_name: `Test ${MARKUP}`,
	case_description: "",
	case_creation_time: "2026-12-24T08:00:00",
	case_status: "OPEN",
	assigned_to: null,
	customer_code: "ACME",
	alerts: [],
	comments: []
}

async function installUntrustedText(context: BrowserContext) {
	const json = (route: Route, body: object) =>
		route.fulfill({
			contentType: "application/json",
			body: JSON.stringify({ success: true, message: "", ...body })
		})

	await context.route(
		url => url.pathname.startsWith("/api/"),
		async route => {
			const path = new URL(route.request().url()).pathname.replace(/^\/api/, "")

			if (path === "/alerts/by-id") {
				const source = {
					id: "1",
					agent_name: "WEB-01",
					rule_description: "Web server 400 error code.",
					rule_level: 5,
					timestamp_utc: "2026-12-27T16:13:38Z",
					message: LOG_LINE,
					full_log: LOG_LINE
				}
				return json(route, { alert: { _id: "e1", _index: "wazuh-acme_1", _source: source } })
			}
			if (path === `/incidents/db_operations/alert/${ALERT_ID}`) return json(route, { alerts: [ALERT] })
			if (path === `/incidents/db_operations/alert/context/${ASSET.alert_context_id}`) {
				return json(route, {
					alert_context: { id: 7, source: "wazuh", context: { process_name: [], commandLine: LOG_LINE } }
				})
			}
			if (path === "/incidents/db_operations/case/7") return json(route, { cases: [CASE] })
			if (path === "/siem/dashboards/panel-data") {
				return json(route, {
					customer_code: "ACME",
					source_name: "Wazuh EDR",
					template: {
						title: "Web servers",
						description: "",
						panels: [
							{
								id: "agents",
								title: "Top user agents",
								type: "bar_h",
								w: 12,
								h: 260,
								lucene: "*",
								field: "user_agent"
							}
						]
					},
					panels: { agents: { labels: [MARKUP], data: [12] } }
				})
			}
			return route.fallback()
		}
	)
}

/** What the page's untrusted text has run, once an image that fails to load has had its turn. */
async function ran(page: Page) {
	return page.evaluate(async () => {
		await new Promise(resolve => {
			const image = new Image()
			image.onerror = resolve
			image.src = "/not-an-image"
		})
		return (window as unknown as { ran: string[] }).ran
	})
}

test.beforeEach(async ({ context, page }) => {
	await context.addInitScript(() => {
		;(window as unknown as { ran: string[] }).ran = []
	})
	await installMockBackend(context)
	await installUntrustedText(context)
	await signIn(page)
})

test("an event shows its log line as text", async ({ page }) => {
	await page.goto("/alerts/siem/alert/wazuh-acme_1/e1")
	const message = page.locator(".n-tab-pane", { hasText: "203.0.113.7" }).first()
	await expect(message).toBeAttached()
	expect(await ran(page)).toEqual([])

	await page.locator(".n-tabs-tab", { hasText: "Message" }).click()
	await expect(page.locator("pre.shiki", { hasText: "203.0.113.7" })).toHaveText(LOG_LINE)

	await page.locator(".n-tabs-tab", { hasText: "Details" }).click()
	const details = page.locator("pre.shiki", { hasText: "rule_description" })
	await expect(details).toContainText(JSON.stringify(LOG_LINE))
	expect(await ran(page)).toEqual([])
})

test("an alert's asset shows its context as text", async ({ page }) => {
	await page.goto(`/incident-management/alerts/${ALERT_ID}/assets/${ASSET.id}`)
	await page.locator(".n-tabs-tab", { hasText: "Context" }).click()
	await expect(page.locator("pre.shiki", { hasText: "commandLine" })).toContainText(JSON.stringify(LOG_LINE))
	expect(await ran(page)).toEqual([])
})

test("a dashboard names a bar in its tooltip as text", async ({ page }) => {
	await page.goto("/dashboards/1")
	await page.locator("canvas").first().hover()
	await expect(page.getByText(MARKUP)).toBeVisible()
	expect(await ran(page)).toEqual([])
})

test("deleting a case asks with its name as text", async ({ page }) => {
	await page.goto("/incident-management/cases/7")
	await page.getByRole("button", { name: "Delete", exact: false }).first().click()
	const dialog = page.locator(".n-dialog")
	await expect(dialog).toContainText(`Are you sure you want to delete the Case:7 - ${CASE.case_name} ?`)
	expect(await ran(page)).toEqual([])
	await dialog.getByRole("button", { name: "Cancel" }).click()
})
