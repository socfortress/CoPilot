import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { ALERT, ALERT_ID, ASSET, installMockBackend, signIn } from "./mock-backend"

/**
 * An alert asset's pop-up works on one agent: the one matched among the alert's own customer's agents. It
 * shows what the SOC recorded about that agent, and each request about it names the agent fully, since
 * another customer's agent can have the same id or host name.
 *
 * Which agent is matched, and what the API refuses, is `backend/tests/test_alert_asset_agent.py`'s and
 * `test_agent_files_shared_id.py`'s.
 */

const MATCHED = {
	asset_id: ASSET.id,
	asset_name: ASSET.asset_name,
	match: "hostname",
	match_pending: false,
	decides_priority: true,
	agent_id: ASSET.agent_id,
	hostname: ASSET.asset_name,
	customer_code: ASSET.customer_code,
	criticality: "Critical",
	role: "Domain controller",
	services: ["AD DS", "DNS"],
	owner: "IT Infrastructure",
	business_unit: "Corporate",
	notes: "Holds the FSMO roles.",
	tags: [{ key: "env", value: "prod" }],
	knowledge_roles: []
}

const UNMATCHED = {
	...MATCHED,
	match: "none",
	decides_priority: false,
	agent_id: null,
	hostname: null,
	customer_code: null,
	criticality: null,
	role: null,
	services: [],
	owner: null,
	business_unit: null,
	notes: null,
	tags: []
}

/** A Wazuh alert whose asset has this context; returns the requests about agents, as they were sent. */
async function installAlert(context: BrowserContext, assetContext: typeof MATCHED | typeof UNMATCHED) {
	const sent: string[] = []
	const json = (route: Route, body: object) =>
		route.fulfill({ contentType: "application/json", body: JSON.stringify({ success: true, message: "", ...body }) })

	await context.route(
		url => url.pathname.startsWith("/api/"),
		async route => {
			const url = new URL(route.request().url())
			const path = url.pathname.replace(/^\/api/, "")

			if (path === `/incidents/db_operations/alert/${ALERT_ID}`) {
				const asset = { ...ASSET, agent_id: assetContext.agent_id }
				return json(route, { alerts: [{ ...ALERT, source: "wazuh", assets: [asset] }] })
			}
			if (path === `/incidents/db_operations/alert/context/${ASSET.alert_context_id}`) {
				return json(route, { alert_context: { id: 7, source: "wazuh", context: { process_name: [] } } })
			}
			if (/^\/incidents\/db_operations\/alert\/\d+\/asset-context$/.test(path)) {
				return json(route, { assets: [assetContext] })
			}
			if (path.startsWith("/artifacts/hostname/") || path.startsWith("/artifacts/collect")) {
				sent.push(`${route.request().method()} ${path}${url.search}`)
				return json(route, {
					artifacts: [{ name: "Windows.System.Pslist", description: "" }],
					results: [],
					flow_id: "F.1"
				})
			}
			if (path === "/artifacts/artifact/Windows.System.Pslist") return json(route, { artifacts: [] })
			if (path.startsWith("/agent_data_store/")) {
				sent.push(`${route.request().method()} ${path}${url.search}`)
				return json(route, { data: [], total: 0 })
			}
			return route.fallback()
		}
	)
	return sent
}

/** From the alert's page: its Assets tab, then the asset's pop-up. */
async function openAsset(page: Page) {
	await page.goto(`/incident-management/alerts/${ALERT_ID}`)
	await page.locator(".n-tabs-tab", { hasText: "Assets" }).click({ timeout: 60_000 })
	await page.locator(".card-entity", { hasText: ASSET.index_name }).getByRole("button", { name: "View" }).click()
	return page.locator(".n-modal", { has: page.getByTestId("asset-agent") })
}

test.beforeEach(async ({ context, page }) => {
	await installMockBackend(context)
	await signIn(page)
})

test("the pop-up shows the agent's context, and every request names that agent", async ({ context, page }) => {
	const sent = await installAlert(context, MATCHED)
	const popup = await openAsset(page)

	const agent = popup.getByTestId("asset-agent")
	await expect(agent.getByRole("link", { name: ASSET.asset_name })).toHaveAttribute("href", `/agents/${ASSET.agent_id}`)
	await expect(agent.getByTestId("criticality-tag")).toHaveText("Critical")
	await expect(agent.getByTestId("alert-asset-role")).toHaveText("Domain controller")
	await expect(agent.getByTestId("alert-asset-tag")).toHaveText(["env=prod"])
	await expect(agent).toContainText("Owner: IT Infrastructure · Business unit: Corporate · Services: AD DS, DNS")
	await agent.getByRole("button", { name: "Notes" }).click()
	await expect(page.getByText("Holds the FSMO roles.")).toBeVisible()

	await popup.locator(".n-tabs-tab", { hasText: "Artifact Collection" }).click()
	await popup.locator(".artifacts-collect .n-base-selection").click()
	await page.locator(".n-base-select-option", { hasText: "Windows.System.Pslist" }).click()
	await popup.getByRole("button", { name: "Submit" }).click()

	await popup.locator(".n-tabs-tab", { hasText: "File Collection" }).click()
	await popup.getByPlaceholder("e.g., Users").fill("Users\\x.txt")
	await popup.getByPlaceholder("e.g., C:").fill("C:")
	await popup.getByRole("button", { name: "Collect File" }).click()
	await expect(popup.getByText("Collection Started", { exact: true })).toBeVisible()

	await popup.locator(".n-tabs-tab", { hasText: "Data Store" }).click()
	await expect(popup.getByText("No artifacts found")).toBeVisible()

	const byHost = `?agent_id=${ASSET.agent_id}&customer_code=${ASSET.customer_code}`
	const byId = `?customer_code=${ASSET.customer_code}&hostname=${ASSET.asset_name}`
	expect(sent).toEqual([
		`GET /artifacts/hostname/${ASSET.asset_name}${byHost}`,
		`POST /artifacts/collect${byHost}`,
		`POST /artifacts/collect/file/agent/${ASSET.agent_id}${byId}`,
		`GET /agent_data_store/agent/${ASSET.agent_id}/artifacts${byId}`
	])
})

test("an asset none of the customer's agents matches offers nothing to collect from", async ({ context, page }) => {
	const sent = await installAlert(context, UNMATCHED)
	const popup = await openAsset(page)

	await expect(popup.getByTestId("asset-agent")).toContainText("No agent of this customer matches this asset")
	await expect(popup.getByRole("button", { name: "Velociraptor Artifact Recommendation" })).toHaveCount(0)
	for (const tab of ["Artifact Collection", "File Collection", "Data Store"]) {
		await popup.locator(".n-tabs-tab", { hasText: tab }).click()
		await expect(popup.locator(".n-tabs-tab--active")).toHaveText(tab)
		// One: the tab before it has slid away.
		await expect(popup.locator(".n-empty:visible")).toHaveText([/^No agent of this customer matches this asset/])
	}
	expect(sent).toEqual([])
	// Its card on the alert links no agent either.
	await page.keyboard.press("Escape")
	await expect(page.locator(".card-entity", { hasText: ASSET.index_name })).not.toContainText("Agent")
})
