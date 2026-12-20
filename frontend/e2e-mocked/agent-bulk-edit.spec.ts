import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * #1430 — editing many agents at once: search, "Select all", choose the changes, review them, apply.
 *
 * The backend here keeps 60 agents in memory and answers a review as CoPilot does for the changes these
 * tests make (a criticality and a role). What CoPilot refuses, and that the edit writes exactly what the
 * review said, is `backend/tests/test_agent_bulk_edit.py`'s.
 */

interface Agent {
	agent_id: string
	hostname: string
	customer_code: string
	criticality: string | null
	role: string | null
	[key: string]: unknown
}

interface EditBody {
	agents: { agent_id: string; customer_code: string; hostname: string }[]
	changes: { criticality?: string | null; role?: string | null; tags?: unknown }
	only_missing: boolean
	review?: string
}

function agent(id: number, customerCode: string, hostname: string, os: string, criticality: string | null): Agent {
	return {
		agent_id: String(id).padStart(3, "0"),
		hostname,
		ip_address: "10.0.0.5",
		os,
		label: customerCode,
		criticality,
		role: null,
		critical_asset: criticality === "Critical",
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

const FIELDS = ["criticality", "role"] as const

async function installAgentsBackend(context: BrowserContext) {
	const agents = [
		...Array.from({ length: 57 }, (_, i) => agent(i + 1, "ACME", `ws-${i + 1}`, "Windows 11 Pro", null)),
		agent(58, "ACME", "laptop-cfo", "Windows 11 Pro", "Critical"),
		agent(59, "ACME", "dc-01", "Windows Server 2022", "Critical"),
		agent(1, "GLOBEX", "db-01", "Ubuntu 24.04", "High")
	]
	const edits: EditBody[] = []
	/** Changes with every write, as CoPilot's review does when an agent changed. */
	let version = 1
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })

	const named = ({ agents: refs }: EditBody) =>
		agents.filter(a => refs.some(r => r.agent_id === a.agent_id && r.customer_code === a.customer_code))
	const writes = (body: EditBody, a: Agent, field: (typeof FIELDS)[number]) =>
		field in body.changes && a[field] !== body.changes[field] && !(body.only_missing && a[field])

	function review(body: EditBody) {
		const covered = named(body)
		const lowered = covered.filter(a => a.criticality === "Critical" && writes(body, a, "criticality"))
		return {
			agents: covered.length,
			changing: covered.filter(a => FIELDS.some(field => writes(body, a, field))).length,
			customers: [],
			fields: FIELDS.filter(field => field in body.changes).map(field => {
				const replaced = covered.filter(a => a[field] && writes(body, a, field))
				const value = body.changes[field] ?? null
				return {
					field,
					value,
					filled: covered.filter(a => !a[field] && writes(body, a, field)).length,
					replaced: replaced.length,
					unchanged: covered.filter(a => a[field] === value).length,
					kept: covered.filter(a => a[field] && a[field] !== value && !writes(body, a, field)).length,
					by_rule: 0,
					replaced_values: replaced.length ? [{ value: replaced[0]?.[field], agents: replaced.length }] : []
				}
			}),
			items: [],
			lowered,
			lowered_total: lowered.length,
			rules: [],
			left_out: [],
			review: `v${version}`
		}
	}

	await context.route(
		url => url.pathname.startsWith("/api/agents"),
		async route => {
			const request = route.request()
			const path = new URL(request.url()).pathname.replace(/^\/api/, "")
			if (path === "/agents") return json(route, { success: true, message: "", agents })
			if (path === "/agents/asset-context/summaries") {
				const summaries = agents.map(a => ({ ...a, services: [], tags: [] }))
				return json(route, { success: true, message: "", summaries })
			}
			if (path === "/agents/asset-context/options") {
				const none = { roles: [], services: [], owners: [], business_units: [], tags: [] }
				return json(route, { success: true, message: "", ...none })
			}
			if (path === "/agents/asset-context/bulk/preview") {
				return json(route, { success: true, message: "", review: review(request.postDataJSON()) })
			}
			if (path === "/agents/asset-context/bulk") {
				const body = request.postDataJSON() as EditBody
				edits.push(body)
				if (body.review !== `v${version}`) {
					return json(route, { success: false, message: "One of these agents changed after the review" }, 409)
				}
				const { changing } = review(body)
				for (const a of named(body)) {
					const written = FIELDS.filter(field => writes(body, a, field))
					for (const field of written) a[field] = body.changes[field] ?? null
				}
				version += 1
				return json(route, { success: true, message: "", updated: changing, left_out: [], edit_id: "e1" })
			}
			return route.fallback()
		}
	)
	return {
		agents,
		edits,
		/** Someone else changes an agent. */
		change(hostname: string, criticality: string) {
			for (const a of agents.filter(agent => agent.hostname === hostname)) a.criticality = criticality
			version += 1
		}
	}
}

const row = (page: Page, label: string) => page.getByTestId("bulk-edit-row").filter({ hasText: label })

async function chooseLevel(page: Page, level: string) {
	await page.getByTestId("bulk-edit-criticality").click()
	await page.locator(".n-base-select-option").filter({ hasText: level }).click()
}

test.describe("editing many agents at once (#1430)", () => {
	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		await signIn(page)
	})

	test("selects every match, shows what would change, and changes it", async ({ context, page }) => {
		const backend = await installAgentsBackend(context)
		await page.goto("/agents")
		await page.getByLabel("Search for an agent").fill("windows 11", { timeout: 60_000 })
		// Every action on many agents is in the Select menu, which closes on each choice.
		await page.getByTestId("agents-select").click()
		await expect(page.getByTestId("agents-select-all")).toContainText("Select all 58")
		await page.getByTestId("agents-select-all").click()
		await page.getByTestId("agents-select").click()
		await page.getByTestId("agents-bulk-edit").click()

		const dialog = page.getByRole("dialog").filter({ hasText: "Edit 58 agents" })
		await expect(dialog.getByTestId("selected-agent").first()).toContainText("ws-1 (001)")
		await chooseLevel(page, "Low")
		await dialog.getByTestId("bulk-edit-role").locator("input").fill("Workstation")
		// Escape closes the suggestions, not the dialog with everything chosen in it.
		await page.keyboard.press("Escape")
		await dialog.getByRole("button", { name: "Review changes" }).click()

		await expect(dialog.getByTestId("bulk-edit-changing")).toHaveText("58 of 58 agents will change.")
		await expect(row(page, "Criticality")).toContainText("Set on 57")
		await expect(row(page, "Criticality")).toContainText("Replaced on 1: 1 Critical")
		await expect(row(page, "Role")).toContainText("Set on 58")
		await expect(dialog.getByTestId("bulk-edit-lowered")).toContainText("laptop-cfo (Critical)")
		expect(backend.edits).toHaveLength(0)

		// The CFO's laptop keeps its level.
		await dialog.getByRole("switch", { name: "Only fill in what's missing" }).click()
		await expect(row(page, "Criticality")).toContainText("Kept on 1")
		await expect(dialog.getByTestId("bulk-edit-lowered")).toHaveCount(0)
		await dialog.getByRole("button", { name: "Update 58 agents" }).click()

		await expect(page.getByText("58 agents updated")).toBeVisible()
		await expect(dialog).toBeHidden()
		await expect(page.getByTestId("agents-select")).toHaveText("Select")
		const level = (hostname: string) => backend.agents.find(a => a.hostname === hostname)?.criticality
		expect([level("ws-57"), level("laptop-cfo"), level("dc-01"), level("db-01")]).toEqual([
			"Low",
			"Critical",
			"Critical",
			"High"
		])
		await expect(page.locator(".agents-list .card-entity").first().getByTestId("agent-card-role")).toContainText(
			"Workstation"
		)
	})

	test("reviews again when an agent changed after the review", async ({ context, page }) => {
		const backend = await installAgentsBackend(context)
		await page.goto("/agents")
		await page.getByLabel("Search for an agent").fill("dc-01", { timeout: 60_000 })
		await page.getByTestId("agents-select").click()
		await expect(page.getByTestId("agents-select-all")).toContainText("Select all 1")
		await page.getByTestId("agents-select-all").click()
		await page.getByTestId("agents-select").click()
		await page.getByTestId("agents-bulk-edit").click()
		await chooseLevel(page, "Medium")
		await page.getByRole("button", { name: "Review changes" }).click()
		await expect(row(page, "Criticality")).toContainText("Replaced on 1: 1 Critical")

		backend.change("dc-01", "High")
		await page.getByRole("button", { name: "Update 1 agent" }).click()
		await expect(page.getByText("One of these agents changed after the review")).toBeVisible()
		await expect(row(page, "Criticality")).toContainText("Replaced on 1: 1 High")
		expect(backend.agents.find(a => a.hostname === "dc-01")?.criticality).toBe("High")

		await page.getByRole("button", { name: "Update 1 agent" }).click()
		await expect(page.getByText("1 agent updated")).toBeVisible()
		expect(backend.edits.map(edit => edit.review)).toEqual(["v1", "v2"])
	})

	test("offers only criticality and tags for two customers' agents", async ({ context, page }) => {
		await installAgentsBackend(context)
		await page.goto("/agents")
		await page.getByTestId("agents-select").click({ timeout: 60_000 })
		await expect(page.getByTestId("agents-select-all")).toContainText("Select all 60")
		await page.getByTestId("agents-select-all").click()
		await page.getByTestId("agents-select").click()
		await page.getByTestId("agents-bulk-edit").click()

		const dialog = page.getByRole("dialog").filter({ hasText: "Edit 60 agents" })
		await expect(dialog).toContainText("ACME, GLOBEX")
		await expect(dialog.getByTestId("bulk-edit-customers")).toBeVisible()
		await expect(dialog.getByTestId("bulk-edit-addTags")).toBeVisible()
		await expect(dialog.getByTestId("bulk-edit-role")).toHaveCount(0)
	})
})
