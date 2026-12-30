import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import { getHighlighter } from "@/utils/highlighter"
import CodeSource from "../CodeSource.vue"

/**
 * What the code viewer shows can be somebody else's text: whoever can make a monitored server log a line
 * chooses it. With the real highlighter too, markup in it stays text.
 */

const LOG_LINE = '"GET /a?b=1&c=2 HTTP/1.1" 404 "<img src=x onerror=console.log(\'ran\')>"'

describe("markup in what the code viewer shows", () => {
	it.each([
		["a log line", LOG_LINE, undefined, LOG_LINE],
		["an event shown as JSON", { full_log: LOG_LINE }, "json", JSON.stringify({ full_log: LOG_LINE }, null, 4)]
	])("stays text in %s", async (_what, code, lang, text) => {
		const wrapper = mount(CodeSource, { props: { code, lang } })
		expect(wrapper.element.querySelector("img")).toBeNull()
		await getHighlighter()
		await flushPromises()
		await expect.poll(() => wrapper.element.querySelector("pre.shiki")?.textContent).toBe(text)
		expect(wrapper.element.querySelector("img")).toBeNull()
	})
})
