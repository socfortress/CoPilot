/**
 * The SOCFortress packs tab (#1447): what it reads, what it shows, and that only a reviewed deploy changes the manager
 * (the wizard and the deployments have their own specs).
 */
import type { PacksOverview, PackStatus, SyncStatus } from "@/types/wazuh-rule-packs"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import RulePacks from "../RulePacks.vue"

const api = vi.hoisted(() => ({
	status: vi.fn(),
	packs: vi.fn(),
	checkNow: vi.fn(),
	upload: vi.fn(),
	setIgnored: vi.fn(),
	fileDiff: vi.fn(),
	preview: vi.fn(),
	deploy: vi.fn(),
	deployments: vi.fn(),
	deployment: vi.fn(),
	rollback: vi.fn()
}))
const message = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }))
const router = vi.hoisted(() => ({ query: {} as Record<string, string>, push: vi.fn(), replace: vi.fn() }))

vi.mock("@/api", () => ({ default: { wazuhRulePacks: api } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("vue-router", () => ({
	useRoute: () => ({ query: router.query }),
	useRouter: () => ({ push: router.push, replace: router.replace })
}))

enableAutoUnmount(afterEach)

const RELEASE = {
	sequence: 742,
	commit: "6c283d4cc55d99db30b2c060baad71c8866a0b79",
	created_at: "2026-12-14T04:43:18Z",
	key_id: "wazuh-rules-release-2026-12",
	bundle_sha256: "a".repeat(64),
	manifest_sha256: "b".repeat(64),
	stored_at: "2026-12-14T05:00:00Z",
	source: "github" as const,
	uploaded_by: null,
	etag: null,
	previous_sequence: 736,
	changed_packs: ["windows-sysmon"]
}

function pack(id: string, state: PackStatus["state"], extra: Partial<PackStatus> = {}): PackStatus {
	return {
		id,
		title: `Pack ${id}`,
		summary: `What ${id} detects`,
		folder: id,
		ranges: ["100000-100999"],
		state,
		changed_in: 740,
		changed_since_previous: false,
		ignored: false,
		rule_count: 12,
		files: [],
		prerequisites: [],
		review_by: [],
		readme: null,
		warnings: [],
		...extra
	}
}

function overview(packs: PackStatus[]): PacksOverview {
	return {
		release: RELEASE,
		wazuh_tested: ["4.14.7"],
		manager: {
			reachable: true,
			error: null,
			version: "v4.14.7",
			cluster_enabled: false,
			read_at: "2026-12-14T05:01:00Z"
		},
		counts: {
			packs: packs.length,
			up_to_date: packs.filter(p => p.state === "up_to_date").length,
			update_available: packs.filter(p => p.state === "update_available" && !p.ignored).length,
			not_installed: packs.filter(p => p.state === "not_installed").length,
			changed_here: packs.filter(p => p.state === "changed_here").length,
			partly_installed: 0,
			unknown: 0,
			ignored: 0,
			retired_installed: 0
		},
		packs,
		retired: [],
		local_files: [{ name: "local_rules.xml", dir: "etc/rules" }]
	}
}

const STATUS: SyncStatus = {
	enabled: true,
	url: "https://raw.githubusercontent.com/socfortress/Wazuh-Rules/release/bundle.json",
	trusted_key_ids: ["wazuh-rules-release-2026-12"],
	running: false,
	release: RELEASE,
	last_check: {
		checked_at: "2026-12-14T05:00:00Z",
		outcome: "stored",
		message: "Release 742 was stored.",
		sequence: 742,
		trigger: "scheduled"
	}
}

beforeEach(() => {
	setActivePinia(createPinia())
	vi.clearAllMocks()
	router.query = {}
	api.deployments.mockResolvedValue({ data: [] })
	api.status.mockResolvedValue({ data: STATUS })
	api.packs.mockResolvedValue({
		data: overview([
			pack("windows-sysmon", "update_available", { changed_since_previous: true }),
			pack("office365", "up_to_date"),
			pack("misp", "changed_here", {
				files: [
					{
						name: "100620-misp.xml",
						dir: "etc/rules",
						state: "changed_here",
						reason: "edited",
						installed_as: null,
						leftovers: [],
						rule_count: 4,
						disabled_rules: []
					}
				]
			})
		])
	})
})

describe("the SOCFortress packs tab", () => {
	it("shows the stored release, the last check and every pack, updates first", async () => {
		const wrapper = mount(RulePacks)
		await flushPromises()
		expect(api.packs).toHaveBeenCalledWith(false, expect.anything())
		const text = wrapper.text()
		expect(text).toContain("SOCFortress release 742")
		expect(text).toContain("Release 742 was stored.")
		// Whole sentences: no "abc , from GitHub" from text that follows an element.
		expect(wrapper.find("[data-testid='rule-packs-release']").text()).toMatch(
			/^Published \S.*, fetched from GitHub on \S.* · commit\s*6c283d4cc55d$/
		)
		expect(wrapper.find("[data-testid='rule-packs-note']").text()).toBe(
			"This compares each pack with the manager's own rule and decoder files. Only a deploy or a rollback, " +
				"each reviewed first, changes them and restarts the manager. The manager runs Wazuh 4.14.7. " +
				"This release was tested on Wazuh 4.14.7."
		)
		const rows = wrapper.findAll("[data-testid^='pack-']").map(row => row.attributes("data-testid"))
		expect(rows).toEqual(["pack-windows-sysmon", "pack-misp", "pack-office365"])
		expect(wrapper.find("[data-testid='pack-windows-sysmon']").text()).toContain("Update available")
		expect(wrapper.find("[data-testid='pack-windows-sysmon']").text()).toContain("New in this release")
		expect(text).toContain("local_rules.xml")
	})

	it("opens a pack in the URL, so Back closes it", async () => {
		const wrapper = mount(RulePacks)
		await flushPromises()
		await wrapper.find("[data-testid='pack-misp']").trigger("click")
		expect(router.push).toHaveBeenCalledWith({ query: { tab: "packs", pack: "misp" } })
	})

	it("checks now and reads the packs again", async () => {
		api.checkNow.mockResolvedValue({
			data: { ...STATUS.last_check, outcome: "up_to_date", message: "No newer release." }
		})
		const wrapper = mount(RulePacks)
		await flushPromises()
		const button = wrapper.findAll("button").find(b => b.text() === "Check now")
		expect(button).toBeDefined()
		await button?.trigger("click")
		await flushPromises()
		expect(message.success).toHaveBeenCalledWith("No newer release.", expect.anything())
		expect(api.packs).toHaveBeenCalledTimes(2)
	})

	it("lists the deployments, and reviews a deploy before anything is written", async () => {
		api.preview.mockReturnValue(new Promise(() => {}))
		const wrapper = mount(RulePacks, { attachTo: document.body })
		await flushPromises()
		expect(api.deployments).toHaveBeenCalledTimes(1)
		expect(wrapper.find("[data-testid='deployment-history']").text()).toContain("No deploy yet")
		await wrapper.find("[data-testid='rule-packs-deploy']").trigger("click")
		await flushPromises()
		const chosen = [...document.querySelectorAll<HTMLElement>("[data-testid^='deploy-choose-']")]
			.filter(row => row.querySelector(".n-checkbox--checked"))
			.map(row => row.dataset.testid)
		expect(chosen).toEqual(["deploy-choose-windows-sysmon"])
		expect(api.preview).not.toHaveBeenCalled()
		expect(api.deploy).not.toHaveBeenCalled()
		document.body.innerHTML = ""
	})

	it("says why there is nothing to show", async () => {
		api.status.mockResolvedValue({ data: { ...STATUS, release: null, last_check: null, trusted_key_ids: [] } })
		api.packs.mockResolvedValue({ data: { ...overview([]), release: null } })
		const wrapper = mount(RulePacks)
		await flushPromises()
		expect(wrapper.text()).toContain("No SOCFortress release stored yet")
		expect(wrapper.text()).toContain("trusts no SOCFortress release key yet")
	})
})
