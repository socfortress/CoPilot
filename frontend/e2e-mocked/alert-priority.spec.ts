import type { BrowserContext, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { ALERT, ALERT_ID, ASSET, installMockBackend, signIn } from "./mock-backend"

/**
 * #1412 — an alert's priority, P1 (act first) to P5, from its severity and the criticality of the agents
 * its assets are: the alert list shows it before the severity and sorts and filters by it (the filter in
 * the URL), and the alert page gives the reason in its header while the asset card marks the asset that
 * decided it.
 *
 * The backend here filters and sorts the way CoPilot does; how CoPilot works the priority out, and what
 * stays out of a scoped or tag-restricted analyst's list, is `backend/tests/test_alert_priority.py`'s.
 */

type Priority = "P1" | "P2" | "P3" | "P4" | "P5"

function listed(id: number, name: string, severity: string, priority: Priority, change: "raised" | "lowered" | null, reason: string) {
	return {
		...ALERT,
		id,
		alert_name: name,
		severity,
		priority,
		priority_change: change,
		asset_criticality: change === "raised" ? "Critical" : change === "lowered" ? "Low" : null,
		priority_reason: reason,
		assets: []
	}
}

const ALERTS = [
	listed(103, "Brute force on kiosk", "High", "P3", "lowered", "Lowered from P2 (High severity): kiosk-3 is a Low asset."),
	listed(102, "Malware on the domain controller", "High", "P1", "raised", "Raised from P2 (High severity): WIN-DC01 is a Critical asset."),
	listed(101, "Port scan", "Medium", "P3", null, "P3 from Medium severity; scanner's criticality isn't set.")
]

const PAGE_ALERT = {
	...ALERT,
	severity: "High",
	priority: "P1",
	priority_change: "raised",
	asset_criticality: "Critical",
	priority_reason: `Raised from P2 (High severity): ${ASSET.asset_name} is a Critical asset.`
}

async function installPriorityBackend(context: BrowserContext) {
	const queries: URLSearchParams[] = []
	const json = (route: Route, body: unknown) =>
		route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })

	await context.route(
		url => url.pathname.startsWith("/api/incidents/db_operations/"),
		async route => {
			const url = new URL(route.request().url())
			const path = url.pathname.replace(/^\/api/, "")
			if (path === "/incidents/db_operations/alerts" || path === "/incidents/db_operations/alerts/filter") {
				queries.push(url.searchParams)
				const wanted = url.searchParams.getAll("priority")
				let alerts = ALERTS.filter(alert => !wanted.length || wanted.includes(alert.priority))
				if (url.searchParams.get("sort_by") === "priority") {
					alerts = [...alerts].sort((a, b) => a.priority.localeCompare(b.priority) || b.id - a.id)
				}
				return json(route, {
					success: true,
					message: "",
					alerts,
					total: ALERTS.length,
					total_filtered: alerts.length,
					open: ALERTS.length,
					in_progress: 0,
					closed: 0,
					pending_customer: 0
				})
			}
			if (path === `/incidents/db_operations/alert/${ALERT_ID}`) {
				return json(route, { success: true, message: "", alerts: [PAGE_ALERT] })
			}
			if (path === `/incidents/db_operations/alert/${ALERT_ID}/asset-context`) {
				return json(route, {
					success: true,
					message: "",
					assets: [
						{
							asset_id: ASSET.id,
							asset_name: ASSET.asset_name,
							match: "agent_id",
							match_pending: false,
							decides_priority: true,
							agent_id: ASSET.agent_id,
							hostname: ASSET.asset_name,
							criticality: "Critical",
							role: "Domain controller",
							services: [],
							owner: null,
							business_unit: null,
							notes: null,
							tags: [],
							knowledge_roles: []
						}
					]
				})
			}
			return route.fallback()
		}
	)
	return queries
}

test.describe("alert priority", () => {
	test("the list shows each alert's priority before its severity, and sorts and filters by it", async ({ context, page }) => {
		await installMockBackend(context)
		const queries = await installPriorityBackend(context)
		await signIn(page)

		await page.goto("/incident-management/alerts")
		const badges = page.getByTestId("alert-priority-badge")
		await expect(badges).toHaveCount(3)
		await expect(badges.first()).toContainText("Priority")
		await expect(badges.first().getByTestId("priority-tag")).toHaveAttribute("data-priority", "P3")
		await expect(badges.first().getByTestId("priority-change")).toHaveAttribute(
			"aria-label",
			"Lowered one step by its assets' criticality"
		)
		await expect(badges.first().locator("xpath=following-sibling::*[1]")).toContainText("Severity")
		// The reason is a hover away.
		await badges.first().hover()
		await expect(page.getByText("Lowered from P2 (High severity): kiosk-3 is a Low asset.")).toBeVisible()

		// Newest first by default, then Priority: P1 first, newest first within each.
		await page.getByTestId("alerts-sort").click()
		await page.locator(".n-base-select-option", { hasText: /^Priority$/ }).click()
		await expect.poll(() => queries.at(-1)?.get("sort_by")).toBe("priority")
		await expect(badges.first().getByTestId("priority-tag")).toHaveAttribute("data-priority", "P1")
		await expect(badges.nth(1).getByTestId("priority-tag")).toHaveAttribute("data-priority", "P3")
		expect(queries.at(-1)?.get("order")).toBe("desc")

		// The filter comes from the URL and stays in it.
		await page.goto("/incident-management/alerts?priority=P3")
		await expect.poll(() => queries.at(-1)?.getAll("priority")).toEqual(["P3"])
		await expect(badges).toHaveCount(2)
		await expect(page.getByTestId("alerts-filter-priority")).toContainText("P3")
		expect(new URL(page.url()).searchParams.getAll("priority")).toEqual(["P3"])
	})

	test("the alert page says why, and the asset card marks the asset that decided it", async ({ context, page }) => {
		await installMockBackend(context)
		await installPriorityBackend(context)
		await signIn(page)

		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		const header = page.getByTestId("alert-priority")
		await expect(header.getByTestId("priority-tag")).toHaveAttribute("data-priority", "P1")
		await expect(page.getByTestId("alert-priority-reason")).toHaveText(
			`Raised from P2 (High severity): ${ASSET.asset_name} is a Critical asset.`
		)
		await expect(page.getByTestId("alert-asset-decides-priority")).toHaveText("Raised the priority")
	})
})
