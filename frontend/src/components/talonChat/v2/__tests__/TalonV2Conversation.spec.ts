/**
 * One v2 thread's conversation: history from the read-back (paged by cursor), new turns from the
 * stream, and the refusals the UI must tell apart: 409 "waiting for a decision" (the message goes
 * back to the composer), the two 403s with their fixed texts (the composer disabled), a thread
 * whose customer is gone (not even read), an archived thread (read, not continued). Every text
 * from talon-analyst renders as text. The composer's keys (#1442): Enter sends, Shift+Enter writes a
 * new line; never a blank message, never while a reply streams (the text stays), never while an
 * input method composes.
 */
import type { TalonV2StreamHandlers } from "@/api/endpoints/talonV2"
import type { TalonV2MessagesPage, TalonV2Thread } from "@/types/talonV2"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { SEND_HINT, SEND_HINT_STREAMING } from "../../composerKeys"
import {
	NOTICE_ARCHIVED,
	NOTICE_BUSY,
	NOTICE_LOAD_FAILED,
	NOTICE_PENDING,
	NOTICE_REVOKED,
	NOTICE_TAGS_NARROWED
} from "../notices"
import TalonV2Conversation from "../TalonV2Conversation.vue"

type StreamChat = (
	threadId: string,
	body: { message: string; message_id?: string },
	handlers: TalonV2StreamHandlers,
	signal?: AbortSignal
) => Promise<void>

const getMessages = vi.fn()
const streamChat = vi.fn<StreamChat>()

vi.mock("@/api", () => ({
	default: {
		talonV2: {
			getMessages: (...args: unknown[]) => getMessages(...args),
			streamChat: (...args: Parameters<StreamChat>) => streamChat(...args)
		}
	}
}))
vi.mock("@/stores/settings", () => ({ useSettingsStore: () => ({ dateFormat: { datetime: "yyyy-MM-dd HH:mm" } }) }))

Element.prototype.scrollTo = vi.fn()

const MarkdownStub = defineComponent({
	name: "Markdown",
	props: { source: { type: String, default: "" } },
	setup: props => () => h("div", { class: "markdown-stub" }, props.source)
})

const HOSTILE = `<img src=x onerror="alert(1)"> **bold** [x](https://evil.invalid)`

const THREAD: TalonV2Thread = {
	id: "0b6f0c55-7a39-4e57-9d6e-3f1a2b3c4d5e",
	title: "ws-1 triage",
	customer_code: "ACME",
	status: "active",
	created_at: "2026-10-16T08:00:00+00:00",
	updated_at: "2026-10-16T08:00:00+00:00",
	archived_at: null,
	accessible: true,
	context_tokens: 500
}

function turn(run: string, prompt: string, reply: string) {
	return [
		{ id: `${run}-user`, role: "user", parts: [{ type: "text", text: prompt, state: "done" }], metadata: {} },
		{
			id: `${run}-assistant`,
			role: "assistant",
			parts: [{ type: "text", text: reply, state: "done" }],
			metadata: { status: "completed" }
		}
	]
}

function page(messages: unknown[], next: string | null = null, contextTokens = 883): { data: TalonV2MessagesPage } {
	return {
		data: { thread: { ...THREAD, context_tokens: contextTokens }, messages, next } as TalonV2MessagesPage
	}
}

function axiosError(status: number, data: unknown) {
	return Object.assign(new Error("Request failed"), { isAxiosError: true, response: { status, data } })
}

function render(thread: TalonV2Thread = THREAD) {
	return mount(TalonV2Conversation, {
		props: { thread },
		global: { stubs: { Markdown: MarkdownStub, Icon: true } }
	})
}

async function type(wrapper: ReturnType<typeof render>, text: string) {
	await wrapper.get("textarea").setValue(text)
}

async function send(wrapper: ReturnType<typeof render>, text: string) {
	await type(wrapper, text)
	await wrapper.get('[data-testid="talon-v2-send"]').trigger("click")
	await flushPromises()
}

/** A keydown on the composer, as the browser sends it; the event, to read `defaultPrevented`. */
async function press(wrapper: ReturnType<typeof render>, init: KeyboardEventInit & { keyCode?: number } = {}) {
	const { keyCode, ...rest } = init
	const event = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, ...rest })
	if (keyCode !== undefined) Object.defineProperty(event, "keyCode", { value: keyCode })
	wrapper.get("textarea").element.dispatchEvent(event)
	await flushPromises()
	return event
}

function composerText(wrapper: ReturnType<typeof render>) {
	return (wrapper.get("textarea").element as HTMLTextAreaElement).value
}

function texts(wrapper: ReturnType<typeof render>) {
	return wrapper.findAll('[data-testid="talon-v2-message"]').map(m => `${m.attributes("data-role")}: ${m.text()}`)
}

describe("talon v2 conversation", () => {
	beforeEach(() => {
		getMessages.mockReset()
		streamChat.mockReset()
	})

	it("renders the thread's newest page from the read-back", async () => {
		getMessages.mockResolvedValueOnce(page(turn("r1", "check ws-1", "ws-1 is clean")))
		const wrapper = render()
		await flushPromises()

		expect(getMessages).toHaveBeenCalledWith(THREAD.id, { limit: 20 }, expect.any(AbortSignal))
		expect(texts(wrapper)).toEqual(["user: check ws-1", "assistant: Talon:ws-1 is clean"])
		expect(wrapper.get('[data-testid="talon-v2-context"]').text()).toBe("context 883")
		expect(wrapper.find('[data-testid="talon-v2-load-older"]').exists()).toBe(false)
	})

	it("loads older turns by cursor, before the ones shown", async () => {
		getMessages
			.mockResolvedValueOnce(page(turn("r2", "second", "two"), "cursor-1"))
			.mockResolvedValueOnce(page(turn("r1", "first", "one"), null))
		const wrapper = render()
		await flushPromises()

		await wrapper.get('[data-testid="talon-v2-load-older"]').trigger("click")
		await flushPromises()
		expect(getMessages).toHaveBeenLastCalledWith(THREAD.id, { limit: 20, before: "cursor-1" }, undefined)
		expect(texts(wrapper)).toEqual(["user: first", "assistant: Talon:one", "user: second", "assistant: Talon:two"])
		expect(wrapper.find('[data-testid="talon-v2-load-older"]').exists()).toBe(false)
	})

	it("streams a new turn into the same rendering, and reports the activity", async () => {
		getMessages.mockResolvedValueOnce(page([]))
		streamChat.mockImplementationOnce(async (_id, _body, handlers) => {
			handlers.onChunk({ type: "text-start", id: "text-1" })
			handlers.onChunk({ type: "text-delta", id: "text-1", delta: "Checking. " })
			handlers.onChunk({ type: "tool-input-start", toolCallId: "c1", toolName: "lookup" })
			handlers.onChunk({
				type: "tool-input-available",
				toolCallId: "c1",
				toolName: "lookup",
				input: { host: "ws-1" }
			})
			handlers.onChunk({
				type: "tool-output-available",
				toolCallId: "c1",
				output: { status: "done", spilled: false }
			})
			handlers.onChunk({
				type: "data-usage",
				data: {
					input_tokens: 9,
					output_tokens: 2,
					requests: 1,
					tool_calls: 1,
					context_tokens: 2400,
					cost_usd: "0"
				}
			})
			handlers.onChunk({ type: "finish" })
			handlers.onEnd({ kind: "finished" })
		})
		const wrapper = render()
		await flushPromises()
		await send(wrapper, "  check ws-1  ")

		const [threadId, body] = streamChat.mock.calls[0]
		expect(threadId).toBe(THREAD.id)
		expect(body.message).toBe("check ws-1")
		expect(body.message_id).toMatch(/^copilot-[\w-]+$/)
		const [user, reply] = wrapper.findAll('[data-testid="talon-v2-message"]')
		expect(user.text()).toContain("check ws-1")
		expect(reply.attributes("data-status")).toBe("completed")
		expect(reply.get('[data-testid="talon-v2-tool"]').attributes("data-state")).toBe("output-available")
		expect(wrapper.get('[data-testid="talon-v2-context"]').text()).toBe("context 2k")
		expect(wrapper.emitted("activity")).toEqual([[{ id: THREAD.id, context_tokens: 2400 }]])
		expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("")
	})

	it("an error after some text keeps the text and shows talon-analyst's fixed text", async () => {
		getMessages.mockResolvedValueOnce(page([]))
		streamChat.mockImplementationOnce(async (_id, _body, handlers) => {
			handlers.onChunk({ type: "text-delta", id: "text-1", delta: "partial " })
			handlers.onChunk({ type: "error", errorText: "Talon request failed: turn limit reached: 30 tool calls" })
			handlers.onChunk({ type: "finish", finishReason: "error" })
			handlers.onEnd({ kind: "finished" })
		})
		const wrapper = render()
		await flushPromises()
		await send(wrapper, "go")

		const reply = wrapper.findAll('[data-testid="talon-v2-message"]')[1]
		expect(reply.attributes("data-status")).toBe("failed")
		expect(reply.text()).toContain("partial")
		expect(reply.get('[data-testid="talon-v2-error"]').text()).toBe(
			"Talon request failed: turn limit reached: 30 tool calls"
		)
		expect(wrapper.emitted("activity")).toBeUndefined()
	})

	it("409: waiting for a decision; the message goes back to the composer", async () => {
		getMessages.mockResolvedValueOnce(page([]))
		streamChat.mockImplementationOnce(async (_id, _body, handlers) =>
			handlers.onEnd({
				kind: "refused",
				status: 409,
				detail: "an action in this thread is waiting for a decision in CoPilot"
			})
		)
		const wrapper = render()
		await flushPromises()
		await send(wrapper, "and now?")

		expect(wrapper.get('[data-testid="talon-v2-notice"]').text()).toBe(NOTICE_PENDING)
		expect(NOTICE_PENDING).toMatch(/waiting for a decision/i)
		expect(wrapper.findAll('[data-testid="talon-v2-message"]')).toHaveLength(0)
		const textarea = wrapper.get("textarea").element as HTMLTextAreaElement
		expect(textarea.value).toBe("and now?")
		expect(textarea.disabled).toBe(false)
	})

	it.each([
		["access to this thread's customer was removed", NOTICE_REVOKED],
		["your alert access changed since this thread began; start a new thread", NOTICE_TAGS_NARROWED]
	])("a 403 on the chat (%s) shows its fixed text and disables the composer", async (detail, notice) => {
		getMessages.mockResolvedValueOnce(page([]))
		streamChat.mockImplementationOnce(async (_id, _body, handlers) =>
			handlers.onEnd({ kind: "refused", status: 403, detail })
		)
		const wrapper = render()
		await flushPromises()
		await send(wrapper, "hello")

		expect(wrapper.get('[data-testid="talon-v2-notice"]').text()).toBe(notice)
		expect((wrapper.get("textarea").element as HTMLTextAreaElement).disabled).toBe(true)
		expect(wrapper.get('[data-testid="talon-v2-send"]').attributes("disabled")).toBeDefined()
	})

	it.each([
		["access to this thread's customer was removed", NOTICE_REVOKED],
		["your alert access changed since this thread began; start a new thread", NOTICE_TAGS_NARROWED]
	])("a 403 on the read-back (%s) shows its fixed text and disables the composer", async (detail, notice) => {
		getMessages.mockRejectedValueOnce(axiosError(403, { detail }))
		const wrapper = render()
		await flushPromises()

		expect(wrapper.get('[data-testid="talon-v2-notice"]').text()).toBe(notice)
		expect(wrapper.findAll('[data-testid="talon-v2-message"]')).toHaveLength(0)
		expect((wrapper.get("textarea").element as HTMLTextAreaElement).disabled).toBe(true)
	})

	it("a page CoPilot can't relay (502) is asked again with fewer turns", async () => {
		getMessages
			.mockRejectedValueOnce(axiosError(502, { detail: "Talon request failed" }))
			.mockRejectedValueOnce(axiosError(502, { detail: "Talon request failed" }))
			.mockResolvedValueOnce(page(turn("r9", "big", "reply"), "cursor-9"))
		const wrapper = render()
		await flushPromises()

		expect(getMessages.mock.calls.map(call => call[1])).toEqual([{ limit: 20 }, { limit: 5 }, { limit: 1 }])
		expect(texts(wrapper)).toEqual(["user: big", "assistant: Talon:reply"])

		getMessages
			.mockRejectedValueOnce(axiosError(502, { detail: "Talon request failed" }))
			.mockResolvedValueOnce(page(turn("r8", "older", "o"), null))
		await wrapper.get('[data-testid="talon-v2-load-older"]').trigger("click")
		await flushPromises()
		expect(getMessages.mock.calls.slice(3).map(call => call[1])).toEqual([
			{ limit: 20, before: "cursor-9" },
			{ limit: 5, before: "cursor-9" }
		])
		expect(texts(wrapper)).toHaveLength(4)
	})

	it("still a 502 with one turn: the fixed error, with Retry", async () => {
		getMessages.mockRejectedValue(axiosError(502, { detail: "Talon request failed" }))
		const wrapper = render()
		await flushPromises()
		expect(getMessages).toHaveBeenCalledTimes(3)
		expect(wrapper.get('[data-testid="talon-v2-load-error"]').text()).toContain(NOTICE_LOAD_FAILED)

		getMessages.mockReset().mockResolvedValueOnce(page(turn("r1", "q", "a")))
		await wrapper.get('[data-testid="talon-v2-load-error"] button').trigger("click")
		await flushPromises()
		expect(texts(wrapper)).toHaveLength(2)
	})

	it("talon-analyst busy (503): a fixed text with Retry, not asked again on its own", async () => {
		getMessages.mockRejectedValueOnce(axiosError(503, { detail: "Talon request failed" }))
		const wrapper = render()
		await flushPromises()
		expect(getMessages).toHaveBeenCalledTimes(1)
		expect(wrapper.get('[data-testid="talon-v2-load-error"]').text()).toContain(NOTICE_BUSY)
		expect(wrapper.find('[data-testid="talon-v2-load-error"] button').exists()).toBe(true)
	})

	it("a thread whose customer is gone isn't read, and can't be continued", async () => {
		const wrapper = render({ ...THREAD, accessible: false })
		await flushPromises()

		expect(getMessages).not.toHaveBeenCalled()
		expect(wrapper.get('[data-testid="talon-v2-notice"]').text()).toBe(NOTICE_REVOKED)
		expect((wrapper.get("textarea").element as HTMLTextAreaElement).disabled).toBe(true)
	})

	it("an archived thread is read but not continued", async () => {
		getMessages.mockResolvedValueOnce(page(turn("r1", "q", "a")))
		const wrapper = render({ ...THREAD, status: "archived", archived_at: "2026-10-16T09:00:00+00:00" })
		await flushPromises()

		expect(texts(wrapper)).toHaveLength(2)
		expect(wrapper.get('[data-testid="talon-v2-notice"]').text()).toBe(NOTICE_ARCHIVED)
		expect((wrapper.get("textarea").element as HTMLTextAreaElement).disabled).toBe(true)
	})

	it("a thread that is gone says so and tells the list", async () => {
		getMessages.mockRejectedValueOnce(axiosError(404, { detail: "thread not found" }))
		const wrapper = render()
		await flushPromises()

		expect(wrapper.get('[data-testid="talon-v2-notice"]').attributes("data-kind")).toBe("gone")
		expect(wrapper.emitted("gone")).toEqual([[THREAD.id]])
	})

	it("a refusal's detail and a load error are shown as text", async () => {
		getMessages.mockRejectedValueOnce(axiosError(400, { detail: HOSTILE }))
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="talon-v2-load-error"]').text()).toContain(HOSTILE)

		getMessages.mockResolvedValueOnce(page([]))
		await wrapper.get('[data-testid="talon-v2-load-error"] button').trigger("click")
		await flushPromises()
		streamChat.mockImplementationOnce(async (_id, _body, handlers) =>
			handlers.onEnd({ kind: "refused", status: 400, detail: HOSTILE })
		)
		await send(wrapper, "x")
		expect(wrapper.get('[data-testid="talon-v2-notice"]').text()).toBe(HOSTILE)
		expect(wrapper.find("img").exists()).toBe(false)
		expect(wrapper.find("strong").exists()).toBe(false)
		expect(wrapper.find("a").exists()).toBe(false)
	})

	it("stop aborts the stream; the reply is kept as cut off", async () => {
		getMessages.mockResolvedValueOnce(page([]))
		streamChat.mockImplementationOnce(
			(_id, _body, handlers, signal) =>
				new Promise<void>(resolve => {
					handlers.onChunk({ type: "text-delta", id: "text-1", delta: "half" })
					signal?.addEventListener("abort", () => {
						handlers.onEnd({ kind: "aborted" })
						resolve()
					})
				})
		)
		const wrapper = render()
		await flushPromises()
		await send(wrapper, "long one")
		await wrapper.get('[data-testid="talon-v2-send"]').trigger("click")
		await flushPromises()

		const reply = wrapper.findAll('[data-testid="talon-v2-message"]')[1]
		expect(reply.attributes("data-status")).toBe("cut_off")
		expect(reply.text()).toContain("half")
	})
})

describe("talon v2 composer keys (#1442)", () => {
	beforeEach(() => {
		getMessages.mockReset()
		streamChat.mockReset()
		getMessages.mockResolvedValue(page([]))
		streamChat.mockImplementation(async (_id, _body, handlers) => {
			handlers.onChunk({ type: "text-delta", id: "text-1", delta: "ok" })
			handlers.onChunk({ type: "finish" })
			handlers.onEnd({ kind: "finished" })
		})
	})

	it("sends on Enter, without writing a new line", async () => {
		const wrapper = render()
		await flushPromises()
		await type(wrapper, "check ws-1")

		const event = await press(wrapper)

		expect(event.defaultPrevented).toBe(true)
		expect(streamChat).toHaveBeenCalledTimes(1)
		expect(streamChat.mock.calls[0][1].message).toBe("check ws-1")
		expect(composerText(wrapper)).toBe("")
		expect(wrapper.get('[data-testid="talon-v2-user-text"]').text()).toBe("check ws-1")
	})

	it("sends on Ctrl+Enter and ⌘+Enter too", async () => {
		const wrapper = render()
		await flushPromises()
		await type(wrapper, "one")
		await press(wrapper, { ctrlKey: true })
		await type(wrapper, "two")
		await press(wrapper, { metaKey: true })

		expect(streamChat.mock.calls.map(call => call[1].message)).toEqual(["one", "two"])
	})

	it("leaves Shift+Enter to the browser, which writes the new line, and sends nothing", async () => {
		const wrapper = render()
		await flushPromises()
		await type(wrapper, "line one")

		const event = await press(wrapper, { shiftKey: true })

		expect(event.defaultPrevented).toBe(false)
		expect(streamChat).not.toHaveBeenCalled()
		expect(composerText(wrapper)).toBe("line one")
	})

	it("a message of several lines, typed or pasted, is sent with its line breaks", async () => {
		const wrapper = render()
		await flushPromises()
		await type(wrapper, "first line\nsecond line\n\n\tindented\n")

		await press(wrapper)

		expect(streamChat.mock.calls[0][1].message).toBe("first line\nsecond line\n\n\tindented")
	})

	it.each([
		["empty", ""],
		["blank", "  \n\t "]
	])("does nothing on Enter in an %s composer, not even a new line", async (_name, text) => {
		const wrapper = render()
		await flushPromises()
		await type(wrapper, text)

		const event = await press(wrapper)

		expect(event.defaultPrevented).toBe(true)
		expect(streamChat).not.toHaveBeenCalled()
		expect(composerText(wrapper)).toBe(text)
	})

	it.each([
		["isComposing", { isComposing: true }],
		["Safari's keyCode 229", { keyCode: 229 }]
	])("sends nothing on an Enter that confirms an input method's text (%s)", async (_name, init) => {
		const wrapper = render()
		await flushPromises()
		await type(wrapper, "東京")

		const event = await press(wrapper, init)

		expect(event.defaultPrevented).toBe(false)
		expect(streamChat).not.toHaveBeenCalled()
		expect(composerText(wrapper)).toBe("東京")
	})

	it("while a reply streams, Enter neither sends nor stops it, and the text stays for when it ends", async () => {
		let finishReply: () => void = () => {}
		let replySignal: AbortSignal | undefined
		streamChat.mockImplementationOnce(
			(_id, _body, handlers, signal) =>
				new Promise<void>(resolve => {
					replySignal = signal
					handlers.onChunk({ type: "text-delta", id: "text-1", delta: "thinking" })
					finishReply = () => {
						handlers.onChunk({ type: "finish" })
						handlers.onEnd({ kind: "finished" })
						resolve()
					}
				})
		)
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="talon-v2-send-hint"]').text()).toBe(SEND_HINT)
		await type(wrapper, "first")
		await press(wrapper)
		expect(wrapper.get('[data-testid="talon-v2-send-hint"]').text()).toBe(SEND_HINT_STREAMING)

		await type(wrapper, "the next question")
		const event = await press(wrapper)

		expect(event.defaultPrevented).toBe(true)
		expect(streamChat).toHaveBeenCalledTimes(1)
		expect(replySignal?.aborted).toBe(false)
		expect(composerText(wrapper)).toBe("the next question")

		finishReply()
		await flushPromises()
		expect(wrapper.get('[data-testid="talon-v2-send-hint"]').text()).toBe(SEND_HINT)
		await press(wrapper)
		expect(streamChat.mock.calls.map(call => call[1].message)).toEqual(["first", "the next question"])
		expect(composerText(wrapper)).toBe("")
	})

	it("the hint describes the composer, and goes with it when the thread can't take a message", async () => {
		const wrapper = render()
		await flushPromises()
		const hint = wrapper.get('[data-testid="talon-v2-send-hint"]')
		expect(hint.text()).toBe(SEND_HINT)
		expect(wrapper.get("textarea").attributes("aria-describedby")).toBe(hint.attributes("id"))

		const archived = render({ ...THREAD, status: "archived", archived_at: "2026-10-16T09:00:00+00:00" })
		await flushPromises()
		expect(archived.find('[data-testid="talon-v2-send-hint"]').exists()).toBe(false)
		expect(archived.get("textarea").attributes("aria-describedby")).toBeUndefined()
	})
})
