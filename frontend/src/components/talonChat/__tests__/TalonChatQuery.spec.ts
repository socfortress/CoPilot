/**
 * The v1 Talon chat's composer keys (#1442): Enter sends, Shift+Enter writes a new line. Enter never
 * sends a blank message, never sends or stops while a reply streams (the button stops it; the text
 * stays), and never confirms an input method's composition as a message.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import { SEND_HINT, SEND_HINT_STREAMING } from "../composerKeys"
import TalonChatQuery from "../TalonChatQuery.vue"

function render(props: { input?: string | null; loading?: boolean } = {}) {
	const wrapper = mount(TalonChatQuery, {
		props: {
			input: props.input ?? null,
			loading: props.loading ?? false,
			"onUpdate:input": (value: string | null) => wrapper.setProps({ input: value })
		},
		global: { stubs: { Icon: true } }
	})
	return wrapper
}

/** A keydown on the composer, as the browser sends it; the event, to read `defaultPrevented`. */
function press(wrapper: ReturnType<typeof render>, init: KeyboardEventInit & { keyCode?: number } = {}) {
	const { keyCode, ...rest } = init
	const event = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, ...rest })
	if (keyCode !== undefined) Object.defineProperty(event, "keyCode", { value: keyCode })
	wrapper.get("textarea").element.dispatchEvent(event)
	return event
}

function sent(wrapper: ReturnType<typeof render>) {
	return (wrapper.emitted("message") ?? []).map(([message]) => (message as { input: string }).input)
}

describe("talon v1 composer keys (#1442)", () => {
	it("sends on Enter, empties the composer and writes no new line", async () => {
		const wrapper = render({ input: "investigate host-1" })

		const event = press(wrapper)
		await wrapper.vm.$nextTick()

		expect(event.defaultPrevented).toBe(true)
		expect(sent(wrapper)).toEqual(["investigate host-1"])
		expect(wrapper.props("input")).toBeNull()
	})

	it("sends on Ctrl+Enter too", () => {
		const wrapper = render({ input: "hello" })
		press(wrapper, { ctrlKey: true })
		expect(sent(wrapper)).toEqual(["hello"])
	})

	it("leaves Shift+Enter to the browser, which writes the new line, and sends nothing", () => {
		const wrapper = render({ input: "line one" })

		const event = press(wrapper, { shiftKey: true })

		expect(event.defaultPrevented).toBe(false)
		expect(sent(wrapper)).toEqual([])
		expect(wrapper.props("input")).toBe("line one")
	})

	it("a message of several lines is sent as typed, its line breaks kept", async () => {
		const wrapper = render()
		await wrapper.get("textarea").setValue("first line\nsecond line\n\n\tindented\n")
		expect(wrapper.props("input")).toBe("first line\nsecond line\n\n\tindented\n")

		press(wrapper)

		expect(sent(wrapper)).toEqual(["first line\nsecond line\n\n\tindented\n"])
	})

	it.each([
		["empty", null],
		["blank", "  \n\t "]
	])("does nothing on Enter in an %s composer, not even a new line", (_name, input) => {
		const wrapper = render({ input })

		const event = press(wrapper)

		expect(event.defaultPrevented).toBe(true)
		expect(sent(wrapper)).toEqual([])
		expect(wrapper.props("input")).toBe(input)
	})

	it.each([
		["isComposing", { isComposing: true }],
		["Safari's keyCode 229", { keyCode: 229 }]
	])("sends nothing on an Enter that confirms an input method's text (%s)", (_name, init) => {
		const wrapper = render({ input: "東京" })

		const event = press(wrapper, init)

		expect(event.defaultPrevented).toBe(false)
		expect(sent(wrapper)).toEqual([])
	})

	it("while a reply streams, Enter neither sends nor stops it, and the text stays", () => {
		const wrapper = render({ input: "the next question", loading: true })
		expect(wrapper.get('[data-testid="talon-chat-send-hint"]').text()).toBe(SEND_HINT_STREAMING)

		const event = press(wrapper)

		expect(event.defaultPrevented).toBe(true)
		expect(sent(wrapper)).toEqual([])
		expect(wrapper.emitted("stop")).toBeUndefined()
		expect(wrapper.props("input")).toBe("the next question")
	})

	it("the button still stops a reply, and sends otherwise", async () => {
		const wrapper = render({ input: "hello", loading: true })
		await wrapper.get('[data-testid="talon-chat-send"]').trigger("click")
		expect(wrapper.emitted("stop")).toHaveLength(1)
		expect(sent(wrapper)).toEqual([])

		await wrapper.setProps({ loading: false })
		await wrapper.get('[data-testid="talon-chat-send"]').trigger("click")
		expect(sent(wrapper)).toEqual(["hello"])
	})

	it("the hint describes the composer", () => {
		const wrapper = render()
		const hint = wrapper.get('[data-testid="talon-chat-send-hint"]')
		expect(hint.text()).toBe(SEND_HINT)
		expect(wrapper.get("textarea").attributes("aria-describedby")).toBe(hint.attributes("id"))
	})
})
