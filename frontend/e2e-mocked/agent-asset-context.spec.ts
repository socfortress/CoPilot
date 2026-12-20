import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { ALERT_ID, ASSET, installMockBackend, signIn } from "./mock-backend"

/**
 * #1410 — an agent's asset context: its criticality on four levels (Not set apart), and what the SOC
 * records about it (role, hosted services, owner, business unit, notes, tags).
 *
 * The backend here keeps the agents and their context in memory and filters as CoPilot does, so the
 * page reads back what it wrote. What CoPilot refuses (another customer's agent, a read-only portal
 * user, the Talon service account) is `backend/tests/test_agent_asset_context.py`'s.
 *
 * #1434 — the automatic tags for the software an agent runs, beside the tags people add, and the agents
 * that couldn't be fully checked for them.
 */

interface Tag {
	id: number
	key: string
	value: string
	created_at: null
	created_by: string
}

interface Context {
	role: string | null
	services: string[]
	owner: string | null
	business_unit: string | null
	notes: string | null
	tags: Tag[]
	version: number
}

const CUSTOMER = ASSET.customer_code

function agent(agentId: string, hostname: string, criticality: string | null) {
	return {
		agent_id: agentId,
		hostname,
		ip_address: "10.0.0.5",
		os: "Windows Server 2022",
		label: CUSTOMER,
		criticality,
		critical_asset: criticality === "Critical",
		wazuh_last_seen: "2026-12-01T10:00:00",
		velociraptor_id: null,
		velociraptor_last_seen: "2026-12-01T10:00:00",
		wazuh_agent_version: "4.9.0",
		wazuh_agent_status: "active",
		velociraptor_agent_version: "0.7.1",
		customer_code: CUSTOMER,
		quarantined: false
	}
}

function emptyContext(): Context {
	return { role: null, services: [], owner: null, business_unit: null, notes: null, tags: [], version: 0 }
}

function automatic(inventory: string, key = "", value = "", evidence = "") {
	const tags = key ? [{ key, value, evidence, found_at: "2026-12-08T10:00:00+00:00", missing_days: 0 }] : []
	return { automatic_tags: tags, inventory, inventory_checked_at: "2026-12-08T10:00:00+00:00" }
}

/** What CoPilot found in Wazuh's inventory, by agent id (#1434). */
const FOUND: Record<string, ReturnType<typeof automatic>> = {
	[ASSET.agent_id]: automatic(
		"full",
		"domain-controller",
		"",
		"Domain controller: NTDS is running and listens on ports 88 and 389"
	),
	"002": automatic("full", "web-server", "NGINX", "NGINX 1.18.0: nginx is running and listens on ports 80 and 443"),
	"003": automatic("no_services")
}

async function installAssetBackend(context: BrowserContext) {
	const agents = [
		agent(ASSET.agent_id, ASSET.asset_name, null),
		agent("002", "web-01", "Critical"),
		agent("003", "laptop-7", "Low")
	]
	const contexts: Record<string, Context> = {
		[ASSET.agent_id]: emptyContext(),
		"002": {
			...emptyContext(),
			role: "Web server",
			tags: [{ id: 50, key: "env", value: "prod", created_at: null, created_by: "ana" }],
			version: 1
		},
		"003": emptyContext()
	}
	const writes: { method: string; path: string; query: string; body: unknown }[] = []
	let nextTag = 100

	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })
	/** Every agent has a context: empty until something is recorded. */
	const contextOf = (agentId: string) => (contexts[agentId] ??= emptyContext())
	const out = (agentId: string) => {
		const found = agents.find(a => a.agent_id === agentId) ?? agents[0]
		const ctx = contextOf(agentId)
		return {
			agent_id: agentId,
			hostname: found?.hostname ?? "",
			customer_code: CUSTOMER,
			criticality: found?.criticality ?? null,
			critical_asset: found?.critical_asset ?? false,
			...ctx,
			updated_at: ctx.version ? "2026-12-04T10:00:00+00:00" : null,
			updated_by: ctx.version ? "admin" : null,
			...FOUND[agentId],
			knowledge_roles:
				agentId === ASSET.agent_id
					? [{ id: 9, role: "domain_controller", crown_jewel: true, owner: null, note: null }]
					: []
		}
	}
	const tagText = (tag: { key: string; value: string }) => (tag.value ? `${tag.key}=${tag.value}` : tag.key)

	await context.route(
		url =>
			url.pathname.startsWith("/api/agents") ||
			url.pathname === `/api/incidents/db_operations/alert/${ALERT_ID}/asset-context`,
		async route => {
			const request = route.request()
			const url = new URL(request.url())
			const path = url.pathname.replace(/^\/api/, "")
			const method = request.method()
			if (method !== "GET") writes.push({ method, path, query: url.search, body: request.postDataJSON() })

			if (path === "/agents" && method === "GET") {
				const levels = url.searchParams.getAll("criticality")
				const role = url.searchParams.get("role")
				const tags = url.searchParams.getAll("tag")
				const found = agents.filter(a => {
					const ctx = contextOf(a.agent_id)
					const levelMatches = levels.some(level =>
						level === "not_set" ? a.criticality === null : a.criticality === level
					)
					if (levels.length && !levelMatches) return false
					if (role && ctx.role?.toLowerCase() !== role.toLowerCase()) return false
					const held = [...ctx.tags, ...(FOUND[a.agent_id]?.automatic_tags ?? [])]
					return tags.every(tag => held.some(t => (tag.includes("=") ? tagText(t) === tag : t.key === tag)))
				})
				return json(route, { success: true, message: "", agents: found })
			}
			if (path === "/agents/asset-context/summaries") {
				const summaries = agents.map(a => {
					const { notes: _notes, version: _version, inventory, ...rest } = out(a.agent_id)
					return {
						...rest,
						tags: contextOf(a.agent_id).tags.map(t => ({ key: t.key, value: t.value })),
						inventory: inventory === "full" ? null : inventory
					}
				})
				return json(route, { success: true, message: "", summaries })
			}
			if (path === "/agents/asset-context/options") {
				const all = Object.values(contexts)
				const keys = new Map<string, Set<string>>()
				for (const tag of all.flatMap(c => c.tags)) {
					const values = keys.get(tag.key) ?? new Set<string>()
					keys.set(tag.key, values)
					if (tag.value) values.add(tag.value)
				}
				return json(route, {
					success: true,
					message: "",
					roles: all.map(c => c.role).filter(Boolean),
					services: [],
					owners: [],
					business_units: [],
					tags: [...keys].map(([key, values]) => ({ key, values: [...values] })),
					automatic_tags: Object.values(FOUND).flatMap(found =>
						found.automatic_tags.map(tag => ({ key: tag.key, values: tag.value ? [tag.value] : [] }))
					)
				})
			}
			if (path === `/incidents/db_operations/alert/${ALERT_ID}/asset-context`) {
				const {
					version: _version,
					updated_at: _at,
					updated_by: _by,
					customer_code: _code,
					critical_asset: _ca,
					...row
				} = out(ASSET.agent_id)
				return json(route, {
					success: true,
					message: "",
					assets: [
						{
							asset_id: ASSET.id,
							asset_name: ASSET.asset_name,
							match: "agent_id",
							...row,
							tags: row.tags.map(t => ({ key: t.key, value: t.value }))
						}
					]
				})
			}

			const match = path.match(/^\/agents\/([^/]+)(\/.*)?$/)
			const agentId = match?.[1] ?? ""
			const rest = match?.[2] ?? ""
			const found = agents.find(a => a.agent_id === agentId)
			if (!found) return route.fallback()

			if (rest === "" && method === "GET") return json(route, { success: true, message: "", agents: [found] })
			if (rest === "/criticality" && method === "PUT") {
				found.criticality = request.postDataJSON().criticality
				found.critical_asset = found.criticality === "Critical"
				return json(route, {
					success: true,
					message: "Criticality updated",
					agent_id: agentId,
					criticality: found.criticality,
					critical_asset: found.critical_asset
				})
			}
			if (rest === "/asset-context" && method === "GET")
				return json(route, { success: true, message: "", asset_context: out(agentId) })
			if (rest === "/asset-context" && method === "PUT") {
				const body = request.postDataJSON()
				const ctx = contextOf(agentId)
				if (body.expected_version !== ctx.version)
					return json(route, { detail: "The asset context changed since you read it" }, 409)
				Object.assign(ctx, {
					role: body.role,
					services: body.services,
					owner: body.owner,
					business_unit: body.business_unit,
					notes: body.notes,
					version: ctx.version + 1
				})
				return json(route, { success: true, message: "Asset context saved", asset_context: out(agentId) })
			}
			if (rest === "/asset-context/tags" && method === "POST") {
				const body = request.postDataJSON()
				const ctx = contextOf(agentId)
				ctx.tags.push({
					id: nextTag++,
					key: body.key,
					value: body.value ?? "",
					created_at: null,
					created_by: "admin"
				})
				ctx.version = Math.max(ctx.version, 1)
				return json(route, { success: true, message: "Tag added", asset_context: out(agentId) })
			}
			return route.fallback()
		}
	)
	return { writes, agents, contexts }
}

async function pick(page: Page, option: string) {
	await page
		.locator(".n-base-select-option", { hasText: new RegExp(`^${option}$`) })
		.first()
		.click()
}

test.describe("an agent's asset context (#1410)", () => {
	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		await signIn(page)
	})

	test("the agent page sets the criticality and records what the asset is", async ({ context, page }) => {
		const backend = await installAssetBackend(context)
		await page.goto(`/agents/${ASSET.agent_id}`)

		// Not set, never Low.
		const level = page.getByTestId("criticality-select")
		await expect(level).toContainText("Not set", { timeout: 60_000 })
		await level.click()
		await pick(page, "High")
		await expect(level).toContainText("High")
		expect(backend.writes[0]).toMatchObject({
			method: "PUT",
			path: `/agents/${ASSET.agent_id}/criticality`,
			query: `?customer_code=${CUSTOMER}`,
			body: { criticality: "High" }
		})

		const card = page.getByTestId("asset-context-card")
		await expect(card.getByTestId("asset-context-empty")).toBeVisible()
		await expect(card.getByTestId("asset-context-knowledge")).toContainText("Domain controller (crown jewel)")

		await card.getByTestId("asset-context-edit").click()
		await card.getByTestId("asset-context-role").locator("input").fill("Domain")
		await pick(page, "Domain controller")
		const services = card.getByTestId("asset-context-services")
		await services.click()
		await page.keyboard.type("AD DS")
		await page.keyboard.press("Enter")
		await page.keyboard.type("DNS")
		await page.keyboard.press("Enter")
		await card.getByTestId("asset-context-owner").locator("input").fill("IT Infrastructure")
		await card.getByTestId("asset-context-business-unit").locator("input").fill("Corporate")
		await card
			.getByTestId("asset-context-notes")
			.locator("textarea")
			.fill("Holds the FSMO roles.\nPatch on Sundays only.")
		await card.getByTestId("asset-context-save").click()

		await expect(card.getByTestId("asset-context-role-value")).toHaveText("Domain controller")
		expect(backend.writes[1]).toMatchObject({
			method: "PUT",
			path: `/agents/${ASSET.agent_id}/asset-context`,
			body: {
				role: "Domain controller",
				services: ["AD DS", "DNS"],
				owner: "IT Infrastructure",
				business_unit: "Corporate",
				notes: "Holds the FSMO roles.\nPatch on Sundays only.",
				expected_version: 0
			}
		})
		await expect(card.getByTestId("asset-context-notes-value")).toHaveText(
			"Holds the FSMO roles.\nPatch on Sundays only."
		)
		await expect(card.getByTestId("asset-context-updated")).toContainText("by admin")

		await card.getByTestId("asset-tag-add").click()
		await page.keyboard.type("tier=1")
		await page.keyboard.press("Enter")
		await expect(card.getByTestId("asset-tag")).toHaveText(["tier=1"])
		expect(backend.writes[2]).toMatchObject({ method: "POST", body: { key: "tier", value: "1" } })
	})

	test("the agent list filters by criticality, role and tag, and puts the most critical first", async ({
		context,
		page
	}) => {
		await installAssetBackend(context)
		await page.goto("/agents")

		const hostnames = page.locator(".agents-list .text-lg.font-bold")
		await expect(hostnames).toHaveText([ASSET.asset_name, "web-01", "laptop-7"], { timeout: 60_000 })
		// The summaries put each agent's role and tags on its card.
		await expect(page.getByTestId("agent-card-role")).toContainText("Web server")
		await expect(page.getByTestId("agent-card-tag")).toHaveText(["env=prod"])

		await page.getByTestId("agents-sort").click()
		await page.getByRole("option", { name: "Criticality" }).click()
		await expect(hostnames).toHaveText(["web-01", "laptop-7", ASSET.asset_name])

		const filtered = page.waitForRequest(
			r => new URL(r.url()).searchParams.getAll("criticality").join() === "Critical,not_set"
		)
		// The bar's segments: Critical, then Not set, the summary following.
		await page.getByTestId("criticality-segment-Critical").click()
		await page.getByTestId("criticality-segment-not_set").click()
		await filtered
		await expect(hostnames).toHaveText(["web-01", ASSET.asset_name])
		await expect(page.getByTestId("criticality-summary")).toHaveText("C·NS")

		const byRole = page.waitForRequest(r => new URL(r.url()).searchParams.get("role") === "Web server")
		// Role and tags share one picker.
		await page.getByTestId("agents-filter-role-tags").click()
		await page.getByTestId("agents-filter-role").getByRole("radio", { name: "Web server" }).click()
		await byRole
		await expect(hostnames).toHaveText(["web-01"])

		const tagged = page.waitForRequest(r => new URL(r.url()).searchParams.getAll("tag").join() === "env=prod")
		await page.getByTestId("agents-filter-tags").getByText("env=prod", { exact: true }).click()
		await tagged
		await expect(hostnames).toHaveText(["web-01"])
	})

	test("an alert shows its asset's criticality, role and tags, and links the agent", async ({ context, page }) => {
		const backend = await installAssetBackend(context)
		Object.assign(backend.agents[0] ?? {}, { criticality: "Critical", critical_asset: true })
		Object.assign(backend.contexts[ASSET.agent_id] ?? {}, {
			role: "Domain controller",
			owner: "IT Infrastructure",
			tags: [{ id: 1, key: "PCI", value: "", created_at: null, created_by: "ana" }],
			version: 1
		})
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)

		const section = page.getByTestId("alert-asset-context")
		await expect(section).toBeVisible({ timeout: 60_000 })
		await expect(section.getByTestId("criticality-tag")).toHaveText("Critical")
		await expect(section.getByTestId("alert-asset-role")).toHaveText("Domain controller")
		await expect(section.getByTestId("alert-asset-tag")).toHaveText(["PCI"])
		await expect(section).toContainText("Owner: IT Infrastructure")

		await section.getByRole("link", { name: ASSET.asset_name }).click()
		await expect(page).toHaveURL(new RegExp(`/agents/${ASSET.agent_id}$`))
	})

	test("the agent list shows automatic tags, filters by them, and lists who wasn't fully checked", async ({
		context,
		page
	}) => {
		await installAssetBackend(context)
		await page.goto("/agents")

		const hostnames = page.locator(".agents-list .text-lg.font-bold")
		await expect(hostnames).toHaveText([ASSET.asset_name, "web-01", "laptop-7"], { timeout: 60_000 })
		const tags = page.getByTestId("automatic-tag")
		await expect(tags).toHaveText(["domain-controller", "web-server=NGINX"])
		await tags.nth(1).hover()
		await expect(page.getByText("NGINX 1.18.0: nginx is running and listens on ports 80 and 443")).toBeVisible()

		const tagged = page.waitForRequest(r => new URL(r.url()).searchParams.getAll("tag").join() === "web-server")
		await page.getByTestId("agents-filter-role-tags").click()
		await page.getByTestId("agents-filter-tags").getByText("web-server", { exact: true }).click()
		await tagged
		await expect(hostnames).toHaveText(["web-01"])
		await page.keyboard.press("Escape")

		const note = page.getByTestId("agents-incomplete")
		await expect(note).toContainText("1 agent not fully checked for automatic tags")
		await note.getByRole("button", { name: "Why?" }).click()
		await expect(page.getByTestId("agents-incomplete-why")).toContainText("1 · No services reported")

		// The tag filter can't find that agent, so showing it lifts the filter.
		await page.getByTestId("agents-incomplete-show").click()
		await expect(hostnames).toHaveText(["laptop-7"])
		await expect(page.getByTestId("agent-card-inventory")).toContainText("No services reported")
		await page.getByTestId("agents-incomplete-show").click()
		await expect(hostnames).toHaveText([ASSET.asset_name, "web-01", "laptop-7"])
	})

	test("the agent page and the alert say what an automatic tag is based on", async ({ context, page }) => {
		await installAssetBackend(context)
		const evidence = "Domain controller: NTDS is running and listens on ports 88 and 389"

		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		const section = page.getByTestId("alert-asset-context")
		await expect(section.getByTestId("automatic-tag")).toHaveText(["domain-controller"], { timeout: 60_000 })
		await section.getByTestId("automatic-tag").hover()
		await expect(page.getByText(evidence)).toBeVisible()

		await page.goto(`/agents/${ASSET.agent_id}`)
		const card = page.getByTestId("asset-context-automatic")
		await expect(card.getByTestId("automatic-tag")).toHaveText(["domain-controller"], { timeout: 60_000 })
		await expect(card).toContainText(evidence)

		await page.goto("/agents/003")
		await expect(card).toContainText("No services reported", { timeout: 60_000 })
		await expect(card.getByTestId("automatic-tag")).toHaveCount(0)
	})
})
