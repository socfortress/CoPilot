import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * #1424: vulnerabilities by EPSS score and asset criticality. The page opens with one card per CVE in EPSS
 * order, a CVE without a score last. A card counts its agents by criticality and opens their findings, the
 * most critical first. The findings, the criticality order and the filter are a click away, and the page
 * says when the filter leaves out agents nobody has assessed. A CSV report takes the same filters and order.
 * #1434: the tag filter offers the tags people added and the automatic ones, and finds the agents with every
 * tag picked; a report takes it too.
 *
 * The backend here filters and ranks the way CoPilot does. How CoPilot does it, and that a scoped analyst
 * gets only their customers' agents, is `backend/tests/test_vulnerability_findings.py`'s.
 */

const LEVELS = ["Critical", "High", "Medium", "Low", null] as const
type Level = (typeof LEVELS)[number]

function finding(
	cve_id: string,
	epss_score: string | null,
	agent_name: string,
	customer_code: string,
	criticality: Level
) {
	return {
		cve_id,
		severity: "High",
		title: "openssl",
		agent_id: "001",
		agent_name,
		customer_code,
		criticality,
		detected_at: "2026-12-01T08:00:00Z",
		base_score: 7.5,
		package_name: "openssl",
		package_version: "3.0.2",
		epss_score,
		epss_percentile: epss_score
	}
}

const FINDINGS = [
	finding("CVE-2026-0003", null, "kiosk-3", "ACME", "Low"),
	finding("CVE-2026-0002", "0.020000000", "DC01", "ACME", "Critical"),
	finding("CVE-2026-0001", "0.944750000", "DC01", "GLOBEX", null),
	finding("CVE-2026-0001", "0.944750000", "kiosk-3", "ACME", "Low"),
	finding("CVE-2026-0001", "0.944750000", "DC01", "ACME", "Critical")
]

/** Each agent's tags, people's and automatic ones alike, by customer and host name. */
const TAGS: Record<string, string[]> = {
	"ACME|DC01": ["domain-controller", "pci"],
	"ACME|kiosk-3": ["pci"],
	"GLOBEX|DC01": ["domain-controller"]
}

/** Whether an agent has a tag a filter names: `key`, or `key=value`, whatever the case. */
function hasTag(row: ReturnType<typeof finding>, wanted: string) {
	const [key, value] = wanted.toLowerCase().split("=")
	return (TAGS[`${row.customer_code}|${row.agent_name}`] ?? []).some(tag => {
		const [tagKey, tagValue] = tag.toLowerCase().split("=")
		return tagKey === key && (value === undefined || tagValue === value)
	})
}

/** A page of findings, or of CVEs, as CoPilot answers it. */
function search(query: URLSearchParams) {
	const wanted = query.getAll("criticality")
	const found = FINDINGS.filter(
		row =>
			(!wanted.length || wanted.includes(row.criticality ?? "not_set")) &&
			query.getAll("tag").every(tag => hasTag(row, tag)) &&
			(!query.has("cve_id") || row.cve_id === query.get("cve_id"))
	)
	const byScore = (a: (typeof found)[0], b: (typeof found)[0]) =>
		Number(b.epss_score ?? -1) - Number(a.epss_score ?? -1)
	const byLevel = (a: (typeof found)[0], b: (typeof found)[0]) =>
		LEVELS.indexOf(a.criticality) - LEVELS.indexOf(b.criticality)
	found.sort(
		query.get("sort_by") === "criticality"
			? (a, b) => byLevel(a, b) || byScore(a, b)
			: (a, b) => byScore(a, b) || byLevel(a, b)
	)

	const hosts = (cve: string, level?: Level) =>
		found.filter(row => row.cve_id === cve && (level === undefined || row.criticality === level)).length
	const vulnerabilities =
		query.get("group_by") !== "cve"
			? found
			: found
					.filter((row, at) => found.findIndex(other => other.cve_id === row.cve_id) === at)
					.map(row => ({
						...row,
						hosts: hosts(row.cve_id),
						hosts_by_criticality: Object.fromEntries(
							LEVELS.map(level => [level ?? "not_set", hosts(row.cve_id, level)])
						)
					}))
	return {
		success: true,
		message: "",
		vulnerabilities,
		total_count: vulnerabilities.length,
		epss_enabled: true,
		epss_date: "2026-12-06",
		agents_without_criticality: wanted.length && !wanted.includes("not_set") ? 1 : 0
	}
}

async function installVulnerabilities(context: BrowserContext) {
	const searches: URLSearchParams[] = []
	const reports: unknown[] = []
	const json = (route: Route, body: unknown) =>
		route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })

	await context.route(
		url => url.pathname.startsWith("/api/vulnerabilities/"),
		async route => {
			const url = new URL(route.request().url())
			if (url.pathname.endsWith("/search")) {
				searches.push(url.searchParams)
				return json(route, search(url.searchParams))
			}
			if (url.pathname.endsWith("/search/summary")) {
				return json(route, {
					...search(url.searchParams),
					cves: 3,
					agents: 3,
					packages: 1,
					customers: 2,
					top_packages: []
				})
			}
			if (url.pathname.endsWith("/reports/generate/background")) {
				reports.push(route.request().postDataJSON())
				return json(route, { success: true, message: "Report generation queued successfully", report_id: 1 })
			}
			return json(route, { success: true, message: "", reports: [], total_count: 0 })
		}
	)
	await context.route(
		url => url.pathname === "/api/agents/asset-context/options",
		route =>
			json(route, {
				success: true,
				message: "",
				roles: [],
				services: [],
				owners: [],
				business_units: [],
				tags: [{ key: "pci", values: [] }],
				automatic_tags: [
					{ key: "domain-controller", values: [] },
					{ key: "database", values: ["PostgreSQL"] }
				]
			})
	)
	return { searches, reports }
}

async function choose(page: Page, select: string, ...options: (string | RegExp)[]) {
	await page.getByTestId(select).click()
	for (const hasText of options) await page.locator(".n-base-select-option:visible", { hasText }).click()
}

test.describe("vulnerabilities by EPSS and asset criticality", () => {
	test("the page opens by CVE; its findings, the criticality order and the filter are a click away", async ({
		context,
		page
	}) => {
		await installMockBackend(context)
		const { searches } = await installVulnerabilities(context)
		await signIn(page)
		await page.goto("/agents/vulnerability-overview")

		// By CVE, in EPSS order; the one EPSS doesn't know comes last.
		const cves = page.getByTestId("vulnerability-cve-card")
		await expect(cves).toContainText(["CVE-2026-0001", "CVE-2026-0002", "CVE-2026-0003"])
		await expect(page.getByTestId("vulnerability-epss")).toContainText(["94.4%", "2.0%", "—"])
		await expect(cves.first().getByTestId("vulnerability-cve-hosts")).toHaveText(
			/3 agents\s*1 Critical\s*1 Low\s*1 Not set/
		)
		await expect(cves.first().getByTestId("vulnerability-cve-top-host")).toHaveText(/Most critical: DC01\s*#ACME/)

		// Its findings: the most critical agent first, each with its own page.
		await cves.first().click()
		const findings = page.getByTestId("vulnerability-cve-findings").locator("tbody tr")
		await expect(findings).toContainText([
			/DC01\s*Critical\s*#ACME/,
			/kiosk-3\s*Low\s*#ACME/,
			/DC01\s*Not set\s*#GLOBEX/
		])
		await expect(findings.last().getByRole("link")).toHaveAttribute(
			"href",
			/DC01\/CVE-2026-0001\?.*customer=GLOBEX&agent=001/
		)
		await page.keyboard.press("Escape")
		await expect(findings.first()).toBeHidden()

		// The findings, by criticality.
		await page.getByTestId("vulnerabilities-view").getByText("Findings").click()
		await choose(page, "vulnerabilities-sort", "Asset criticality")
		await expect.poll(() => searches.at(-1)?.get("sort_by")).toBe("criticality")
		expect(searches.at(-1)?.has("group_by")).toBe(false)
		await expect(cves).toHaveCount(0)

		// Critical agents only: the page says one agent has no level, and includes it.
		await page.getByTestId("vulnerabilities-filters").click()
		await page.getByRole("button", { name: "Add filter" }).click()
		await page.locator(".n-dropdown-option", { hasText: "Asset criticality" }).click()
		await choose(page, "vulnerabilities-filter-criticality", "Critical")
		await page.getByRole("button", { name: "Submit" }).click()
		const left = page.getByTestId("vulnerabilities-unassessed")
		await expect(left).toContainText("1 agent has no criticality set, so the filter leaves it out.")
		expect(searches.at(-1)?.getAll("criticality")).toEqual(["Critical"])
		await left.getByRole("button", { name: "Include them" }).click()
		await expect.poll(() => searches.at(-1)?.getAll("criticality")).toEqual(["Critical", "not_set"])
		await expect(left).toBeHidden()
	})

	test("the tag filter finds the agents with every tag picked, people's and automatic ones alike", async ({
		context,
		page
	}) => {
		await installMockBackend(context)
		const { searches } = await installVulnerabilities(context)
		await signIn(page)
		await page.goto("/agents/vulnerability-overview")
		const cves = page.getByTestId("vulnerability-cve-card")
		await expect(cves).toHaveCount(3)

		await page.getByTestId("vulnerabilities-filters").click()
		await page.getByRole("button", { name: "Add filter" }).click()
		await page.locator(".n-dropdown-option", { hasText: "Tags" }).click()
		await page.getByTestId("vulnerabilities-filter-tags").click()
		await expect(page.locator(".n-base-select-option:visible")).toHaveText([
			"database",
			"database=PostgreSQL",
			"domain-controller",
			"pci"
		])
		await page.locator(".n-base-select-option:visible", { hasText: "pci" }).click()
		await page.locator(".n-base-select-option:visible", { hasText: /^domain-controller$/ }).click()
		await page.getByRole("button", { name: "Submit" }).click()

		await expect.poll(() => searches.at(-1)?.getAll("tag")).toEqual(["pci", "domain-controller"])
		await expect(cves).toHaveCount(2)
		await expect(cves).toContainText(["CVE-2026-0001", "CVE-2026-0002"])
		// One agent each now: ACME's DC01, which has both tags (GLOBEX's DC01 has no pci tag).
		await expect(cves.getByTestId("vulnerability-cve-top-host")).toHaveText([
			/DC01\s*Critical\s*#ACME/,
			/DC01\s*Critical\s*#ACME/
		])
	})

	test("a CSV report takes the same filters and order", async ({ context, page }) => {
		await installMockBackend(context)
		const { reports } = await installVulnerabilities(context)
		await signIn(page)
		await page.goto("/report-creation/vulnerability-reports")

		await page.getByRole("button", { name: "Generate Report" }).click()
		const form = page.getByRole("dialog")
		await form.locator(".n-form-item", { hasText: "Customer" }).locator(".n-select").click()
		await page.locator(".n-base-select-option:visible").first().click()
		await choose(page, "vulnerability-report-criticality", "Critical", "High")
		await page.keyboard.press("Escape") // closes the menu, not the form
		await expect(form).toContainText("Agents with no criticality set are left out.")
		await choose(page, "vulnerability-report-tags", "pci", /^domain-controller$/)
		await page.keyboard.press("Escape")
		await expect(form).toContainText("Only agents with every one of these tags.")
		await choose(page, "vulnerability-report-epss", /^10%$/)
		await form.getByRole("button", { name: "Generate Report" }).click()

		await expect
			.poll(() => reports)
			.toEqual([
				{
					customer_code: expect.any(String),
					criticality: ["Critical", "High"],
					tags: ["pci", "domain-controller"],
					epss_min: 0.1,
					sort_by: "epss",
					include_epss: true,
					include_tags: true
				}
			])
	})
})
