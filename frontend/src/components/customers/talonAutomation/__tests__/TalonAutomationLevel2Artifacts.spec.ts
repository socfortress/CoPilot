/**
 * The customer's level-2 artifacts (talon-analyst plan AP-6a, SPEC D105) on the AI Automation
 * section: every level-2 artifact CoPilot knows, in words, with what it is always sent with; only an
 * approved one can be ticked, one already listed can always be unticked; the approval's pin state
 * (a changed definition, one not checked); a notice while nothing is approved; and a failed read of
 * the collection setting shows no pin state, never a wrong one.
 */
import type { TalonCollectionSettings } from "@/api/endpoints/talonAutomation"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import TalonAutomationLevel2Artifacts from "../TalonAutomationLevel2Artifacts.vue"

const getCollectionSettings = vi.fn()

vi.mock("@/api", () => ({
	default: { talonAutomation: { getCollectionSettings: (...a: unknown[]) => getCollectionSettings(...a) } }
}))

const DNS = "Windows.System.DNSCache"
const PREFETCH = "Windows.Forensics.Prefetch"
const NETSTAT = "Windows.Network.NetstatEnriched"
const EVTX = "Windows.EventLogs.EvtxHunter"
const USERS = "Linux.Sys.Users"

/** CoPilot's level-2 catalogue (talon_catalogue.LEVEL_2_ARTIFACTS): artifact → pins. */
const CATALOGUE: Record<string, Record<string, string>> = {
	[NETSTAT]: { DumpProcess: "N", KillProcess: "N" },
	"Windows.Persistence.PermanentWMIEvents": {},
	[DNS]: {},
	"Windows.Sys.Users": {},
	[PREFETCH]: {},
	[EVTX]: {},
	[USERS]: {},
	"Linux.Sys.LastUserLogin": {},
	"Linux.Ssh.AuthorizedKeys": { AlsoUpload: "N" },
	"Linux.Syslog.SSHLogin": {}
}

function settings(over: Partial<TalonCollectionSettings> = {}): TalonCollectionSettings {
	return {
		success: true,
		message: "Talon collection setting retrieved",
		level_2_artifacts: [DNS, NETSTAT, PREFETCH],
		level_2_catalogue: CATALOGUE,
		level_2_definitions_match: { [DNS]: true, [NETSTAT]: true, [PREFETCH]: false },
		...over
	}
}

function render(
	props: { approved?: string[] | null; stored?: string[] | null; modelValue?: string[]; disabled?: boolean } = {}
) {
	const wrapper = mount(TalonAutomationLevel2Artifacts, {
		props: {
			approved: props.approved === undefined ? [DNS, NETSTAT, PREFETCH] : props.approved,
			stored: props.stored === undefined ? [DNS, USERS] : props.stored,
			modelValue: props.modelValue ?? [DNS, USERS],
			disabled: props.disabled ?? false,
			"onUpdate:modelValue": (value: string[]) => wrapper.setProps({ modelValue: value })
		}
	})
	return wrapper
}

type Wrapper = ReturnType<typeof render>

function row(wrapper: Wrapper, name: string) {
	return wrapper.get(`[data-testid="automation-level-2-artifact-${name}"]`)
}

function check(wrapper: Wrapper, name: string) {
	return wrapper.get(`[data-testid="automation-level-2-artifact-${name}-check"]`)
}

function tag(wrapper: Wrapper, name: string) {
	const found = wrapper.find(`[data-testid="automation-level-2-artifact-${name}-tag"]`)
	return found.exists() ? found.text() : null
}

function isChecked(wrapper: Wrapper, name: string) {
	return check(wrapper, name).classes().includes("n-checkbox--checked")
}

function isDisabled(wrapper: Wrapper, name: string) {
	return check(wrapper, name).classes().includes("n-checkbox--disabled")
}

function emitted(wrapper: Wrapper) {
	return wrapper.emitted("update:modelValue")?.at(-1)?.[0]
}

enableAutoUnmount(afterEach)

describe("the level-2 artifacts list", () => {
	beforeEach(() => {
		getCollectionSettings.mockReset().mockResolvedValue({ data: settings() })
	})

	it("lists every level-2 artifact in words, with what it is always sent with", async () => {
		const wrapper = render()
		await flushPromises()
		expect(getCollectionSettings).toHaveBeenCalledWith(expect.any(AbortSignal))
		expect(wrapper.findAll('[data-testid^="automation-level-2-artifact-"][data-testid$="-check"]')).toHaveLength(10)
		expect(row(wrapper, DNS).text()).toContain("DNS cache")
		expect(row(wrapper, DNS).text()).toContain(DNS)
		expect(wrapper.get(`[data-testid="automation-level-2-artifact-${NETSTAT}-pins"]`).text()).toBe(
			"Always sent with DumpProcess=N, KillProcess=N."
		)
		expect(wrapper.find(`[data-testid="automation-level-2-artifact-${DNS}-pins"]`).exists()).toBe(false)
		expect(row(wrapper, EVTX).text()).toContain("Runs unfiltered")
		expect(wrapper.find('[data-testid="automation-level-2-none-approved"]').exists()).toBe(false)
	})

	it("ticks only approved artifacts, and a listed one that isn't approved can only be unticked", async () => {
		const wrapper = render()
		await flushPromises()
		// Approved: tickable. Listed but not approved: ticked, tagged, and can be taken off.
		expect(isChecked(wrapper, DNS) && !isDisabled(wrapper, DNS)).toBe(true)
		expect(isChecked(wrapper, USERS) && !isDisabled(wrapper, USERS)).toBe(true)
		expect(tag(wrapper, USERS)).toBe("Not approved: won't run")
		// Neither approved nor listed: shown, but can't be ticked.
		expect(isDisabled(wrapper, EVTX)).toBe(true)
		expect(tag(wrapper, EVTX)).toBe("Not approved for this CoPilot")
		await check(wrapper, EVTX).trigger("click")
		expect(wrapper.emitted("update:modelValue")).toBeUndefined()

		await check(wrapper, NETSTAT).trigger("click")
		expect(emitted(wrapper)).toEqual([DNS, USERS, NETSTAT].sort())
		await check(wrapper, USERS).trigger("click")
		expect(emitted(wrapper)).toEqual([NETSTAT, DNS].sort())
		// Once off the list, a name that isn't approved can't be put back.
		expect(isDisabled(wrapper, USERS)).toBe(true)
	})

	it("says when an approved artifact's definition changed, or couldn't be checked", async () => {
		getCollectionSettings.mockResolvedValue({
			data: settings({ level_2_definitions_match: { [DNS]: true, [NETSTAT]: null, [PREFETCH]: false } })
		})
		const wrapper = render()
		await flushPromises()
		expect(tag(wrapper, DNS)).toBeNull()
		expect(tag(wrapper, PREFETCH)).toBe("Definition changed: won't run until approved again")
		expect(tag(wrapper, NETSTAT)).toBe("Definition not checked")
	})

	it("says once when nothing is approved for this CoPilot yet, and still flags a listed name", async () => {
		getCollectionSettings.mockResolvedValue({
			data: settings({ level_2_artifacts: null, level_2_definitions_match: {} })
		})
		const wrapper = render({ approved: null, stored: [USERS], modelValue: [USERS] })
		await flushPromises()
		expect(wrapper.get('[data-testid="automation-level-2-none-approved"]').text()).toContain(
			"No level-2 artifacts are approved for this CoPilot yet"
		)
		expect(isDisabled(wrapper, DNS)).toBe(true)
		expect(tag(wrapper, DNS)).toBeNull() // the notice says it, not every row
		expect(tag(wrapper, USERS)).toBe("Not approved: won't run")
		expect(isDisabled(wrapper, USERS)).toBe(false) // a listed name can still be taken off
	})

	it("shows no pin state when the collection setting can't be read, and still lists what it knows", async () => {
		getCollectionSettings.mockRejectedValue(Object.assign(new Error("404"), { response: { status: 404 } }))
		const wrapper = render()
		await flushPromises()
		const names = wrapper
			.findAll('[data-testid^="automation-level-2-artifact-"][data-testid$="-check"]')
			.map(found => found.attributes("data-testid"))
		expect(names).toEqual([USERS, PREFETCH, NETSTAT, DNS].map(name => `automation-level-2-artifact-${name}-check`))
		expect(tag(wrapper, PREFETCH)).toBeNull() // never "changed" from a read that failed
		expect(wrapper.get('[data-testid="automation-level-2-pins-unknown"]').text()).toContain("couldn't be read")
	})

	it("can't be changed while the policy saves", async () => {
		const wrapper = render({ disabled: true })
		await flushPromises()
		expect(isDisabled(wrapper, DNS) && isDisabled(wrapper, NETSTAT)).toBe(true)
		await check(wrapper, NETSTAT).trigger("click")
		expect(wrapper.emitted("update:modelValue")).toBeUndefined()
	})
})
