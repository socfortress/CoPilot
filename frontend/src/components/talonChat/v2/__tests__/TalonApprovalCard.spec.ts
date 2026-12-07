/**
 * The approval card (M5-11b, and the review of #1270): everything it shows comes from `GET
 * /api/talon/actions/{id}`; every value is text inside `<bdi>`, invisible and direction-changing
 * characters escaped with a warning; the reason is untrusted text; a comment is raw in a capped box
 * with its links highlighted, never clickable; provenance is a banner. Approve / Deny follow
 * `can_decide`, Withdraw `is_requester` while pending; every Approve confirms, naming the action,
 * target and customer from the record, which the button row shows too. A decision in flight
 * disables the buttons of every card of the proposal; a lost answer says so until a read shows what
 * happened; a confirm closes when the record moves on; a 404 hides the old record.
 *
 * Endpoint actions (talon-analyst's endpoint actions plan, EA-4): a command is a `<pre>` of text
 * nodes, whole, its counts shown and its tabs and trailing spaces marked, never markup, Markdown or
 * links; its shell, shape and risk labels; a collection's parameters as a table; the new provenance
 * banners; the confirm names the host and the command's first line.
 *
 * A single file's card (talon-analyst AP-6b, D107): its path whole, in the command's renderer, on the
 * card and in the confirm, with what it holds that could mislead; what named it; and where the file is
 * once approved.
 */
import type { TalonAction } from "@/types/talonActions"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import { DECISION_LOST, knownAction, resetTalonActions, TALON_CARDS_FAST_MS } from "../actionCards"
import {
	CARD_PROVENANCE_INJECTION,
	CARD_PROVENANCE_UNTRUSTED,
	DOWNGRADE_FLAGGED,
	DOWNGRADE_OTHER,
	DOWNGRADE_POLICY,
	HIDDEN_CHARS_WARNING,
	PROVENANCE_COPIED,
	PROVENANCE_ENDPOINT_OUTPUT,
	PROVENANCE_INJECTION,
	PROVENANCE_UNTRUSTED,
	PROVENANCE_WEB,
	RISK_LABELS_NOTE
} from "../approvals"
import TalonApprovalCard from "../TalonApprovalCard.vue"
import {
	APPROVAL_ID,
	axiosError,
	collectAction,
	commandAction,
	FILE_PATH,
	FILE_SHA256,
	fileCard,
	investigationCard,
	JOB_ID,
	listOf,
	quarantineAction,
	response,
	startedFileCard,
	talonAction
} from "./fixtures"

const get = vi.fn()
const list = vi.fn()
const approve = vi.fn()
const deny = vi.fn()
const withdraw = vi.fn()

vi.mock("@/api", () => ({
	default: {
		talonActions: {
			get: (...a: unknown[]) => get(...a),
			list: (...a: unknown[]) => list(...a),
			approve: (...a: unknown[]) => approve(...a),
			deny: (...a: unknown[]) => deny(...a),
			withdraw: (...a: unknown[]) => withdraw(...a)
		}
	}
}))
vi.mock("@/stores/settings", () => ({ useSettingsStore: () => ({ dateFormat: { datetime: "yyyy-MM-dd HH:mm" } }) }))

/** RouterLink without a router: the target as data. */
const RouterLinkStub = defineComponent({
	name: "RouterLink",
	props: { to: { type: Object, required: true } },
	setup:
		(props, { slots }) =>
		() =>
			h("a", { "data-to": JSON.stringify(props.to) }, slots.default?.())
})

/** NModal without teleport or transitions: its content only while shown. */
const ModalStub = defineComponent({
	name: "Modal",
	props: { show: { type: Boolean, default: false } },
	setup:
		(props, { slots }) =>
		() =>
			props.show ? h("div", { "data-testid": "modal-stub" }, [slots.default?.(), slots.footer?.()]) : null
})

const RLO = "\u202E"
const HOSTILE_REASON = `<a href="https://evil.invalid">click</a> <img src=x onerror="alert(1)"> **bold** [x](https://evil.invalid/y) ![x](https://evil.invalid/pixel.png)`

function render(props: { alertPage?: boolean } = {}) {
	return mount(TalonApprovalCard, {
		props: { approvalId: APPROVAL_ID, ...props },
		global: { stubs: { Icon: true, RouterLink: RouterLinkStub, NModal: ModalStub, Modal: ModalStub } }
	})
}

type Wrapper = ReturnType<typeof render>

async function mounted(action: TalonAction, props: { alertPage?: boolean } = {}) {
	get.mockResolvedValueOnce(response(action))
	const wrapper = render(props)
	await flushPromises()
	return wrapper
}

function find(wrapper: Wrapper, id: string) {
	return wrapper.find(`[data-testid="talon-approval-${id}"]`)
}

function deferred<T>() {
	let resolve: (value: T) => void = () => {}
	const promise = new Promise<T>(res => (resolve = res))
	return { promise, resolve }
}

async function approveAndConfirm(wrapper: Wrapper) {
	await find(wrapper, "approve").trigger("click")
	await find(wrapper, "confirm-run").trigger("click")
}

enableAutoUnmount(afterEach)

describe("talon approval card", () => {
	beforeEach(() => {
		resetTalonActions()
		for (const fn of [get, list, approve, deny, withdraw]) fn.mockReset()
		list.mockResolvedValue(listOf([]))
	})
	afterEach(() => {
		vi.useRealTimers()
	})

	it("reads the proposal by its id and shows the GET's action, target, customer and arguments", async () => {
		const wrapper = await mounted(talonAction())
		expect(get).toHaveBeenCalledWith(APPROVAL_ID, expect.any(AbortSignal))
		expect(find(wrapper, "title").text()).toBe("Set the alert's status")
		expect(find(wrapper, "customer").text()).toBe("ACME")
		const link = find(wrapper, "alert-link")
		expect(link.text()).toBe("Alert #840")
		expect(JSON.parse(link.attributes("data-to") as string)).toEqual({
			name: "IncidentManagement-Alert",
			params: { id: "840" }
		})
		expect(find(wrapper, "arg-status").text()).toBe("CLOSED")
		expect(find(wrapper, "status").text()).toBe("Waiting for a decision")
		expect(find(wrapper, "requester").text()).toBe("Requested by you")
		expect(find(wrapper, "expiry").text()).toBe("Expires in 4h 0m")
		expect(find(wrapper, "hidden-chars").exists()).toBe(false)
		expect(knownAction(APPROVAL_ID)?.action?.state).toBe("pending")
	})

	it("another requester is named by their CoPilot user name, or their id when gone", async () => {
		const named = await mounted(talonAction({ is_requester: false, requester_username: "bob" }))
		expect(find(named, "requester").text()).toBe("Requested by bob")
		named.unmount()
		resetTalonActions()
		const orphan = await mounted(
			talonAction({ is_requester: false, requester_username: null, requester_user_id: "12" })
		)
		expect(find(orphan, "requester").text()).toBe("Requested by CoPilot user #12")
	})

	it("a host target shows the host name and the agent id", async () => {
		const wrapper = await mounted(quarantineAction())
		expect(find(wrapper, "hostname").text()).toBe("WIN-DC01")
		expect(find(wrapper, "agent").text()).toBe("· agent 001")
		expect(find(wrapper, "alert-link").exists()).toBe(false)
	})

	it("the model's reason with markup renders as text only, labelled untrusted", async () => {
		const wrapper = await mounted(talonAction({ reason: HOSTILE_REASON }))
		const reason = find(wrapper, "reason")
		expect(reason.text()).toContain("untrusted")
		expect(find(wrapper, "reason-text").text()).toBe(HOSTILE_REASON)
		for (const tag of ["a", "img", "strong", "em", "script"]) expect(reason.find(tag).exists()).toBe(false)
		expect(reason.find("[href]").exists()).toBe(false)
		expect(reason.find("[src]").exists()).toBe(false)
	})

	it("every value from the record is isolated in <bdi>", async () => {
		const wrapper = await mounted(
			talonAction({ action: "comment_on_alert", args: { alert_id: 840, comment: "hi" } })
		)
		for (const id of ["customer", "reason-text", "comment-text", "arg-alert_id", "summary"]) {
			expect(find(wrapper, id).find("bdi").exists(), id).toBe(true)
		}
	})

	it("a comment is shown raw in a capped box, its links highlighted but not clickable", async () => {
		const comment =
			"See https://evil.invalid/a?b=1 and www.example.org, or evil.invalid/path — [x](hxxp://bad.example/p) <a href=x>y</a>"
		const wrapper = await mounted(
			talonAction({ action: "comment_on_alert", args: { alert_id: 840, comment }, links: true })
		)
		const block = find(wrapper, "comment")
		expect(block.text()).toContain("Comment text (from the model, posted as written)")
		const box = find(wrapper, "comment-text")
		expect(box.text()).toBe(comment)
		expect(box.classes()).toEqual(expect.arrayContaining(["max-h-60", "overflow-auto"]))
		const links = box.findAll('[data-testid="talon-untrusted-link"]')
		expect(links.map(l => l.text())).toEqual([
			"https://evil.invalid/a?b=1",
			"www.example.org",
			"evil.invalid/path",
			"hxxp://bad.example/p"
		])
		for (const l of links) expect(l.element.tagName).toBe("SPAN")
		expect(block.find("a").exists()).toBe(false)
		expect(block.find("[href]").exists()).toBe(false)
		expect(find(wrapper, "links-note").text()).toMatch(/shown, not opened/)
		// The comment is shown once, in its box: the arguments only point to it.
		expect(find(wrapper, "arg-comment").text()).toBe("shown below")
	})

	it("a bidi override can't forge a link: it is escaped, with a warning", async () => {
		const forged = `https://evil.invalid/${RLO}moc.tfosorcim.www//:sptth`
		const wrapper = await mounted(
			talonAction({ action: "comment_on_alert", args: { alert_id: 840, comment: forged } })
		)
		const box = find(wrapper, "comment-text")
		expect(box.text()).not.toContain(RLO)
		expect(box.text()).toContain("⟨U+202E⟩")
		expect(box.findAll('[data-testid="talon-untrusted-link"]')[0].text()).toBe("https://evil.invalid/")
		expect(find(wrapper, "hidden-chars").text()).toBe(HIDDEN_CHARS_WARNING)
	})

	it("hidden characters are escaped in every value: host, customer, reason, CoPilot's texts, the dialog", async () => {
		const zw = "\u200B"
		const wrapper = await mounted(
			quarantineAction({
				customer_code: `AC${zw}ME`,
				reason: `fine${RLO}enif`,
				target: {
					customer_code: "ACME",
					agent_id: `0${zw}01`,
					velociraptor_id: "C.1234567890abcdef",
					hostname: `WIN${RLO}-DC01`
				},
				state_reason: `odd${zw}`
			})
		)
		expect(find(wrapper, "hidden-chars").exists()).toBe(true)
		expect(find(wrapper, "customer").text()).toBe("AC⟨U+200B⟩ME")
		expect(find(wrapper, "hostname").text()).toBe("WIN⟨U+202E⟩-DC01")
		expect(find(wrapper, "agent").text()).toBe("· agent 0⟨U+200B⟩01")
		expect(find(wrapper, "reason-text").text()).toBe("fine⟨U+202E⟩enif")
		expect(find(wrapper, "state-reason").text()).toBe("odd⟨U+200B⟩")
		expect(wrapper.text()).not.toMatch(/[\u200B\u202E]/)
		await find(wrapper, "approve").trigger("click")
		expect(find(wrapper, "confirm-text").text()).toContain("WIN⟨U+202E⟩-DC01")
		expect(find(wrapper, "confirm-text").text()).not.toMatch(/[\u200B\u202E]/)
		expect(find(wrapper, "approve").attributes("aria-label")).not.toMatch(/[\u200B\u202E]/)
	})

	it.each([
		["injection_detected", PROVENANCE_INJECTION],
		["untrusted_seen", PROVENANCE_UNTRUSTED],
		["web_used", PROVENANCE_WEB]
	])("provenance %s shows its banner", async (flag, text) => {
		const wrapper = await mounted(talonAction({ provenance: { [flag]: true } }))
		const banners = wrapper.findAll('[data-testid="talon-approval-provenance"]')
		expect(banners.map(b => b.attributes("data-flag"))).toEqual([flag])
		expect(banners[0].text()).toBe(text)
	})

	it.each<[Partial<TalonAction>, string[]]>([
		[{ can_decide: true, is_requester: true }, ["approve", "deny", "withdraw"]],
		[{ can_decide: true, is_requester: false }, ["approve", "deny"]],
		[{ can_decide: false, is_requester: true }, ["withdraw"]],
		[{ can_decide: false, is_requester: false }, []],
		[{ can_decide: false, is_requester: true, state: "executed", talon_status: "executed" }, []],
		[{ can_decide: false, is_requester: true, expired: true }, []]
	])("buttons follow can_decide and is_requester (%o)", async (extra, shown) => {
		const wrapper = await mounted(talonAction(extra))
		for (const id of ["approve", "deny", "withdraw"]) {
			expect(find(wrapper, id).exists(), id).toBe(shown.includes(id))
		}
	})

	it.each<[string, Partial<TalonAction>, string]>([
		["set_alert_status", {}, "Approve: set Alert #840 to CLOSED for customer ACME"],
		[
			"assign_alert",
			{ args: { alert_id: 840, assigned_to: "bob" } },
			"Approve: assign Alert #840 to bob for customer ACME"
		],
		[
			"comment_on_alert",
			{ args: { alert_id: 840, comment: "x" } },
			"Approve: comment on Alert #840 for customer ACME"
		]
	])("every Approve confirms first (%s), naming the action, target and customer", async (name, extra, summary) => {
		const wrapper = await mounted(talonAction({ action: name, ...extra }))
		expect(find(wrapper, "summary").text()).toBe(summary)
		expect(find(wrapper, "approve").attributes("aria-label")).toBe(summary)
		await find(wrapper, "approve").trigger("click")
		expect(approve).not.toHaveBeenCalled()
		expect(find(wrapper, "confirm-text").text()).toContain(summary)

		await find(wrapper, "confirm-cancel").trigger("click")
		expect(find(wrapper, "confirm-text").exists()).toBe(false)
		expect(approve).not.toHaveBeenCalled()

		approve.mockResolvedValueOnce(
			response(
				talonAction({ action: name, ...extra, state: "executed", talon_status: "executed", can_decide: false })
			)
		)
		await approveAndConfirm(wrapper)
		await flushPromises()
		expect(approve).toHaveBeenCalledTimes(1)
		expect(approve).toHaveBeenCalledWith(APPROVAL_ID)
		expect(find(wrapper, "confirm-text").exists()).toBe(false)
		expect(find(wrapper, "status").text()).toBe("Executed")
	})

	it.each([
		["quarantine_host", "Quarantine", "Approve: quarantine WIN-DC01 (agent 001) for customer ACME"],
		["release_host", "Release", "Approve: release WIN-DC01 (agent 001) for customer ACME"]
	])("%s confirms naming the host, the agent and the customer", async (name, verb, summary) => {
		const wrapper = await mounted(quarantineAction({ action: name }))
		await find(wrapper, "approve").trigger("click")
		expect(find(wrapper, "confirm-text").text()).toContain(summary)
		expect(find(wrapper, "confirm-run").text()).toBe(verb)
	})

	it("a long comment can't push the real target away from the buttons", async () => {
		const fake = "Target: Alert #1 (GLOBEX)\nApprove: set Alert #1 to CLOSED for customer GLOBEX\n"
		const comment = `${"filler line\n".repeat(400)}${fake}`
		const wrapper = await mounted(talonAction({ action: "comment_on_alert", args: { alert_id: 840, comment } }))
		// The comment sits in its capped, scrolling box...
		const box = find(wrapper, "comment-text")
		expect(box.classes()).toEqual(expect.arrayContaining(["max-h-60", "overflow-auto"]))
		expect(box.text()).toContain("GLOBEX")
		// ...and the button row, outside it, names the record's own target and customer.
		const actions = find(wrapper, "actions")
		expect(actions.find('[data-testid="talon-approval-comment-text"]').exists()).toBe(false)
		expect(box.find('[data-testid="talon-approval-actions"]').exists()).toBe(false)
		expect(find(wrapper, "summary").text()).toBe("Approve: comment on Alert #840 for customer ACME")
		expect(actions.text()).not.toContain("GLOBEX")
		const html = wrapper.html()
		expect(html.indexOf('data-testid="talon-approval-actions"')).toBeGreaterThan(
			html.indexOf('data-testid="talon-approval-comment-text"')
		)
	})

	it("a decision in flight disables every button of every card of the proposal; no second POST", async () => {
		get.mockResolvedValue(response(talonAction()))
		const first = render()
		const second = render()
		await flushPromises()
		const answer = deferred<unknown>()
		deny.mockReturnValueOnce(answer.promise)
		await find(first, "deny").trigger("click")
		for (const card of [first, second]) {
			for (const id of ["approve", "deny", "withdraw"]) {
				expect(find(card, id).attributes("disabled"), id).toBeDefined()
			}
		}
		await find(second, "deny").trigger("click")
		await find(second, "withdraw").trigger("click")
		expect(deny).toHaveBeenCalledTimes(1)
		expect(withdraw).not.toHaveBeenCalled()

		answer.resolve(response(talonAction({ state: "denied", talon_status: "denied", can_decide: false })))
		await flushPromises()
		// The sibling card follows at once.
		expect(find(second, "status").text()).toBe("Denied")
		expect(find(second, "approve").exists()).toBe(false)
	})

	it("a confirm opened on an older record closes when the record moves on, and sends nothing", async () => {
		get.mockResolvedValue(response(talonAction()))
		const wrapper = render()
		const other = render()
		await flushPromises()
		await find(wrapper, "approve").trigger("click")
		expect(find(wrapper, "confirm-run").exists()).toBe(true)
		// Decided from the other card meanwhile.
		deny.mockResolvedValueOnce(
			response(talonAction({ state: "denied", talon_status: "denied", can_decide: false }))
		)
		await find(other, "deny").trigger("click")
		await flushPromises()
		expect(find(wrapper, "confirm-run").exists()).toBe(false)
		expect(approve).not.toHaveBeenCalled()
	})

	it("withdraw is the requester's, while pending", async () => {
		const wrapper = await mounted(talonAction({ can_decide: false }))
		withdraw.mockResolvedValueOnce(
			response(
				talonAction({ can_decide: false, state: "withdrawn", talon_status: "withdrawn" }),
				true,
				"Action withdrawn"
			)
		)
		await find(wrapper, "withdraw").trigger("click")
		await flushPromises()
		expect(withdraw).toHaveBeenCalledWith(APPROVAL_ID)
		expect(find(wrapper, "status").text()).toBe("Withdrawn")
		expect(find(wrapper, "withdraw").exists()).toBe(false)
	})

	it("the backend's refusal is shown as its text, and the record read again", async () => {
		const wrapper = await mounted(talonAction())
		approve.mockRejectedValueOnce(
			axiosError(409, { success: false, message: "someone else is deciding this action <b>now</b>" })
		)
		get.mockResolvedValueOnce(response(talonAction({ state: "claiming", can_decide: false })))
		await approveAndConfirm(wrapper)
		await flushPromises()
		const error = find(wrapper, "error")
		expect(error.text()).toBe("someone else is deciding this action <b>now</b>")
		expect(error.find("b").exists()).toBe(false)
		expect(get).toHaveBeenCalledTimes(2)
		expect(find(wrapper, "status").text()).toBe("Being decided")
	})

	it.each([[502], [504], [null]])(
		"an approve whose answer is lost (%s) says so, until a read shows the outcome",
		async status => {
			vi.useFakeTimers()
			const wrapper = await mounted(talonAction())
			approve.mockRejectedValueOnce(
				status === null
					? Object.assign(new Error("Network Error"), { isAxiosError: true })
					: axiosError(status, "<html>")
			)
			// The first read after: still running; the next: run.
			get.mockResolvedValueOnce(
				response(talonAction({ state: "executing", talon_status: "approved", can_decide: false }))
			).mockResolvedValue(
				response(talonAction({ state: "executed", talon_status: "executed", can_decide: false }))
			)
			list.mockResolvedValue(
				listOf([talonAction({ state: "executed", talon_status: "executed", can_decide: false })])
			)
			await approveAndConfirm(wrapper)
			await flushPromises()
			expect(find(wrapper, "error").text()).toBe(DECISION_LOST)
			expect(find(wrapper, "status").text()).toBe("Running")
			await vi.advanceTimersByTimeAsync(TALON_CARDS_FAST_MS)
			await flushPromises()
			expect(find(wrapper, "status").text()).toBe("Executed")
			expect(find(wrapper, "error").exists()).toBe(false)
		}
	)

	it("a decision CoPilot made but whose run didn't succeed says so, as text", async () => {
		const wrapper = await mounted(talonAction())
		approve.mockResolvedValueOnce(
			response(
				talonAction({
					state: "failed",
					talon_status: "failed",
					can_decide: false,
					decision: "approve",
					approver_username: "alice",
					execution_result: {
						success: false,
						message: "not run: the assignee has no access",
						status_code: null
					},
					state_reason: "not run: the assignee has no access",
					outcome_reported: true
				}),
				false,
				"The action did not succeed"
			)
		)
		await approveAndConfirm(wrapper)
		await flushPromises()
		expect(find(wrapper, "note").text()).toBe("The action did not succeed")
		expect(find(wrapper, "result").text()).toBe("Result: not run: the assignee has no access")
		expect(find(wrapper, "state-reason").exists()).toBe(false)
		expect(find(wrapper, "decision").text()).toMatch(/^Approved by alice/)
		expect(find(wrapper, "reported").text()).toBe("Reported to Talon.")
	})

	it("a 404 after a good read hides the old record and its buttons", async () => {
		vi.useFakeTimers()
		const wrapper = await mounted(talonAction())
		expect(find(wrapper, "approve").exists()).toBe(true)
		// The row moved; reading it again, the user may no longer see it.
		list.mockResolvedValue(listOf([talonAction({ can_decide: false })]))
		get.mockRejectedValueOnce(axiosError(404, { success: false, message: "Action not found" }))
		await vi.advanceTimersByTimeAsync(TALON_CARDS_FAST_MS)
		await flushPromises()
		expect(find(wrapper, "load-error").text()).toBe("Action not found")
		for (const id of ["approve", "deny", "withdraw", "customer", "alert-link"]) {
			expect(find(wrapper, id).exists(), id).toBe(false)
		}
		expect(knownAction(APPROVAL_ID)?.gone).toBe(true)
	})

	it("the expiry counts down from CoPilot's seconds left; unknown when unreadable", async () => {
		vi.useFakeTimers()
		const wrapper = await mounted(talonAction({ expires_in_seconds: 125, expires_at: "1999-01-01T00:00:00" }))
		expect(find(wrapper, "expiry").text()).toBe("Expires in 2m 5s")
		await vi.advanceTimersByTimeAsync(5_000)
		expect(find(wrapper, "expiry").text()).toBe("Expires in 2m 0s")
		await vi.advanceTimersByTimeAsync(121_000)
		expect(find(wrapper, "expiry").text()).toBe("Expired")
		wrapper.unmount()

		resetTalonActions()
		const unknown = await mounted(talonAction({ expires_in_seconds: undefined, expires_at: "not a time" }))
		expect(find(unknown, "expiry").text()).toBe("Expiry unknown")
	})
})

/** 40 lines: markup, Markdown, a link, a URL, a tab, and trailing spaces on six of them. */
const HOSTILE_COMMAND = [
	"<script>alert(1)</script>",
	"Get-Process | Select-Object -First 50 **bold**   ",
	"# [x](https://evil.invalid/y) and https://evil.invalid/a?b=1  ",
	"\tWrite-Output 'tabbed'",
	'<img src=x onerror="alert(1)"> <a href="https://evil.invalid">click</a>',
	...Array.from({ length: 35 }, (_, i) => `Get-Service -Name svc${i + 1}${i % 10 === 0 ? " " : ""}`)
].join("\n")

describe("talon approval card: endpoint collections and commands", () => {
	beforeEach(() => {
		resetTalonActions()
		for (const fn of [get, list, approve, deny, withdraw]) fn.mockReset()
		list.mockResolvedValue(listOf([]))
	})

	it("a command with markup, Markdown, links, 40 lines and trailing spaces renders as literal text, whole", async () => {
		expect(HOSTILE_COMMAND.split("\n")).toHaveLength(40)
		const wrapper = await mounted(commandAction(HOSTILE_COMMAND))
		expect(find(wrapper, "title").text()).toBe("Run a command on the endpoint")

		const pre = find(wrapper, "command-text")
		expect(pre.element.tagName).toBe("PRE")
		// Every character, every line, in order: the box's text is the command.
		expect(pre.element.textContent).toBe(HOSTILE_COMMAND)
		expect(pre.element.innerHTML).toContain("&lt;script&gt;alert(1)&lt;/script&gt;")
		for (const tag of ["script", "img", "a", "strong", "em", "code", "p", "ul", "li"]) {
			expect(pre.find(tag).exists(), tag).toBe(false)
		}
		expect(pre.find("[href]").exists()).toBe(false)
		expect(pre.find("[src]").exists()).toBe(false)
		expect(pre.find('[data-testid="talon-untrusted-link"]').exists()).toBe(false)
		// Text nodes and the whitespace markers only.
		expect(pre.findAll("*").every(el => el.element.tagName === "SPAN")).toBe(true)
		// Wrapped, never scrolled sideways; the box scrolls up and down only, and says so.
		// Our rows are the only wrap: the browser never wraps a row again (at a space, say).
		expect(pre.classes()).toContain("whitespace-pre")
		expect(find(wrapper, "command-text-box").classes()).toContain("overflow-auto")
		expect(find(wrapper, "command-text-scroll-cue").text()).toBe("40 lines, scroll to see all")
		// One numbered line per command line, the number drawn by CSS, not text.
		const lines = pre.findAll('[data-testid="talon-command-line"]')
		expect(lines.map(line => line.attributes("data-line"))).toEqual(
			Array.from({ length: 40 }, (_, i) => String(i + 1))
		)
		expect(lines[0].get('[data-testid="talon-command-row"]').attributes("data-gutter")).toBe("1")

		const trailing = pre.findAll('[data-testid="talon-command-trailing"]')
		expect(trailing.map(el => el.element.textContent)).toEqual(["   ", "  ", " ", " ", " ", " "])
		const tabs = pre.findAll('[data-testid="talon-command-tab"]')
		expect(tabs.map(el => el.element.textContent)).toEqual(["\t"])

		expect(find(wrapper, "command-counts").text()).toBe(
			`40 lines, ${HOSTILE_COMMAND.length.toLocaleString("en-US")} characters`
		)
		expect(find(wrapper, "whitespace").text()).toBe(
			"Whitespace: 1 tab, marked →; 6 lines end in whitespace, highlighted."
		)
		// The argument list doesn't repeat it inline.
		expect(find(wrapper, "arg-command").text()).toBe("shown below")
		expect(find(wrapper, "shell").text()).toBe("PowerShell")
		expect(find(wrapper, "shell-artifact").text()).toBe("Windows.System.PowerShell")
		expect(find(wrapper, "hostname").text()).toBe("WIN-DC01")
		expect(find(wrapper, "agent").text()).toBe("· agent 001")
		expect(find(wrapper, "client").text()).toBe("· C.1234567890abcdef")
		expect(find(wrapper, "os").text()).toBe("· windows")
		expect(find(wrapper, "hidden-chars").exists()).toBe(false)
	})

	it("a command's invisible and control characters are escaped, with the warning", async () => {
		const wrapper = await mounted(commandAction(`Get-Process\r\nGet-${RLO}Service`))
		const pre = find(wrapper, "command-text")
		expect(pre.element.textContent).toBe("Get-Process⟨U+000D⟩\nGet-⟨U+202E⟩Service")
		expect(pre.element.textContent).not.toMatch(/[\r\u202E]/)
		expect(find(wrapper, "hidden-chars").text()).toBe(HIDDEN_CHARS_WARNING)
	})

	it("a collection shows its artifact and its parameters as a table of literal text", async () => {
		const wrapper = await mounted(
			collectAction({
				args: {
					hostname: "WIN-DC01",
					velociraptor_id: "C.1234567890abcdef",
					artifact_name: "Windows.System.Pslist",
					parameters: {
						env: [
							{ key: "ProcessRegex", value: "<b>x</b> **y** [z](https://evil.invalid)" },
							{ key: "CalculateHashes", value: "N" }
						]
					}
				}
			})
		)
		expect(find(wrapper, "title").text()).toBe("Collect a Velociraptor artifact")
		expect(find(wrapper, "artifact").text()).toBe("Windows.System.Pslist")
		expect(find(wrapper, "hostname").text()).toBe("WIN-DC01")
		const table = find(wrapper, "parameters")
		expect(table.element.tagName).toBe("TABLE")
		expect(table.findAll("th").map(th => th.text())).toEqual(["Parameter", "Value"])
		const rows = table.findAll('[data-testid="talon-approval-parameter"]')
		expect(rows.map(row => row.get('[data-testid="talon-approval-parameter-key"]').text())).toEqual([
			"ProcessRegex",
			"CalculateHashes"
		])
		const values = rows.map(row => row.get('[data-testid="talon-approval-parameter-value"]'))
		expect(values.map(value => value.text())).toEqual(["<b>x</b> **y** [z](https://evil.invalid)", "N"])
		for (const tag of ["b", "strong", "a"]) expect(table.find(tag).exists(), tag).toBe(false)
		const valueText = values[0].get('[data-testid="talon-approval-parameter-text"]')
		expect(valueText.attributes("dir")).toBe("ltr")
		expect(valueText.element.textContent).toBe("<b>x</b> **y** [z](https://evil.invalid)")
		expect(find(wrapper, "arg-parameters").text()).toBe("shown below")
		expect(find(wrapper, "command").exists()).toBe(false)
	})

	it("a collection with no parameters says so; parameters in another shape are shown raw, with a note", async () => {
		const none = await mounted(
			collectAction({
				args: { hostname: "WIN-DC01", artifact_name: "Windows.System.Pslist", parameters: { env: [] } }
			})
		)
		expect(find(none, "parameters-none").text()).toBe("None: the artifact runs with its own defaults.")
		expect(find(none, "parameters").exists()).toBe(false)
		none.unmount()

		resetTalonActions()
		const odd = await mounted(
			collectAction({
				args: {
					hostname: "WIN-DC01",
					artifact_name: "Windows.System.Pslist",
					parameters: { ProcessRegex: "x" }
				}
			})
		)
		expect(find(odd, "parameters").exists()).toBe(false)
		expect(find(odd, "parameters-raw-note").exists()).toBe(true)
		expect(find(odd, "parameters-raw").text()).toBe('{\n  "ProcessRegex": "x"\n}')
	})

	it("a command's risk labels, its free-form shape and the endpoint-output banners render", async () => {
		const wrapper = await mounted(
			commandAction("Invoke-WebRequest https://x.invalid/a -OutFile C:\\t\\a\nRemove-Item C:\\t\\a", {
				provenance: {
					untrusted_seen: true,
					injection_detected: false,
					web_used: false,
					endpoint_output_used: true,
					copied_from_output: true,
					risk_labels: ["network_fetch", "delete_or_kill", "persistence", "made_up"],
					shape: "free-form"
				}
			})
		)
		const risks = wrapper.findAll('[data-testid="talon-approval-risk"]')
		expect(risks.map(r => r.text())).toEqual(["Network fetch", "Deletes or kills", "Persistence", "made_up"])
		expect(risks.map(r => r.attributes("data-risk"))).toEqual([
			"network_fetch",
			"delete_or_kill",
			"persistence",
			"made_up"
		])
		expect(find(wrapper, "risks-none").exists()).toBe(false)
		expect(find(wrapper, "risks-note").text()).toBe(RISK_LABELS_NOTE)

		expect(find(wrapper, "shape").text()).toBe("free-form")
		expect(find(wrapper, "shape").attributes("data-shape")).toBe("free-form")
		expect(find(wrapper, "shape-note").classes()).toContain("text-warning")
		expect(find(wrapper, "shape-note").text()).toContain("Free-form")

		const banners = wrapper.findAll('[data-testid="talon-approval-provenance"]')
		expect(banners.map(b => b.attributes("data-flag"))).toEqual([
			"untrusted_seen",
			"copied_from_output",
			"endpoint_output_used"
		])
		expect(banners.map(b => b.text())).toEqual([
			PROVENANCE_UNTRUSTED,
			PROVENANCE_COPIED,
			PROVENANCE_ENDPOINT_OUTPUT
		])
	})

	it("a read-only command with no labels says so; a missing shape is never read-only", async () => {
		const plain = await mounted(commandAction("Get-Process | Select-Object -First 50"))
		expect(find(plain, "shape").text()).toBe("read-only")
		expect(find(plain, "shape-note").classes()).not.toContain("text-warning")
		expect(find(plain, "risks-none").text()).toBe("none matched")
		expect(plain.findAll('[data-testid="talon-approval-risk"]')).toHaveLength(0)
		expect(plain.findAll('[data-testid="talon-approval-provenance"]')).toHaveLength(0)
		expect(find(plain, "whitespace").exists()).toBe(false)
		plain.unmount()

		resetTalonActions()
		const unlabelled = await mounted(
			commandAction("Get-Process", { provenance: { risk_labels: "network_fetch", shape: "READ-ONLY" } })
		)
		expect(find(unlabelled, "shape").text()).toBe("shape not labelled")
		expect(find(unlabelled, "shape").attributes("data-shape")).toBe("unknown")
		expect(find(unlabelled, "shape-note").classes()).toContain("text-warning")
		// Risk labels that aren't a list are "not labelled", never "none matched".
		expect(find(unlabelled, "risks-unlabelled").text()).toBe("not labelled")
		expect(find(unlabelled, "risks-none").exists()).toBe(false)
		unlabelled.unmount()

		resetTalonActions()
		const missing = await mounted(commandAction("Get-Process", { provenance: { shape: "read-only" } }))
		expect(find(missing, "risks-unlabelled").text()).toBe("not labelled")
	})

	it("a collection carries the provenance banners too", async () => {
		const wrapper = await mounted(
			collectAction({
				provenance: { untrusted_seen: true, endpoint_output_used: true, injection_detected: true }
			})
		)
		expect(
			wrapper.findAll('[data-testid="talon-approval-provenance"]').map(b => b.attributes("data-flag"))
		).toEqual(["injection_detected", "untrusted_seen", "endpoint_output_used"])
		expect(find(wrapper, "provenance").text()).toBe(PROVENANCE_INJECTION)
	})

	it("approving a command confirms first, naming the host, the customer and the command's first line", async () => {
		const wrapper = await mounted(commandAction(HOSTILE_COMMAND))
		const summary = "Approve: run a PowerShell command on WIN-DC01 (agent 001) for customer ACME"
		expect(find(wrapper, "summary").text()).toBe(summary)
		expect(find(wrapper, "approve").attributes("aria-label")).toBe(summary)

		await find(wrapper, "approve").trigger("click")
		expect(approve).not.toHaveBeenCalled()
		const text = find(wrapper, "confirm-text")
		expect(text.text()).toContain("Run a command on the endpoint")
		expect(text.text()).toContain(summary)
		expect(find(wrapper, "confirm-first-line-label").text()).toBe(
			`Its first non-blank line, line 1 (40 lines, ${HOSTILE_COMMAND.length.toLocaleString("en-US")} characters in all):`
		)
		expect(find(wrapper, "confirm-blank-lines").exists()).toBe(false)
		const first = find(wrapper, "confirm-first-line")
		expect(first.element.tagName).toBe("PRE")
		expect(first.element.textContent).toBe("<script>alert(1)</script>")
		expect(first.find("script").exists()).toBe(false)
		expect(find(wrapper, "confirm-more").text()).toBe(
			"and 39 more lines: read the whole command on the card before running it."
		)
		expect(text.text()).toContain("SYSTEM on Windows")
		expect(find(wrapper, "confirm-run").text()).toBe("Run the command")

		approve.mockResolvedValueOnce(
			response(
				commandAction(HOSTILE_COMMAND, {
					state: "executed",
					talon_status: "executed",
					can_decide: false,
					execution_result: { success: true, message: "Command started", flow_id: "F.ABC123" }
				})
			)
		)
		await find(wrapper, "confirm-run").trigger("click")
		await flushPromises()
		expect(approve).toHaveBeenCalledTimes(1)
		expect(approve).toHaveBeenCalledWith(APPROVAL_ID)
		expect(find(wrapper, "status").text()).toBe("Executed")
		expect(find(wrapper, "flow").text()).toBe("Velociraptor flow F.ABC123")
	})

	it("the confirm's first line keeps its trailing spaces visible; a one-line command has no more lines", async () => {
		const two = await mounted(commandAction("Get-Process   \nGet-Service"))
		await find(two, "approve").trigger("click")
		const first = find(two, "confirm-first-line")
		expect(first.element.textContent).toBe("Get-Process   ")
		expect(first.findAll('[data-testid="talon-command-trailing"]').map(el => el.element.textContent)).toEqual([
			"   "
		])
		expect(find(two, "confirm-more").text()).toBe(
			"and 1 more line: read the whole command on the card before running it."
		)
		two.unmount()

		resetTalonActions()
		const one = await mounted(commandAction("Get-Process"))
		await find(one, "approve").trigger("click")
		expect(find(one, "confirm-first-line").element.textContent).toBe("Get-Process")
		expect(find(one, "confirm-first-line-label").text()).toBe(
			"Its first non-blank line, line 1 (1 line, 11 characters in all):"
		)
		expect(find(one, "confirm-more").exists()).toBe(false)
	})

	it("approving a collection confirms first, naming the artifact, the host and the customer", async () => {
		const wrapper = await mounted(collectAction())
		const summary = "Approve: collect Windows.System.Pslist on WIN-DC01 (agent 001) for customer ACME"
		expect(find(wrapper, "summary").text()).toBe(summary)
		await find(wrapper, "approve").trigger("click")
		expect(find(wrapper, "confirm-text").text()).toContain("Collect a Velociraptor artifact")
		expect(find(wrapper, "confirm-text").text()).toContain(summary)
		expect(find(wrapper, "confirm-command").exists()).toBe(false)
		expect(find(wrapper, "confirm-run").text()).toBe("Collect")
		expect(approve).not.toHaveBeenCalled()
	})

	it("a command of a shell CoPilot doesn't name is shown by its artifact", async () => {
		const wrapper = await mounted(
			commandAction("dir", {
				args: {
					hostname: "WIN-DC01",
					velociraptor_id: "C.1234567890abcdef",
					artifact_name: "Odd.Artifact",
					command: "dir"
				}
			})
		)
		expect(find(wrapper, "shell").text()).toBe("not a known shell")
		expect(find(wrapper, "summary").text()).toBe(
			"Approve: run a command (Odd.Artifact) on WIN-DC01 (agent 001) for customer ACME"
		)
	})

	// ── review of #1285 ──

	it("a long line wraps into numbered rows, each continuation marked, nothing beyond the right edge", async () => {
		const long = `Get-ChildItem -Path C:\\Users -Recurse | Where-Object { $_.Name -like '${"x".repeat(200)}' }`
		const wrapper = await mounted(commandAction(`${long}\nGet-Process`))
		const pre = find(wrapper, "command-text")
		expect(pre.element.textContent).toBe(`${long}\nGet-Process`)
		const [first, second] = pre.findAll('[data-testid="talon-command-line"]')
		const rows = first.findAll('[data-testid="talon-command-row"]')
		expect(rows.length).toBe(Math.ceil(long.length / 72))
		expect(rows.map(row => row.attributes("data-gutter"))).toEqual(["1", ...rows.slice(1).map(() => "↪")])
		expect(rows.slice(1).every(row => row.attributes("data-continued") === "true")).toBe(true)
		for (const row of rows)
			expect([...(row.element.textContent ?? "").replace("\n", "")].length).toBeLessThanOrEqual(72)
		expect(second.findAll('[data-testid="talon-command-row"]').map(row => row.attributes("data-gutter"))).toEqual([
			"2"
		])
		// The confirm's first line wraps the same way.
		await find(wrapper, "approve").trigger("click")
		// The dialog is narrower: its rows are cut at 56 columns, the same way.
		const confirm = find(wrapper, "confirm-first-line")
		expect(confirm.attributes("data-columns")).toBe("56")
		const confirmRows = confirm.findAll('[data-testid="talon-command-row"]')
		expect(confirmRows.length).toBe(Math.ceil(long.length / 56))
		expect(confirmRows[1].attributes("data-gutter")).toBe("↪")
		for (const row of confirmRows) expect([...(row.element.textContent ?? "")].length).toBeLessThanOrEqual(56)
		expect(confirm.classes()).toContain("whitespace-pre")
	})

	it("a short command has no scroll cue; four or more spaces in a row show as ␠×N", async () => {
		const wrapper = await mounted(commandAction("Get-Process      -Name x"))
		expect(find(wrapper, "command-text-scroll-cue").exists()).toBe(false)
		const spaces = find(wrapper, "command-text").get('[data-testid="talon-command-spaces"]')
		expect(spaces.text()).toBe("⟨␠×6⟩")
		expect(spaces.attributes("data-count")).toBe("6")
		expect(find(wrapper, "whitespace").text()).toBe("Whitespace: 1 run of 4 or more spaces, shown as ␠×N.")
	})

	it("invisible and space-like characters are escaped, trailing ones marked, with the warning", async () => {
		const command = "Get-Process\u00A0-Name\u3164x\u2800\uFE0F\u2003\nGet-Service\u00A0"
		const wrapper = await mounted(commandAction(command))
		const pre = find(wrapper, "command-text")
		expect(pre.element.textContent).toBe(
			"Get-Process⟨U+00A0⟩-Name⟨U+3164⟩x⟨U+2800⟩⟨U+FE0F⟩⟨U+2003⟩\nGet-Service⟨U+00A0⟩"
		)
		const escapes = pre.findAll('[data-testid="talon-untrusted-escape"]')
		expect(escapes).toHaveLength(6)
		// A space separator that ends a line (U+2003, U+00A0) is marked as trailing whitespace too;
		// U+FE0F before it isn't a space, so it isn't.
		expect(escapes[4].classes()).toContain("outline-dashed")
		expect(escapes[5].classes()).toContain("outline-dashed")
		expect(escapes[3].classes()).not.toContain("outline-dashed")
		expect(escapes[0].classes()).not.toContain("outline-dashed")
		expect(find(wrapper, "hidden-chars").text()).toBe(HIDDEN_CHARS_WARNING)
		expect(find(wrapper, "whitespace").text()).toBe("Whitespace: 2 lines end in whitespace, highlighted.")
		await find(wrapper, "approve").trigger("click")
		expect(
			wrapper.findAll('[data-testid="talon-approval-confirm-warning"]').map(w => w.attributes("data-flag"))
		).toContain("hidden")
	})

	it("non-ASCII characters are counted and highlighted; mixed scripts and right-to-left text are flagged", async () => {
		// "Get-Procеss" with a Cyrillic е, and a Hebrew word.
		const wrapper = await mounted(commandAction("Get-Proc\u0435ss\nWrite-Output \u05E9\u05DC\u05D5\u05DD"))
		const banners = wrapper.findAll('[data-testid="talon-approval-command-lookalike"]')
		expect(banners.map(b => b.attributes("data-flag"))).toEqual(["non_ascii", "mixed_scripts", "rtl"])
		expect(banners[0].text()).toContain("This command holds 5 non-ASCII characters")
		expect(banners[1].text()).toContain("mixes scripts (Latin, Cyrillic, Hebrew)")
		expect(banners[2].text()).toContain("right-to-left")
		const marked = find(wrapper, "command-text").findAll('[data-testid="talon-command-nonascii"]')
		expect(marked.map(m => m.text())).toEqual(["\u0435", "\u05E9\u05DC\u05D5\u05DD"])
		await find(wrapper, "approve").trigger("click")
		expect(
			wrapper.findAll('[data-testid="talon-approval-confirm-warning"]').map(w => w.attributes("data-flag"))
		).toEqual(["non_ascii", "mixed_scripts", "rtl"])
		wrapper.unmount()

		resetTalonActions()
		const plain = await mounted(commandAction("Get-Process"))
		expect(plain.findAll('[data-testid="talon-approval-command-lookalike"]')).toHaveLength(0)
	})

	it("a command that starts with blank lines: the confirm shows the first non-blank line by its number", async () => {
		const wrapper = await mounted(commandAction("\n  \t\nRemove-Item C:\\x\nGet-Process"))
		await find(wrapper, "approve").trigger("click")
		expect(find(wrapper, "confirm-first-line-label").text()).toBe(
			"Its first non-blank line, line 3 (4 lines, 33 characters in all):"
		)
		expect(find(wrapper, "confirm-blank-lines").text()).toBe("The command starts with 2 blank lines.")
		const first = find(wrapper, "confirm-first-line")
		expect(first.element.textContent).toBe("Remove-Item C:\\x")
		expect(first.get('[data-testid="talon-command-line"]').attributes("data-line")).toBe("3")
		expect(first.get('[data-testid="talon-command-row"]').attributes("data-gutter")).toBe("3")
		expect(find(wrapper, "confirm-more").text()).toBe(
			"and 1 more line: read the whole command on the card before running it."
		)
	})

	it("parameter values get the command's treatment: escapes, whitespace marks, the banners", async () => {
		const wrapper = await mounted(
			collectAction({
				args: {
					hostname: "WIN-DC01",
					artifact_name: "Windows.EventLogs.EvtxHunter",
					parameters: {
						env: [
							{ key: "IdRegex", value: "4624\u00A0|4625     x\t" },
							{ key: "PathRegex", value: "C:\\Wind\u043Ews" }
						]
					}
				}
			})
		)
		const [first, second] = wrapper.findAll('[data-testid="talon-approval-parameter-text"]')
		expect(first.element.textContent).toBe("4624⟨U+00A0⟩|4625⟨␠×5⟩x\t")
		expect(first.find('[data-testid="talon-untrusted-escape"]').exists()).toBe(true)
		expect(first.get('[data-testid="talon-command-spaces"]').attributes("data-count")).toBe("5")
		expect(first.get('[data-testid="talon-command-tab"]').classes()).toContain("outline-dashed")
		expect(second.get('[data-testid="talon-command-nonascii"]').text()).toBe("\u043E")
		expect(find(wrapper, "hidden-chars").text()).toBe(HIDDEN_CHARS_WARNING)
		const lookalike = wrapper.findAll('[data-testid="talon-approval-parameters-lookalike"]')
		expect(lookalike.map(w => w.attributes("data-flag"))).toEqual(["non_ascii", "mixed_scripts"])
		expect(lookalike[0].text()).toContain("A parameter value holds 2 non-ASCII characters")
	})

	it("the catalogue's note shows under the artifact as plain text, and only when there is one", async () => {
		const note = "Running processes. <b>x</b> **y**"
		const wrapper = await mounted(collectAction({ provenance: { untrusted_seen: false, catalogue_note: note } }))
		const shown = find(wrapper, "catalogue-note")
		expect(shown.text()).toBe(note)
		expect(shown.find("b").exists()).toBe(false)
		expect(shown.find("bdi").exists()).toBe(true)
		wrapper.unmount()

		for (const empty of ["", "   ", 3, null, undefined, ["x"]]) {
			resetTalonActions()
			const none = await mounted(collectAction({ provenance: { catalogue_note: empty } }))
			expect(find(none, "catalogue-note").exists(), JSON.stringify(empty)).toBe(false)
			none.unmount()
		}
	})

	it("read-only takes the caution style when the command carries risk labels or copied output", async () => {
		const plain = await mounted(commandAction("Get-Process"))
		expect(find(plain, "shape").attributes("data-caution")).toBe("false")
		plain.unmount()

		resetTalonActions()
		const risky = await mounted(
			commandAction("crontab -l", { provenance: { shape: "read-only", risk_labels: ["persistence"] } })
		)
		expect(find(risky, "shape").text()).toBe("read-only")
		expect(find(risky, "shape").attributes("data-caution")).toBe("true")
		expect(find(risky, "shape-note").classes()).toContain("text-warning")
		expect(find(risky, "shape-note").text()).toBe(
			"Labelled read-only, but it carries risk labels: read every line before approving."
		)
		risky.unmount()

		resetTalonActions()
		const copied = await mounted(
			commandAction("Get-Process", {
				provenance: { shape: "read-only", risk_labels: [], copied_from_output: true }
			})
		)
		expect(find(copied, "shape").attributes("data-caution")).toBe("true")
		expect(find(copied, "shape-note").text()).toContain("parts copied from endpoint output")
	})

	it("a shell that doesn't match the host's OS is a warning", async () => {
		const bash = (os: unknown) =>
			commandAction("ps aux", {
				target: { customer_code: "ACME", agent_id: "001", velociraptor_id: "C.1", hostname: "WIN-DC01", os },
				args: {
					hostname: "WIN-DC01",
					velociraptor_id: "C.1",
					artifact_name: "Linux.Sys.BashShell",
					command: "ps aux"
				}
			})
		const mismatch = await mounted(bash("windows"))
		expect(find(mismatch, "shell").text()).toBe("bash")
		expect(find(mismatch, "shell-mismatch").text()).toBe(
			"The shell (bash) is for Linux hosts, but this host's OS is recorded as windows. CoPilot should refuse it: don't approve it."
		)
		mismatch.unmount()

		for (const os of ["linux", undefined]) {
			resetTalonActions()
			const fine = await mounted(bash(os))
			expect(find(fine, "shell-mismatch").exists(), String(os)).toBe(false)
			fine.unmount()
		}
		resetTalonActions()
		const powershell = await mounted(commandAction("Get-Process"))
		expect(find(powershell, "shell-mismatch").exists()).toBe(false)
	})

	// ── re-review of #1285 ──

	/** Each row's text, without the line's hidden newline. */
	function rowTexts(wrapper: Wrapper, id = "command-text") {
		return find(wrapper, id)
			.findAll('[data-testid="talon-command-row"]')
			.map(row => (row.element.textContent ?? "").replace(/\n$/, ""))
	}

	it("a space exactly at column 72 ends its row as a visible ␠", async () => {
		const line = `${"x".repeat(71)} ${"y".repeat(10)}`
		const wrapper = await mounted(commandAction(line))
		expect(rowTexts(wrapper)).toEqual([`${"x".repeat(71)}␠`, "y".repeat(10)])
		const edges = find(wrapper, "command-text").findAll('[data-testid="talon-command-edge"]')
		expect(edges.map(edge => edge.text())).toEqual(["␠"])
	})

	it("a space at column 73 starts the next row as a visible ␠", async () => {
		const line = `${"x".repeat(72)} y`
		const wrapper = await mounted(commandAction(line))
		expect(rowTexts(wrapper)).toEqual(["x".repeat(72), "␠y"])
	})

	it("a 2,000-character line shows every space: none at a row's edge, each one counted", async () => {
		const words: string[] = []
		for (let i = 0; words.join(" ").length < 2000; i++) words.push(`w${i % 7 === 0 ? "" : "o".repeat(i % 5)}`)
		const line = words.join(" ").slice(0, 2000)
		expect(line).toHaveLength(2000)
		const wrapper = await mounted(commandAction(line))
		const rows = rowTexts(wrapper)
		for (const row of rows) {
			expect(row.startsWith(" "), row).toBe(false)
			expect(row.endsWith(" "), row).toBe(false)
			expect([...row].length).toBeLessThanOrEqual(72)
		}
		const shown = rows.join("")
		const spaces = (text: string) => (text.match(/ /g) ?? []).length
		expect(spaces(shown) + (shown.match(/␠/g) ?? []).length).toBe(spaces(line))
		// Put back, the rows are the line.
		expect(shown.replaceAll("␠", " ")).toBe(line)
	})

	it("a 30-line command shows all 30 lines, and says the box scrolls", async () => {
		const command = Array.from({ length: 30 }, (_, i) => `Get-Service -Name svc${i + 1}`).join("\n")
		const wrapper = await mounted(commandAction(command))
		const lines = find(wrapper, "command-text").findAll('[data-testid="talon-command-line"]')
		expect(lines.map(line => line.attributes("data-line"))).toEqual(
			Array.from({ length: 30 }, (_, i) => String(i + 1))
		)
		expect(lines.map(line => line.text())).toEqual(command.split("\n"))
		expect(find(wrapper, "command-text-scroll-cue").text()).toBe("30 lines, scroll to see all")
	})

	it("⟨␠×N⟩ is delimited, so the digits after it can't run into its count", async () => {
		const wrapper = await mounted(commandAction("Get-WinEvent -Id    4624"))
		expect(find(wrapper, "command-text").element.textContent).toBe("Get-WinEvent -Id⟨␠×4⟩4624")
		expect(find(wrapper, "command-text").get('[data-testid="talon-command-spaces"]').text()).toBe("⟨␠×4⟩")
	})

	/**
	 * Layout widths for the command box and its font probe (jsdom lays nothing out). The probe's
	 * `getBoundingClientRect` answers a box scaled to 0.9, as during NModal's entry animation, to show
	 * it isn't what's measured.
	 */
	function layout(sizes: { box: number; scroll: number; char: number }) {
		const isBox = (el: Element) => (el as HTMLElement).dataset?.testid?.endsWith("-box") ?? false
		const isProbe = (el: Element) => !!(el as HTMLElement).dataset?.probe
		const spies = [
			vi.spyOn(Element.prototype, "clientWidth", "get").mockImplementation(function (this: Element) {
				return isBox(this) ? sizes.box : 0
			}),
			vi.spyOn(Element.prototype, "scrollWidth", "get").mockImplementation(function (this: Element) {
				return isBox(this) ? sizes.scroll : 0
			}),
			vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(function (this: HTMLElement) {
				return isProbe(this) ? sizes.char * 10 : 0
			}),
			vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
				const width = isProbe(this) ? sizes.char * 10 * 0.9 : 0
				return { width, height: 0, top: 0, left: 0, right: width, bottom: 0, x: 0, y: 0, toJSON: () => ({}) }
			})
		]
		return () => spies.forEach(spy => spy.mockRestore())
	}

	it("in a box narrower than 72 columns the rows are cut to fit it; a row still too wide is cued", async () => {
		const sizes = { box: 300, scroll: 300, char: 7 }
		const restore = layout(sizes)
		try {
			const line = `${"a ".repeat(60)}end`
			const wrapper = await mounted(commandAction(line))
			await flushPromises()
			// 300 px less a gutter of 2.5ch (17.5 px), at 7 px a column: 40 columns (not the 44 a
			// scaled-down probe would give).
			expect(find(wrapper, "command-text").attributes("data-columns")).toBe("40")
			const rows = rowTexts(wrapper)
			expect(rows.length).toBe(Math.ceil(line.length / 40))
			for (const row of rows) {
				expect([...row].length).toBeLessThanOrEqual(40)
				expect(row.startsWith(" ") || row.endsWith(" ")).toBe(false)
			}
			expect(find(wrapper, "command-text-sideways-cue").exists()).toBe(false)
			wrapper.unmount()

			// A row wider than the box after all (a font with wider glyphs): the box says so.
			sizes.scroll = 420
			resetTalonActions()
			const wide = await mounted(commandAction(line))
			await flushPromises()
			expect(find(wide, "command-text-sideways-cue").text()).toBe(
				"A line is wider than the box: scroll sideways to see all of it."
			)
		} finally {
			restore()
		}
	})

	it("a resize the ResizeObserver reports re-wraps the rows to the new width", async () => {
		const callbacks: (() => void)[] = []
		vi.stubGlobal(
			"ResizeObserver",
			class {
				constructor(callback: () => void) {
					callbacks.push(callback)
				}

				observe() {}
				disconnect() {}
			}
		)
		const sizes = { box: 300, scroll: 300, char: 7 }
		const restore = layout(sizes)
		try {
			const line = "b ".repeat(50)
			const wrapper = await mounted(commandAction(line.trimEnd()))
			await flushPromises()
			expect(find(wrapper, "command-text").attributes("data-columns")).toBe("40")
			expect(callbacks.length).toBeGreaterThan(0)

			// 230 px less 17.5 px of gutter, at 7 px: 30 columns.
			sizes.box = 230
			for (const callback of callbacks) callback()
			await flushPromises()
			expect(find(wrapper, "command-text").attributes("data-columns")).toBe("30")
			const rows = rowTexts(wrapper)
			expect(rows.length).toBe(Math.ceil(line.trimEnd().length / 30))
			for (const row of rows) {
				expect([...row].length).toBeLessThanOrEqual(30)
				expect(row.startsWith(" ") || row.endsWith(" ")).toBe(false)
			}
		} finally {
			restore()
			vi.unstubAllGlobals()
		}
	})

	it("the rows are measured again once the page's fonts have loaded", async () => {
		let loaded: () => void = () => {}
		const ready = new Promise<void>(resolve => (loaded = resolve))
		const fonts = Object.getOwnPropertyDescriptor(document, "fonts")
		Object.defineProperty(document, "fonts", { configurable: true, value: { ready } })
		const sizes = { box: 300, scroll: 300, char: 7 }
		const restore = layout(sizes)
		try {
			const wrapper = await mounted(commandAction("c ".repeat(50).trimEnd()))
			await flushPromises()
			expect(find(wrapper, "command-text").attributes("data-columns")).toBe("40")
			// The web font is narrower: 300 px less 2.5ch (15 px), at 6 px: 47 columns.
			sizes.char = 6
			loaded()
			await flushPromises()
			expect(find(wrapper, "command-text").attributes("data-columns")).toBe("47")
		} finally {
			restore()
			if (fonts) Object.defineProperty(document, "fonts", fonts)
			else delete (document as { fonts?: unknown }).fonts
		}
	})

	it("in the confirm, a space or a tab at a row's edge is visible", async () => {
		const space = await mounted(commandAction(`${"x".repeat(55)} y`))
		await find(space, "approve").trigger("click")
		expect(rowTexts(space, "confirm-first-line")).toEqual([`${"x".repeat(55)}␠`, "y"])
		space.unmount()

		resetTalonActions()
		const tabs = await mounted(commandAction(`${"x".repeat(54)}\t${"z".repeat(56)}\ty`))
		await find(tabs, "approve").trigger("click")
		const rows = find(tabs, "confirm-first-line").findAll('[data-testid="talon-command-row"]')
		expect(rows).toHaveLength(3)
		// A tab that ends a row and one that starts the next: each drawn with its marker.
		expect(rows[0].findAll("span").at(-1)?.attributes("data-testid")).toBe("talon-command-tab")
		expect(rows[2].findAll("span")[0]?.attributes("data-testid")).toBe("talon-command-tab")
	})

	it("in a parameter value, a space or a tab at a row's edge is visible", async () => {
		const wrapper = await mounted(
			collectAction({
				args: {
					hostname: "WIN-DC01",
					artifact_name: "Windows.System.Pslist",
					parameters: {
						env: [
							{ key: "ProcessRegex", value: `${"a".repeat(39)} b` },
							{ key: "PathRegex", value: `${"a".repeat(40)}\tb` }
						]
					}
				}
			})
		)
		const [spaced, tabbed] = wrapper.findAll('[data-testid="talon-approval-parameter-text"]')
		const texts = (el: typeof spaced) =>
			el.findAll('[data-testid="talon-command-row"]').map(row => row.element.textContent?.replace(/\n$/, ""))
		expect(texts(spaced)).toEqual([`${"a".repeat(39)}␠`, "b"])
		expect(spaced.classes()).toContain("whitespace-pre")
		const rows = tabbed.findAll('[data-testid="talon-command-row"]')
		expect(rows).toHaveLength(2)
		expect(rows[1].findAll("span")[0]?.attributes("data-testid")).toBe("talon-command-tab")
	})
})

/** An element's text with its runs of whitespace as one space, as a browser shows it. */
function textOf(wrapper: Wrapper, id: string) {
	return find(wrapper, id).text().replace(/\s+/g, " ").trim()
}

function denySelect(wrapper: Wrapper) {
	const select = wrapper
		.findAllComponents(NSelect)
		.find(s => s.attributes("data-testid") === "talon-approval-deny-reason-select")
	if (!select) throw new Error("no deny reason select")
	return select
}

describe("talon approval card: an investigation's card (AP-5)", () => {
	beforeEach(() => {
		resetTalonActions()
		for (const fn of [get, list, approve, deny, withdraw]) fn.mockReset()
		list.mockResolvedValue(listOf([]))
	})

	it("on its alert's page: proposed by this alert's investigation, its level, job and model, the reason", async () => {
		const wrapper = await mounted(investigationCard(), { alertPage: true })
		expect(wrapper.get('[data-testid="talon-approval-card"]').attributes("data-origin")).toBe("investigation")
		expect(find(wrapper, "title").text()).toBe("Collect a Velociraptor artifact")
		expect(textOf(wrapper, "origin")).toBe("proposed by this alert's investigation, decided in CoPilot")
		expect(find(wrapper, "card-alert-link").exists()).toBe(false)
		expect(find(wrapper, "level").text()).toBe("Level 2")
		expect(textOf(wrapper, "job")).toBe(`Investigation job ${JOB_ID}`)
		expect(textOf(wrapper, "model")).toBe("Model claude-sonnet-5-5")
		// No person asked for it: no "Requested by" line, never `talon-investigation` as a user.
		expect(find(wrapper, "requester").exists()).toBe(false)
		expect(wrapper.text()).not.toContain("talon-investigation")
		expect(find(wrapper, "reason-text").text()).toBe(
			"The alert names a lookup of a rare domain; the DNS cache shows whether the host resolved it."
		)
		expect(find(wrapper, "hostname").text()).toBe("WIN-DC01")
		expect(find(wrapper, "artifact").text()).toBe("Windows.System.DNSCache")
		expect(find(wrapper, "downgrade").exists()).toBe(false)
		expect(find(wrapper, "provenance").exists()).toBe(false)
	})

	it("elsewhere (the Approvals tab): proposed by the investigation of its alert, linked", async () => {
		const wrapper = await mounted(investigationCard())
		expect(textOf(wrapper, "origin")).toBe("proposed by the investigation of Alert #840, decided in CoPilot")
		const link = find(wrapper, "card-alert-link")
		expect(JSON.parse(link.attributes("data-to") as string)).toEqual({
			name: "IncidentManagement-Alert",
			params: { id: "840" }
		})
	})

	it("a chat proposal keeps its own words, no level and its requester", async () => {
		const wrapper = await mounted(collectAction(), { alertPage: true })
		expect(wrapper.get('[data-testid="talon-approval-card"]').attributes("data-origin")).toBe("chat")
		expect(textOf(wrapper, "origin")).toBe("proposed by Talon, decided in CoPilot")
		expect(find(wrapper, "level").exists()).toBe(false)
		expect(find(wrapper, "job").exists()).toBe(false)
		expect(find(wrapper, "requester").text()).toBe("Requested by you")
	})

	it.each<[unknown, string]>([
		["flagged", DOWNGRADE_FLAGGED],
		["policy", DOWNGRADE_POLICY]
	])("a collection proposed instead of run on Auto (%s) says which rule fired", async (rule, text) => {
		const card = investigationCard()
		const wrapper = await mounted(
			investigationCard({ provenance: { ...card.provenance, downgraded_from: "auto", downgrade: rule } })
		)
		const banner = find(wrapper, "downgrade")
		expect(banner.text()).toBe(text)
		expect(banner.attributes("data-rule")).toBe(rule)
	})

	it("a rule this page doesn't know is shown as the record's text", async () => {
		const card = investigationCard()
		const wrapper = await mounted(
			investigationCard({
				provenance: { ...card.provenance, downgraded_from: "auto", downgrade: "new\u202Erule" }
			})
		)
		const banner = find(wrapper, "downgrade")
		expect(banner.text()).toContain(DOWNGRADE_OTHER)
		expect(banner.text()).toContain("Rule: new⟨U+202E⟩rule")
		expect(find(wrapper, "hidden-chars").exists()).toBe(true)
	})

	it("the run's flags, in an investigation's words: the defender's flag says it all", async () => {
		const card = investigationCard()
		const flagged = await mounted(
			investigationCard({
				provenance: { ...card.provenance, injection_detected: true, untrusted_seen: true, unscanned_chars: 1204 }
			})
		)
		const banners = flagged.findAll('[data-testid="talon-approval-provenance"]')
		expect(banners.map(b => b.attributes("data-flag"))).toEqual(["injection_detected", "unscanned"])
		expect(banners[0].text()).toBe(CARD_PROVENANCE_INJECTION)
		expect(banners[1].text()).toBe("1,204 characters this investigation read weren't scanned for injection.")
		flagged.unmount()

		resetTalonActions()
		const untrusted = await mounted(
			investigationCard({ provenance: { ...card.provenance, untrusted_seen: true } })
		)
		const only = untrusted.findAll('[data-testid="talon-approval-provenance"]')
		expect(only.map(b => b.attributes("data-flag"))).toEqual(["untrusted_seen"])
		expect(only[0].text()).toBe(CARD_PROVENANCE_UNTRUSTED)
	})

	it("approve and a Deny that takes a reason; never Withdraw, whatever the record says", async () => {
		const wrapper = await mounted(investigationCard({ is_requester: true }))
		expect(find(wrapper, "approve").exists()).toBe(true)
		expect(find(wrapper, "deny").text()).toBe("Deny…")
		expect(find(wrapper, "withdraw").exists()).toBe(false)
		expect(find(wrapper, "evidence").text()).toBe(
			"Your decision is evidence for level 2's automation for this customer: approving agrees with Talon, and a denial disagrees unless its reason counts neither way."
		)
	})

	it("deny opens the gate's reasons; nothing is sent until one is picked; the denial shows it", async () => {
		const wrapper = await mounted(investigationCard())
		await find(wrapper, "deny").trigger("click")
		expect(deny).not.toHaveBeenCalled()
		expect(find(wrapper, "deny-form").exists()).toBe(true)
		expect(find(wrapper, "deny-confirm").attributes("disabled")).toBeDefined()
		const select = denySelect(wrapper)
		const groups = select.props("options") as { label: string; children: { value: string }[] }[]
		expect(groups.map(group => group.label)).toEqual(["Counts against Talon", "Counts neither way"])
		expect(groups.flatMap(group => group.children.map(option => option.value))).toEqual([
			"NOT_NEEDED",
			"WRONG_TARGET",
			"TOO_INTRUSIVE",
			"UNSAFE",
			"OTHER",
			"DUPLICATE",
			"HOST_UNAVAILABLE",
			"ALREADY_COLLECTED"
		])

		select.vm.$emit("update:value", "NOT_NEEDED")
		await nextTick()
		deny.mockResolvedValueOnce(
			response(
				investigationCard({
					state: "denied",
					talon_status: "denied",
					decision: "deny",
					deny_reason: "NOT_NEEDED",
					approver_username: "rita",
					decided_at: "2026-12-02T10:00:00",
					can_decide: false
				}),
				true,
				"Action denied"
			)
		)
		await find(wrapper, "deny-confirm").trigger("click")
		await flushPromises()
		expect(deny).toHaveBeenCalledTimes(1)
		expect(deny).toHaveBeenCalledWith(APPROVAL_ID, "NOT_NEEDED")
		expect(find(wrapper, "status").text()).toBe("Denied")
		expect(textOf(wrapper, "decision")).toMatch(/^Denied by rita on /)
		expect(textOf(wrapper, "deny-reason")).toBe("Reason: Not needed")
		expect(find(wrapper, "deny-form").exists()).toBe(false)
		expect(find(wrapper, "actions").exists()).toBe(false)
	})

	it("a neutral reason says it counts neither way; Cancel sends nothing", async () => {
		const neutral = await mounted(
			investigationCard({
				state: "denied",
				talon_status: "denied",
				decision: "deny",
				deny_reason: "ALREADY_COLLECTED",
				approver_username: "rita",
				can_decide: false
			})
		)
		expect(textOf(neutral, "deny-reason")).toBe("Reason: Already collected (counts neither way)")
		neutral.unmount()

		resetTalonActions()
		const wrapper = await mounted(investigationCard())
		await find(wrapper, "deny").trigger("click")
		denySelect(wrapper).vm.$emit("update:value", "DUPLICATE")
		await nextTick()
		await find(wrapper, "deny-cancel").trigger("click")
		expect(find(wrapper, "deny-form").exists()).toBe(false)
		// Opened again, it starts empty.
		await find(wrapper, "deny").trigger("click")
		expect(denySelect(wrapper).props("value")).toBeNull()
		expect(deny).not.toHaveBeenCalled()
	})

	it("coPilot's refusal of a denial is shown as its text", async () => {
		const wrapper = await mounted(investigationCard())
		await find(wrapper, "deny").trigger("click")
		denySelect(wrapper).vm.$emit("update:value", "UNSAFE")
		await nextTick()
		deny.mockRejectedValueOnce(
			axiosError(400, { detail: "Denying an investigation's proposal needs a reason from the list" })
		)
		get.mockResolvedValueOnce(response(investigationCard()))
		await find(wrapper, "deny-confirm").trigger("click")
		await flushPromises()
		expect(find(wrapper, "error").text()).toBe("Denying an investigation's proposal needs a reason from the list")
	})

	it("approving confirms first, and says the results don't go back into the finished investigation", async () => {
		const wrapper = await mounted(investigationCard({ level: 1 }), { alertPage: true })
		expect(find(wrapper, "evidence").text()).toBe(
			"Level 1 has no agreement gate: your decision is recorded and counts for nothing else."
		)
		await find(wrapper, "approve").trigger("click")
		expect(approve).not.toHaveBeenCalled()
		const text = find(wrapper, "confirm-text").text().replace(/\s+/g, " ")
		expect(text).toContain(
			"Approve: collect Windows.System.DNSCache on WIN-DC01 (agent 001) for customer ACME"
		)
		expect(text).toContain(
			"Velociraptor collects the artifact on the host. The investigation has already ended, so the results don't go into its report; Talon chat can read them on request."
		)
		expect(text).not.toContain("Talon reads the results")
		expect(find(wrapper, "confirm-evidence").text()).toBe(
			"Level 1 has no agreement gate: your decision is recorded and counts for nothing else."
		)
		approve.mockResolvedValueOnce(
			response(
				investigationCard({
					level: 1,
					state: "executed",
					talon_status: "executed",
					decision: "approve",
					approver_username: "rita",
					can_decide: false,
					execution_result: { success: true, message: "Collection started", flow_id: "F.CARD1" },
					outcome_reported: true
				})
			)
		)
		await find(wrapper, "confirm-run").trigger("click")
		await flushPromises()
		expect(approve).toHaveBeenCalledWith(APPROVAL_ID)
		expect(find(wrapper, "status").text()).toBe("Executed")
		expect(textOf(wrapper, "flow")).toBe("Velociraptor flow F.CARD1")
		expect(find(wrapper, "reported").text()).toBe("Reported to Talon.")
	})

	it("hidden characters in the job or the model are escaped, with the warning", async () => {
		const wrapper = await mounted(investigationCard({ model: "claude\u200Bsonnet" }))
		expect(find(wrapper, "hidden-chars").text()).toBe(HIDDEN_CHARS_WARNING)
		expect(textOf(wrapper, "model")).toBe("Model claude⟨U+200B⟩sonnet")
	})
})

describe("talon approval card: a single file (AP-6b)", () => {
	beforeEach(() => {
		resetTalonActions()
		for (const fn of [get, list, approve, deny, withdraw]) fn.mockReset()
		list.mockResolvedValue(listOf([]))
	})

	it("shows the path on its own, what named it, and how the file is kept", async () => {
		const wrapper = await mounted(fileCard(), { alertPage: true })
		expect(find(wrapper, "title").text()).toBe("Collect a file from the endpoint")
		expect(textOf(wrapper, "origin")).toBe("proposed by this alert's investigation, decided in CoPilot")
		expect(find(wrapper, "hostname").text()).toBe("WIN-DC01")
		expect(find(wrapper, "file-path").text()).toBe(FILE_PATH)
		expect(textOf(wrapper, "arg-file_path")).toBe("shown below")
		expect(textOf(wrapper, "file-source")).toBe(
			"CoPilot checked that the alert's event, or a level-1 collection of its investigation, named this file. An attacker may have written either. Named by data_win_eventdata_image"
		)
		expect(textOf(wrapper, "file-kept")).toBe(
			"At most 50 MB. CoPilot keeps it in the host's data store as a zip with the password “infected” and deletes it after 30 days."
		)
		expect(textOf(wrapper, "summary")).toBe("Approve: collect one file from WIN-DC01 (agent 001) for customer ACME")
		expect(find(wrapper, "evidence").text()).toContain("evidence for level 2's automation")
		for (const id of ["hidden-chars", "file-warning", "file-whitespace", "file-state", "collection", "command"]) {
			expect(find(wrapper, id).exists(), id).toBe(false)
		}
	})

	it("a path made to mislead shows what it holds, on the card and in the confirm", async () => {
		// Spaces that push .exe away, a Cyrillic letter and a no-break space: all allowed in a path.
		const path = `C:\\Users\\bob\\Downloads\\invoic\u0435\u00A0.pdf${" ".repeat(60)}.exe`
		const wrapper = await mounted(fileCard({}, path))
		const shown = "C:\\Users\\bob\\Downloads\\invoic\u0435⟨U+00A0⟩.pdf⟨␠×60⟩.exe"
		expect(find(wrapper, "file-path").text()).toBe(shown)
		expect(find(wrapper, "hidden-chars").text()).toBe(HIDDEN_CHARS_WARNING)
		expect(
			wrapper.findAll('[data-testid="talon-approval-file-warning"]').map(w => w.attributes("data-flag"))
		).toEqual(["non_ascii", "mixed_scripts"])
		expect(find(wrapper, "file-whitespace").text()).toBe("Whitespace: 1 run of 4 or more spaces, shown as ␠×N.")
		await find(wrapper, "approve").trigger("click")
		expect(find(wrapper, "confirm-file-path").text()).toBe(shown)
		expect(
			wrapper.findAll('[data-testid="talon-approval-confirm-file-warning"]').map(w => w.attributes("data-flag"))
		).toEqual(["hidden", "non_ascii", "mixed_scripts", "whitespace"])
	})

	it("markup in a path and in its source is text; a source that isn't text is left out", async () => {
		const path = "/tmp/<img src=x onerror=alert(1)>[x](https:evil.invalid).sh"
		const source = "<b>field</b>\u202E"
		const wrapper = await mounted(fileCard({ provenance: { file_source: source } }, path))
		expect(find(wrapper, "file-path").text()).toBe(path)
		expect(textOf(wrapper, "file-source")).toContain("Named by <b>field</b>⟨U+202E⟩")
		expect(find(wrapper, "hidden-chars").exists()).toBe(true)
		for (const tag of ["img", "b", "a"]) expect(find(wrapper, "file").find(tag).exists(), tag).toBe(false)

		resetTalonActions()
		const other = await mounted(fileCard({ provenance: { file_source: { x: 1 } } }))
		expect(textOf(other, "file-source")).not.toContain("Named by")
	})

	it("a Linux path says it may lead to another file, on the card and in the confirm", async () => {
		const warning = "On Linux, Velociraptor follows links, so this path may lead to another file."
		const wrapper = await mounted(fileCard({}, "/home/bob/Downloads/invoice.sh"))
		expect(find(wrapper, "file-warning").text()).toBe(warning)
		await find(wrapper, "approve").trigger("click")
		expect(find(wrapper, "confirm-file-warning").text()).toBe(warning)
	})

	it("says how the file is kept only while it can be, or is", async () => {
		const decided = { talon_status: "denied", can_decide: false } as const
		const started = (file_state: string) => startedFileCard({ start_id: 7, file_state, code: null })
		const cases: [string, TalonAction, boolean][] = [
			["denied", fileCard({ ...decided, state: "denied" }), false],
			["expired", fileCard({ ...decided, talon_status: "expired", state: "expired" }), false],
			["failed", fileCard({ ...decided, talon_status: "failed", state: "failed" }), false],
			["being collected", started("pending"), true],
			["collected", started("collected"), true],
			["not found", started("not_found"), false],
			["deleted", started("deleted"), false]
		]
		for (const [name, card, kept] of cases) {
			resetTalonActions()
			const wrapper = await mounted(card)
			expect(find(wrapper, "file-kept").exists(), name).toBe(kept)
		}
	})

	it("the longest path CoPilot takes shows whole, without scrolling", async () => {
		const path = `C:\\${"a".repeat(1021)}`
		const wrapper = await mounted(fileCard({}, path))
		await find(wrapper, "approve").trigger("click")
		for (const id of ["file-path", "confirm-file-path"]) {
			expect(find(wrapper, id).text(), id).toBe(path)
			expect(wrapper.find(`[data-testid="talon-approval-${id}-scroll-cue"]`).exists(), id).toBe(false)
		}
	})

	it("approving confirms first, then follows the file until it is collected", async () => {
		vi.useFakeTimers()
		try {
			get.mockResolvedValueOnce(response(fileCard()))
			const wrapper = render({ alertPage: true })
			await vi.advanceTimersByTimeAsync(0)
			await find(wrapper, "approve").trigger("click")
			expect(approve).not.toHaveBeenCalled()
			const text = textOf(wrapper, "confirm-text")
			expect(text).toContain("Approve: collect one file from WIN-DC01 (agent 001) for customer ACME")
			expect(find(wrapper, "confirm-file-path").text()).toBe(FILE_PATH)
			expect(text).toContain(
				"Velociraptor collects this one file from the host. CoPilot keeps it in the host's data store as a zip with the password “infected” and deletes it after 30 days. The investigation has already ended, so nothing about the file goes into its report."
			)
			expect(find(wrapper, "confirm-run").text()).toBe("Collect the file")

			approve.mockResolvedValueOnce(response(startedFileCard({ start_id: 7, file_state: "pending", code: null })))
			await find(wrapper, "confirm-run").trigger("click")
			await vi.advanceTimersByTimeAsync(0)
			expect(approve).toHaveBeenCalledWith(APPROVAL_ID)
			expect(textOf(wrapper, "flow")).toBe("Velociraptor flow F.FILE1")
			expect(textOf(wrapper, "file-state")).toBe("The file: Being collected")

			get.mockResolvedValueOnce(
				response(
					startedFileCard({
						start_id: 7,
						file_state: "collected",
						file_bytes: 2048,
						file_sha256: FILE_SHA256,
						code: null
					})
				)
			)
			await vi.advanceTimersByTimeAsync(TALON_CARDS_FAST_MS)
			const state = textOf(wrapper, "file-state")
			expect(state).toContain("The file: Collected into the host's data store")
			expect(state).toMatch(/2(?:\.0+)? ?KB/)
			expect(state).toContain(`SHA-256 ${FILE_SHA256}`)
		} finally {
			vi.useRealTimers()
		}
	})

	it("a file that wasn't collected says why", async () => {
		const wrapper = await mounted(
			startedFileCard({ start_id: 7, file_state: "mismatch", code: "FILE_PATH_MISMATCH" })
		)
		expect(textOf(wrapper, "file-state")).toBe(
			"The file: Discarded: what Velociraptor collected wasn't exactly this file (FILE_PATH_MISMATCH)"
		)
		expect(find(wrapper, "actions").exists()).toBe(false)
	})
})
