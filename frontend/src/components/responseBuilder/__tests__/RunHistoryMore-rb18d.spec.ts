/**
 * RB-18D: what a Recent runs list shows below its rows: nothing without a state (an older context); "Load older runs"
 * only while older runs exist (emits `older`, shows its loading); a first-load failure as an alert with the server's
 * text and Retry (`retry`); an older failure with its own Retry (`older`); the restart notice as a status. Every server
 * text is text.
 */
import type { RunHistoryState } from "../runHistory"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import {
	emptyHistoryState,
	HISTORY_END,
	HISTORY_LOAD_FAILED,
	HISTORY_LOAD_OLDER,
	HISTORY_NONE_YET,
	HISTORY_OLDER_FAILED_PREFIX,
	HISTORY_OLDER_NONE_ADDED,
	HISTORY_RESTARTED
} from "../runHistory"
import RunHistoryMore from "../RunHistoryMore.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean, loading: Boolean, size: String, secondary: Boolean, tertiary: Boolean },
		emits: ["click"],
		setup: (p, { slots, emit }) => () =>
			h("button", { class: "n-button-stub", disabled: p.disabled, "data-loading": p.loading ? "yes" : "no", onClick: () => emit("click") }, slots.default?.())
	})
}))

function state(over: Partial<RunHistoryState> = {}): RunHistoryState {
	return { ...emptyHistoryState(), loaded: true, ...over }
}
function render(s: RunHistoryState | undefined, count = 1) {
	return mount(RunHistoryMore, { props: { state: s, count } })
}

describe("runHistoryMore (RB-18D)", () => {
	it("renders nothing without a state", () => {
		expect(render(undefined).html()).not.toContain("history-more")
	})

	it("offers Load older runs only while older runs exist, and emits older", async () => {
		expect(render(state()).find('[data-test="history-load-older"]').exists()).toBe(false)
		const w = render(state({ hasMore: true, cursor: "c1" }))
		const btn = w.find('[data-test="history-load-older"]')
		expect(btn.text()).toContain(HISTORY_LOAD_OLDER)
		await btn.trigger("click")
		expect(w.emitted("older")).toHaveLength(1)
		const busy = render(state({ hasMore: true, cursor: "c1", loadingOlder: true }))
		expect(busy.find('[data-test="history-load-older"]').attributes("data-loading")).toBe("yes")
		// never disabled while loading: a disabled button drops the focus it holds (the store ignores a second click)
		expect(busy.find('[data-test="history-load-older"]').attributes("disabled")).toBeUndefined()
	})

	it("says a first-load failure as an alert with the server's text, and Retry emits retry", async () => {
		const w = render(state({ error: "Database <b>unavailable</b>" }), 0)
		const err = w.find('[data-test="history-error"]')
		expect(err.attributes("role")).toBe("alert")
		expect(err.text()).toContain(`${HISTORY_LOAD_FAILED}: Database <b>unavailable</b>`)
		expect(err.find("b").exists()).toBe(false)
		await w.find('[data-test="history-retry"]').trigger("click")
		expect(w.emitted("retry")).toHaveLength(1)
	})

	it("says an older failure beside its own Retry, which emits older", async () => {
		const w = render(state({ hasMore: true, cursor: "c1", olderError: "Upstream failed" }))
		const err = w.find('[data-test="history-older-error"]')
		expect(err.attributes("role")).toBe("alert")
		expect(err.text()).toContain(`${HISTORY_OLDER_FAILED_PREFIX}: Upstream failed`)
		await w.find('[data-test="history-older-retry"]').trigger("click")
		expect(w.emitted("older")).toHaveLength(1)
	})

	it("says a restart as a status", () => {
		const w = render(state({ notice: HISTORY_RESTARTED }))
		const note = w.find('[data-test="history-notice"]')
		expect(note.attributes("role")).toBe("status")
		expect(note.text()).toContain(HISTORY_RESTARTED)
	})

	it("says nothing is listed on the newest pages while older runs may exist", () => {
		const w = render(state({ hasMore: true, cursor: "c1" }), 0)
		expect(w.find('[data-test="history-none-yet"]').text()).toContain(HISTORY_NONE_YET)
		expect(render(state(), 0).find('[data-test="history-none-yet"]').exists()).toBe(false)
	})

	it("says what a Load older added, where the runs went", () => {
		const w = mount(RunHistoryMore, { props: { state: state({ olderAdded: 4, hasMore: true, cursor: "c2" }), count: 9, where: "the Recent runs menu" } })
		const line = w.find('[data-test="history-older-added"]')
		expect(line.attributes("role")).toBe("status")
		expect(line.text()).toContain("Added 4 older runs to the Recent runs menu.")
		expect(render(state({ olderAdded: 0, hasMore: true, cursor: "c2" })).find('[data-test="history-older-added"]').text()).toContain(
			HISTORY_OLDER_NONE_ADDED
		)
	})

	it("when Load older reaches the oldest run, says so and moves the focus the button held to that line", async () => {
		const w = mount(RunHistoryMore, { props: { state: state({ hasMore: true, cursor: "c1" }), count: 3 }, attachTo: document.body })
		const btn = w.find('[data-test="history-load-older"]')
		;(btn.element as HTMLButtonElement).focus()
		await btn.trigger("click")
		await w.setProps({ state: state({ hasMore: true, cursor: "c1", loadingOlder: true }) })
		await w.setProps({ state: state({ hasMore: false, cursor: null, olderAdded: 2, endReached: true }) })
		await nextTick()
		await nextTick()
		expect(w.find('[data-test="history-load-older"]').exists()).toBe(false)
		const end = w.find('[data-test="history-end"]')
		expect(end.text()).toContain(HISTORY_END)
		expect(document.activeElement).toBe(end.element)
		w.unmount()
	})

	it("leaves focus alone while the button is still there", async () => {
		const w = mount(RunHistoryMore, { props: { state: state({ hasMore: true, cursor: "c1" }), count: 3 }, attachTo: document.body })
		const btn = w.find('[data-test="history-load-older"]')
		;(btn.element as HTMLButtonElement).focus()
		await btn.trigger("click")
		await w.setProps({ state: state({ hasMore: true, cursor: "c1", loadingOlder: true }) })
		await w.setProps({ state: state({ hasMore: true, cursor: "c2", olderAdded: 10 }) })
		await nextTick()
		await nextTick()
		expect(document.activeElement).toBe(w.find('[data-test="history-load-older"]').element)
		w.unmount()
	})
})
