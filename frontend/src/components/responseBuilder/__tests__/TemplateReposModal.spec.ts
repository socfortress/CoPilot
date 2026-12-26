/**
 * #1473: the Template repos window. It lists the built-in templates and each repo's last read (templates read, files
 * skipped with their reason, an error), as text. An admin sees the customer repos (never a token) and saves one with
 * an empty token field to keep the stored token. An analyst sees the sources only.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import TemplateReposModal from "../TemplateReposModal.vue"

const api = vi.hoisted(() => ({
	templateSources: vi.fn(),
	refreshTemplateSources: vi.fn(),
	templateRepos: vi.fn(),
	testTemplateRepo: vi.fn(),
	setTemplateRepo: vi.fn(),
	deleteTemplateRepo: vi.fn()
}))
const ui = vi.hoisted(() => ({ message: { success: vi.fn(), error: vi.fn() }, dialog: { warning: vi.fn() } }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({ options: { value: [{ label: "Acme (acme)", value: "acme" }] }, loading: { value: false }, load: () => Promise.resolve() })
}))
vi.mock("naive-ui", async importOriginal => {
	const { defineComponent, h } = await import("vue")
	return {
		...(await importOriginal<typeof import("naive-ui")>()),
		// the card's content, in place: no teleport
		NModal: defineComponent((_props, { slots }) => () => h("div", slots.default?.())),
		useMessage: () => ui.message,
		useDialog: () => ui.dialog
	}
})

const SOURCES = {
	data: {
		success: true,
		message: "ok",
		builtin_count: 84,
		socfortress_repo: "socfortress/CoPilot-Playbook-Templates",
		sources: [
			{
				key: "socfortress",
				kind: "socfortress",
				repo: "socfortress/CoPilot-Playbook-Templates",
				branch: "main",
				customer_code: null,
				ok: true,
				error: null,
				fetched_at: "2026-12-18T10:00:00Z",
				template_count: 86,
				skipped: [{ path: "linux/broken.json", reason: "not valid JSON" }],
				truncated: false
			},
			{
				key: "customer:acme",
				kind: "customer",
				repo: "acme/templates",
				branch: "main",
				customer_code: "acme",
				ok: false,
				error: "Repo or branch not found, or the token can't read it.",
				fetched_at: null,
				template_count: 0,
				skipped: [],
				truncated: false
			}
		]
	}
}

function render(isAdmin: boolean) {
	return mount(TemplateReposModal, { props: { show: true, isAdmin } })
}

describe("template repos window (#1473)", () => {
	beforeEach(() => {
		vi.clearAllMocks()
		api.templateSources.mockResolvedValue(SOURCES)
		api.templateRepos.mockResolvedValue({
			data: { success: true, message: "ok", repos: [{ customer_code: "acme", repo: "acme/templates", branch: "main", enabled: true, has_token: true }] }
		})
		api.setTemplateRepo.mockResolvedValue({ data: { success: true, message: "saved" } })
	})

	it("lists the built-in templates and each repo's last read, skipped files and errors included", async () => {
		const w = render(false)
		await flushPromises()
		expect(w.find("[data-test='trepo-builtin']").text()).toContain("84 template(s)")
		const rows = w.findAll("[data-test='trepo-source']").map(r => r.text())
		expect(rows[0]).toContain("SOCFortress repo")
		expect(rows[0]).toContain("86 template(s)")
		expect(rows[0]).toContain("1 file(s) skipped")
		expect(w.find("[data-test='trepo-skipped']").text()).toContain("linux/broken.json")
		expect(rows[1]).toContain("acme repo")
		expect(rows[1]).toContain("Repo or branch not found")
		// an analyst sees no customer repos and no Read again
		expect(api.templateRepos).not.toHaveBeenCalled()
		expect(w.find("[data-test='trepo-add']").exists()).toBe(false)
		expect(w.find("[data-test='trepo-refresh']").exists()).toBe(false)
	})

	it("an admin sees the customer repos, never a token, and an empty token field keeps the stored one", async () => {
		const w = render(true)
		await flushPromises()
		const repo = w.find("[data-test='trepo-repo']").text()
		expect(repo).toContain("acme/templates@main")
		expect(repo).toContain("token set")
		await w.findAll("[data-test='trepo-repo'] button")[0].trigger("click")
		await flushPromises()
		await w.find("[data-test='trepo-save']").trigger("click")
		await flushPromises()
		expect(api.setTemplateRepo).toHaveBeenCalledWith("acme", { repo: "acme/templates", branch: "main", token: null, enabled: true })
	})
})
