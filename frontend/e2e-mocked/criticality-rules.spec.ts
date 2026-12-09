import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * #1434 — criticality rules: a change shows what it does first, and is made only when the admin says so.
 *
 * The backend here keeps the rules and four agents in memory. A rule matches an agent by its tags' names
 * alone; everything else a rule can ask for, and that a change does exactly what its review said, is
 * `backend/tests/test_criticality_rules.py`'s.
 */

interface Rule {
	id: number
	name: string
	level: string
	tags: { key: string; value: string }[]
	enabled: boolean
	version: number
	[key: string]: unknown
}

interface Change {
	rule_id: number | null
	version: number | null
	rule: Omit<Rule, "id" | "version"> | null
}

const LIMITS = { servers_only: false, listening_only: false, customer_scope: "all", customer_codes: [] }

async function installRulesBackend(context: BrowserContext) {
	const rules: Rule[] = [
		{
			...LIMITS,
			id: 1,
			name: "Database servers",
			level: "Critical",
			tags: [{ key: "database", value: "" }],
			enabled: false,
			version: 1
		}
	]
	/** A level without a rule was set by hand. */
	const agents = [
		{ hostname: "pg01", tag: "database", criticality: null as string | null, rule: null as number | null },
		{ hostname: "sql-test", tag: "database", criticality: "Low", rule: null },
		{ hostname: "sql02", tag: "file-server", criticality: null, rule: null },
		{ hostname: "pay01", tag: "PCI", criticality: null, rule: null }
	]
	const json = (route: Route, body: object, status = 200) =>
		route.fulfill({
			status,
			contentType: "application/json",
			body: JSON.stringify({ success: status < 400, message: "", ...body })
		})

	function review({ rule_id, rule }: Change) {
		const matching = agents.filter(a => rule?.tags.some(tag => tag.key === a.tag))
		const changing = matching.filter(a => rule?.enabled && (!a.criticality || a.rule))
		const byHand = matching.filter(a => a.criticality && !a.rule)
		const shown = (some: typeof agents) =>
			some.map(a => ({ ...a, agent_id: "001", customer_code: "ACME", rule: undefined }))
		const same = { criticality: null, rule: null, new_criticality: null, new_rule: null }
		return {
			matching: matching.length,
			changing: changing.length,
			groups: [
				{ ...same, by_hand: false, new_criticality: rule?.level, new_rule: rule?.name, list: changing },
				{ ...same, by_hand: true, list: rule?.enabled ? byHand : [] }
			]
				.filter(group => group.list.length)
				.map(({ list, ...group }) => ({ ...group, agents: list.length, shown: shown(list) })),
			alerts_up: changing.length,
			alerts_down: 0,
			review: JSON.stringify([rule_id, rule, changing.map(a => a.hostname)])
		}
	}

	await context.route(
		url => url.pathname.startsWith("/api/criticality_rules"),
		async route => {
			const request = route.request()
			const [, id] = new URL(request.url()).pathname.replace(/^\/api/, "").split("/criticality_rules/")
			if (request.method() === "GET") {
				const counted = rules.map(rule => ({
					...rule,
					matching: agents.filter(a => rule.tags.some(tag => tag.key === a.tag)).length,
					setting: agents.filter(a => a.rule === rule.id).length
				}))
				return json(route, { rules: counted, automatic_tags: [{ key: "database", value: "PostgreSQL" }] })
			}
			if (id === "preview") return json(route, { review: review(request.postDataJSON()) })

			const body = request.postDataJSON() as { rule: Rule; review: string }
			const change = { rule_id: id ? Number(id) : null, version: null, rule: body.rule }
			if (review(change).review !== body.review) {
				return json(route, { message: "One of these agents changed after the review" }, 409)
			}
			const saved = { ...body.rule, id: change.rule_id ?? rules.length + 1, version: 2 }
			rules.splice(saved.id - 1, 1, saved)
			const changed = agents.filter(a => saved.enabled && a.tag === saved.tags[0]?.key && !a.criticality)
			for (const a of changed) Object.assign(a, { criticality: saved.level, rule: saved.id })
			return json(route, { rule_id: saved.id, changed: changed.length })
		}
	)
	return { rules, agents }
}

const card = (page: Page, name: string) => page.getByTestId("criticality-rule").filter({ hasText: name })

test.describe("criticality rules (#1434)", () => {
	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		await signIn(page)
	})

	test("shows what switching on a rule does, and does it only when told to", async ({ context, page }) => {
		const backend = await installRulesBackend(context)
		await page.goto("/agents/criticality-rules")
		const toggle = card(page, "Database servers").getByRole("switch")
		await expect(toggle).not.toBeChecked({ timeout: 60_000 })
		await expect(card(page, "Database servers").getByTestId("rule-count")).toHaveText("2 agents match")

		await toggle.click()
		const dialog = page.getByRole("dialog").filter({ hasText: "Switch on “Database servers”" })
		await expect(dialog.getByTestId("rule-review-change")).toHaveText("2 agents match. 1 agent changes level.")
		await expect(dialog.getByTestId("rule-review-group")).toHaveText([
			/Not set\s*→\s*Critical\s*pg01/,
			/Set by hand.*sql-test \(Low\)/
		])
		await expect(dialog.getByTestId("rule-review-alerts")).toHaveText("1 open alert gets a higher priority.")
		await dialog.getByRole("button", { name: "Cancel" }).click()
		await expect(dialog).toBeHidden()
		await expect(toggle).not.toBeChecked()
		expect(backend.rules[0]?.enabled).toBe(false)

		await toggle.click()
		await dialog.getByRole("button", { name: "Switch on" }).click()
		await expect(page.getByText("Rule switched on: 1 agent changed level")).toBeVisible()
		await expect(dialog).toBeHidden()
		await expect(toggle).toBeChecked()
		await expect(card(page, "Database servers").getByTestId("rule-count")).toHaveText(
			"2 agents match, 1 gets its level from it"
		)
		expect(backend.agents.map(a => a.criticality)).toEqual(["Critical", "Low", null, null])
	})

	test("reviews again when an agent changed after the review", async ({ context, page }) => {
		const backend = await installRulesBackend(context)
		await page.goto("/agents/criticality-rules")
		await card(page, "Database servers").getByRole("switch").click({ timeout: 60_000 })
		const dialog = page.getByRole("dialog")
		await expect(dialog.getByTestId("rule-review-change")).toContainText("1 agent changes level.")

		for (const a of backend.agents.filter(a => a.hostname === "sql02")) a.tag = "database"
		await dialog.getByRole("button", { name: "Switch on" }).click()
		await expect(page.getByText("One of these agents changed after the review")).toBeVisible()
		await expect(dialog.getByTestId("rule-review-change")).toHaveText("3 agents match. 2 agents change level.")
		expect(backend.rules[0]?.enabled).toBe(false)

		await dialog.getByRole("button", { name: "Switch on" }).click()
		await expect(page.getByText("Rule switched on: 2 agents changed level")).toBeVisible()
	})

	test("adds a rule for a tag typed in", async ({ context, page }) => {
		const backend = await installRulesBackend(context)
		await page.goto("/agents/criticality-rules")
		await page.getByRole("button", { name: "Add rule" }).click({ timeout: 60_000 })
		const dialog = page.getByRole("dialog").filter({ hasText: "Add a criticality rule" })
		await dialog.getByTestId("rule-name").locator("input").fill("Payment systems")
		await dialog.getByTestId("rule-level").click()
		await page.locator(".n-base-select-option").filter({ hasText: "High" }).click()
		await expect(dialog.getByRole("button", { name: "Review" })).toBeDisabled()
		await dialog.getByTestId("rule-tags").click()
		await page.keyboard.type("PCI")
		await page.keyboard.press("Enter")
		// Escape closes the suggestions, not the dialog with everything in it.
		await page.keyboard.press("Escape")
		await dialog.getByRole("button", { name: "Review" }).click()

		await expect(dialog.getByTestId("rule-conditions")).toHaveText(/High\s*for agents with\s*PCI/)
		await expect(dialog.getByTestId("rule-review-change")).toHaveText("1 agent matches. 1 agent changes level.")
		expect(backend.rules).toHaveLength(1)
		await dialog.getByRole("button", { name: "Add rule" }).click()
		await expect(card(page, "Payment systems").getByRole("switch")).toBeChecked()
		expect(backend.rules[1]).toMatchObject({ name: "Payment systems", tags: [{ key: "PCI", value: "" }] })
	})
})
