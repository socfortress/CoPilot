import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * #1414: a Wazuh agent id is unique per manager only, so two customers' agents can both be #001. The
 * agent list keeps them apart: selecting one selects that one, the bulk delete sends it by its id,
 * customer and host name, and a card's Delete names its customer and host name.
 *
 * What CoPilot then deletes (that agent's row and its own child rows, never the other's) is
 * `backend/tests/test_agent_deletion_shared_id.py`'s and `backend/tests/e2e/agent_id_keys_mysql_e2e.py`'s.
 */

interface Target {
	agent_id: string
	customer_code?: string | null
	hostname?: string
}

function agent(agentId: string, customerCode: string, hostname: string) {
	return {
		agent_id: agentId,
		hostname,
		ip_address: "10.0.0.5",
		os: "Windows Server 2022",
		label: customerCode,
		criticality: null,
		critical_asset: false,
		wazuh_last_seen: "2026-12-01T10:00:00",
		velociraptor_id: null,
		velociraptor_last_seen: "2026-12-01T10:00:00",
		wazuh_agent_version: "4.9.0",
		wazuh_agent_status: "disconnected",
		velociraptor_agent_version: "0.7.1",
		customer_code: customerCode,
		quarantined: false
	}
}

/** The agents in memory; a delete takes the one agent its target names, as CoPilot does. */
async function installAgentsBackend(context: BrowserContext) {
	let agents = [agent("001", "ACME", "web-01"), agent("001", "GLOBEX", "db-01"), agent("002", "ACME", "laptop-7")]
	const deletes: { method: string; path: string; query: Record<string, string>; body: unknown }[] = []
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })
	const named = (target: Target) =>
		agents.filter(
			a =>
				a.agent_id === target.agent_id &&
				(!target.customer_code || a.customer_code === target.customer_code) &&
				(!target.hostname || a.hostname === target.hostname)
		)

	await context.route(
		url => url.pathname.startsWith("/api/agents"),
		async route => {
			const request = route.request()
			const url = new URL(request.url())
			const path = url.pathname.replace(/^\/api/, "")
			const method = request.method()

			if (path === "/agents" && method === "GET") return json(route, { success: true, message: "", agents })
			if (path === "/agents/asset-context/summaries")
				return json(route, { success: true, message: "", summaries: [] })
			if (path === "/agents/asset-context/options") {
				return json(route, {
					success: true,
					message: "",
					roles: [],
					services: [],
					owners: [],
					business_units: [],
					tags: []
				})
			}
			if (path === "/agents/bulk/delete" && method === "POST") {
				const body = request.postDataJSON() as { agents: Target[] }
				deletes.push({ method, path, query: {}, body })
				const results = body.agents.map(target => {
					const found = named(target)
					const deleted = found.length === 1
					if (deleted) agents = agents.filter(a => a !== found[0])
					return {
						agent_id: target.agent_id,
						customer_code: target.customer_code ?? null,
						hostname: target.hostname ?? null,
						success: deleted,
						message: deleted ? "Agent deleted successfully" : "Agent not found or access denied"
					}
				})
				const successful = results.filter(r => r.success).length
				return json(route, {
					success: successful === results.length,
					message: `Bulk deletion completed: ${successful} successful, ${results.length - successful} failed`,
					total_requested: results.length,
					successful_deletions: successful,
					failed_deletions: results.length - successful,
					results
				})
			}
			const single = path.match(/^\/agents\/([^/]+)\/delete$/)
			if (single && method === "DELETE") {
				const query = Object.fromEntries(url.searchParams)
				deletes.push({ method, path, query, body: null })
				const found = named({ agent_id: single[1] ?? "", ...query })
				if (found.length > 1)
					return json(route, { success: false, message: "More than one of your agents has the id" }, 409)
				if (!found.length) return json(route, { success: false, message: "Agent not found" }, 404)
				agents = agents.filter(a => a !== found[0])
				return json(route, { success: true, message: `Agent ${single[1]} deleted successfully` })
			}
			return route.fallback()
		}
	)
	return { deletes }
}

function card(page: Page, hostname: string) {
	return page.locator(".agents-list .card-entity").filter({ hasText: hostname })
}

const hostnames = (page: Page) => page.locator(".agents-list .text-lg.font-bold")

test.describe("two customers' agents with one Wazuh id (#1414)", () => {
	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		await signIn(page)
	})

	test("selecting one selects that one, and the bulk delete sends it by customer and host name", async ({
		context,
		page
	}) => {
		const backend = await installAgentsBackend(context)
		await page.goto("/agents")
		await expect(hostnames(page)).toHaveText(["web-01", "db-01", "laptop-7"], { timeout: 60_000 })

		await card(page, "db-01").locator(".n-checkbox").click()
		await expect(card(page, "db-01").locator(".n-checkbox")).toHaveClass(/n-checkbox--checked/)
		await expect(card(page, "web-01").locator(".n-checkbox")).not.toHaveClass(/n-checkbox--checked/)
		await page.getByTestId("agents-select").click()
		await page.getByTestId("agents-bulk-delete").click()

		const modal = page.locator(".n-modal").filter({ hasText: "Bulk Delete Agents" })
		await expect(modal.getByTestId("selected-agent")).toHaveCount(1)
		await expect(modal.getByTestId("selected-agent")).toContainText("db-01 (001)")
		await modal.getByRole("button", { name: "Delete Agents" }).click()
		await page.getByLabel("type the number of agents to delete").fill("1")
		await page.getByRole("button", { name: "Confirm Delete" }).click()

		const results = page.locator(".n-modal").filter({ hasText: "Deletion Results" })
		await expect(results).toContainText("db-01")
		await expect(results).toContainText("GLOBEX")
		expect(backend.deletes).toEqual([
			{
				method: "POST",
				path: "/agents/bulk/delete",
				query: {},
				body: { agents: [{ agent_id: "001", customer_code: "GLOBEX", hostname: "db-01" }] }
			}
		])
		await results.getByRole("button", { name: "Close", exact: true }).click()
		await expect(hostnames(page)).toHaveText(["web-01", "laptop-7"])
	})

	test("a card's Delete names its customer and host name", async ({ context, page }) => {
		const backend = await installAgentsBackend(context)
		await page.goto("/agents")
		await expect(hostnames(page)).toHaveText(["web-01", "db-01", "laptop-7"], { timeout: 60_000 })

		await card(page, "db-01").getByRole("button", { name: "Delete" }).click()
		const dialog = page.locator(".n-dialog").filter({ hasText: "Are you sure you want to delete the Agent" })
		await expect(dialog.locator("strong")).toHaveText("db-01")
		await dialog.getByRole("button", { name: "Yes I'm sure" }).click()

		await expect(hostnames(page)).toHaveText(["web-01", "laptop-7"])
		expect(backend.deletes).toEqual([
			{
				method: "DELETE",
				path: "/agents/001/delete",
				query: { customer_code: "GLOBEX", hostname: "db-01" },
				body: null
			}
		])
	})
})
