import type { BrowserContext, Page, Request, Route } from "@playwright/test"
import { Buffer } from "node:buffer"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * #1430 — importing an asset list: download the template, choose a file, review what its rows do and the
 * ones left out, import it.
 *
 * The backend here keeps four agents in memory and answers for the criticality column only, matching rows
 * by host name as CoPilot does. How CoPilot reads Excel's files, matches rows and writes exactly what the
 * review said is `backend/tests/test_agent_asset_import.py`'s.
 */

interface Agent {
	agent_id: string
	hostname: string
	customer_code: string
	criticality: string | null
	[key: string]: unknown
}

function agent(id: string, hostname: string, criticality: string | null): Agent {
	return {
		agent_id: id,
		hostname,
		ip_address: "10.0.0.5",
		os: "Windows Server 2022",
		label: "ACME",
		criticality,
		critical_asset: criticality === "Critical",
		wazuh_last_seen: "2026-12-01T10:00:00",
		velociraptor_id: null,
		velociraptor_last_seen: "2026-12-01T10:00:00",
		wazuh_agent_version: "4.9.0",
		wazuh_agent_status: "active",
		velociraptor_agent_version: "0.7.1",
		customer_code: "ACME",
		quarantined: false
	}
}

const LIST = "hostname,criticality\r\nWEB-01,Critical\r\ndc01,Low\r\nnowhere,High\r\n"

/** The parts of a multipart request: the file's text, and each field's value. */
function parts(request: Request) {
	const body = request.postDataBuffer()?.toString("utf8") ?? ""
	const field = (name: string) => new RegExp(`name="${name}"\\r\\n\\r\\n([^\\r]*)`).exec(body)?.[1]
	const file = /filename="[^"]*"\r\nContent-Type: [^\r]*\r\n\r\n([\s\S]*?)\r\n--/.exec(body)?.[1] ?? ""
	return { file, onlyMissing: field("only_missing") === "true", review: field("review") }
}

async function installImportBackend(context: BrowserContext) {
	const agents = [
		agent("001", "web-01", "High"),
		agent("002", "dc01", null),
		agent("004", "dup-host", null),
		agent("005", "DUP-HOST", null)
	]
	const imports: { review?: string; onlyMissing: boolean }[] = []
	/** Changes with every write, as CoPilot's review does when an agent changed. */
	let version = 1
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })

	function read(file: string, onlyMissing: boolean) {
		const [, ...rows] = file.split(/\r\n|\n/).filter(Boolean)
		const matched: { agent: Agent; level: string }[] = []
		const problems = []
		for (const [index, row] of rows.entries()) {
			const [hostname = "", level = ""] = row.split(",")
			const [named, ...others] = agents.filter(a => a.hostname.toLowerCase() === hostname.toLowerCase())
			if (named && !others.length) {
				matched.push({ agent: named, level })
				continue
			}
			problems.push({
				line: index + 2,
				hostname,
				reason: "not_found",
				message: "No agent of this customer has this host name"
			})
		}
		const changing = matched.filter(
			({ agent: a, level }) => a.criticality !== level && !(onlyMissing && a.criticality)
		)
		const replaced = changing.filter(({ agent: a }) => a.criticality)
		return {
			matched,
			changing,
			review: {
				customer_code: "ACME",
				rows: rows.length,
				empty_rows: 0,
				agents: matched.length,
				changing: changing.length,
				columns: ["hostname", "criticality"],
				ignored_columns: [],
				fields: [
					{
						field: "criticality",
						filled: changing.length - replaced.length,
						replaced: replaced.length,
						unchanged: matched.length - changing.length,
						kept: 0,
						from_rule: 0,
						values: changing.map(({ level }) => ({ value: level, agents: 1 })),
						replaced_values: replaced.map(({ agent: a }) => ({ value: a.criticality, agents: 1 }))
					}
				],
				items: [],
				items_total: 0,
				lowered: [],
				lowered_total: 0,
				rules: [],
				problems,
				problems_total: problems.length,
				review: `v${version}`
			}
		}
	}

	await context.route(
		url => url.pathname.startsWith("/api/agents"),
		async route => {
			const request = route.request()
			const path = new URL(request.url()).pathname.replace(/^\/api/, "")
			if (path === "/agents") return json(route, { success: true, message: "", agents })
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
			if (path === "/agents/asset-context/import/template") {
				const rows = agents.map(a => `${a.hostname},${a.agent_id},${a.criticality ?? ""},,,,`)
				return route.fulfill({
					status: 200,
					contentType: "text/csv; charset=utf-8",
					headers: { "content-disposition": 'attachment; filename="asset-list-ACME.csv"' },
					body: `\uFEFFhostname,agent_id,criticality,role,services,owner,business_unit\r\n${rows.join("\r\n")}\r\n`
				})
			}
			if (path === "/agents/asset-context/import/preview") {
				const { file, onlyMissing } = parts(request)
				if (!file.startsWith("hostname")) {
					return json(
						route,
						{ success: false, message: "The first line must name the columns, hostname among them" },
						400
					)
				}
				return json(route, { success: true, message: "", review: read(file, onlyMissing).review })
			}
			if (path === "/agents/asset-context/import") {
				const { file, onlyMissing, review } = parts(request)
				imports.push({ review, onlyMissing })
				if (review !== `v${version}`) {
					return json(route, { success: false, message: "One of these agents changed after the review" }, 409)
				}
				const { changing, review: reviewed } = read(file, onlyMissing)
				for (const { agent: a, level } of changing) a.criticality = level
				version += 1
				return json(route, {
					success: true,
					message: "",
					updated: changing.length,
					problems: reviewed.problems,
					problems_total: reviewed.problems_total,
					edit_id: "e1"
				})
			}
			return route.fallback()
		}
	)
	return {
		agents,
		imports,
		/** Someone else changes an agent. */
		change(hostname: string, criticality: string) {
			for (const a of agents.filter(one => one.hostname === hostname)) a.criticality = criticality
			version += 1
		}
	}
}

const row = (page: Page, label: string) => page.getByTestId("asset-import-row").filter({ hasText: label })

async function openImport(page: Page) {
	await page.goto("/agents")
	await page.getByTestId("agents-import-export").click({ timeout: 60_000 })
	await page.getByTestId("agents-import").click()
	const dialog = page.getByRole("dialog").filter({ hasText: "Import an asset list" })
	await dialog.getByTestId("asset-import-customer").click()
	await page.locator(".n-base-select-option").filter({ hasText: "Acme Corp (ACME)" }).click()
	return dialog
}

async function chooseFile(page: Page, text: string) {
	await page
		.getByTestId("asset-import-file")
		.locator("input[type=file]")
		.setInputFiles({ name: "assets.csv", mimeType: "text/csv", buffer: Buffer.from(text) })
}

test.describe("importing an asset list (#1430)", () => {
	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		await signIn(page)
	})

	test("downloads the template, shows what the list would change, and changes it", async ({ context, page }) => {
		const backend = await installImportBackend(context)
		const dialog = await openImport(page)

		const download = page.waitForEvent("download")
		await dialog.getByRole("button", { name: "Download template" }).click()
		expect((await download).suggestedFilename()).toBe("asset-list-ACME.csv")

		await chooseFile(page, LIST)
		await dialog.getByRole("button", { name: "Review import" }).click()
		await expect(dialog.getByTestId("asset-import-summary")).toHaveText(
			"2 of 2 agents will change. 1 row is left out."
		)
		await expect(row(page, "Criticality")).toContainText("Set on 1")
		await expect(row(page, "Criticality")).toContainText("Replaced on 1: 1 High")
		await expect(dialog.getByTestId("asset-import-problem")).toHaveText(
			/Line 4\s*nowhere\s*No agent of this customer has this host name/
		)
		expect(backend.imports).toHaveLength(0)

		await dialog.getByRole("button", { name: "Update 2 agents" }).click()
		await expect(page.getByText("2 agents updated")).toBeVisible()
		await expect(dialog).toBeHidden()
		expect(backend.agents.map(a => [a.hostname, a.criticality])).toEqual([
			["web-01", "Critical"],
			["dc01", "Low"],
			["dup-host", null],
			["DUP-HOST", null]
		])
	})

	test("reviews again when an agent changed after the review", async ({ context, page }) => {
		const backend = await installImportBackend(context)
		const dialog = await openImport(page)
		await chooseFile(page, LIST)
		await dialog.getByRole("button", { name: "Review import" }).click()
		await expect(row(page, "Criticality")).toContainText("Replaced on 1: 1 High")

		backend.change("dc01", "Medium")
		await dialog.getByRole("button", { name: "Update 2 agents" }).click()
		await expect(page.getByText("One of these agents changed after the review")).toBeVisible()
		await expect(row(page, "Criticality")).toContainText("Replaced on 2: 1 High, 1 Medium")
		expect(backend.agents.find(a => a.hostname === "dc01")?.criticality).toBe("Medium")

		await dialog.getByRole("button", { name: "Update 2 agents" }).click()
		await expect(page.getByText("2 agents updated")).toBeVisible()
		expect(backend.imports.map(one => one.review)).toEqual(["v1", "v2"])
	})

	test("keeps the file when CoPilot can't read it", async ({ context, page }) => {
		await installImportBackend(context)
		const dialog = await openImport(page)
		await chooseFile(page, "name,level\r\nweb-01,High\r\n")
		await dialog.getByRole("button", { name: "Review import" }).click()
		await expect(page.getByText("The first line must name the columns, hostname among them")).toBeVisible()
		await expect(dialog.getByTestId("asset-import-choose")).toBeVisible()
		await expect(dialog.getByText("assets.csv")).toBeVisible()
	})
})
