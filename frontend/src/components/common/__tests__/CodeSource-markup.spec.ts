/**
 * What the code viewer shows is often somebody else's text. Whoever can make a monitored server log a
 * line chooses it (one web request is enough), and an analyst then opens the event. So with the real
 * highlighter too, markup in it stays text: it never becomes an element.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { createHighlighter } from "shiki"
import { createJavaScriptRegexEngine } from "shiki/engine/javascript"
import { describe, expect, it, vi } from "vitest"
import ScaResultItemDetails from "@/components/agents/sca/ScaResultItemDetails.vue"
import { MAX_HIGHLIGHT_CHARS } from "@/utils/code-highlight"
import CodeSource from "../CodeSource.vue"

const highlighter = createHighlighter({
	themes: ["slack-ochin", "aurora-x"],
	langs: ["json", "xml", "html", "shellscript", "powershell", "javascript", "http", "php", "sql"],
	engine: createJavaScriptRegexEngine()
})
vi.mock("@/utils/highlighter", async original => ({
	...(await original<typeof import("@/utils/highlighter")>()),
	getHighlighter: () => highlighter
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { template: "<i />" } }))

const IMAGE = "<img src=x onerror=console.log('ran')>"
const LOG_LINE = `203.0.113.7 - - [27/Dec/2026:16:13:38 +0000] "GET /a?b=1&c=2 HTTP/1.1" 404 153 "-" "${IMAGE}"`

async function shown(code: string | object, lang?: string) {
	const wrapper = mount(CodeSource, { props: { code, lang } })
	// Before the highlighter has answered, and after.
	expect(wrapper.element.querySelector("img")).toBeNull()
	await highlighter
	await flushPromises()
	return wrapper.element as HTMLElement
}

describe("markup in what the code viewer shows", () => {
	it("stays text in a log line, which is shown exactly as it was logged", async () => {
		const el = await shown(LOG_LINE)
		expect(el.querySelector("pre.shiki")?.textContent).toBe(LOG_LINE)
		expect(el.querySelector("img")).toBeNull()
	})

	it("stays text in an event shown as JSON", async () => {
		const event = { rule_level: 5, full_log: LOG_LINE }
		const el = await shown(event, "json")
		expect(JSON.parse(el.querySelector("pre.shiki")?.textContent ?? "")).toEqual(event)
		expect(el.querySelector("img")).toBeNull()
	})

	it.each([
		["xml", `<rule id="100010" level="5">\n  <description>a &lt; b &amp;&amp; c ${IMAGE}</description>\n</rule>`],
		["html", `<script>alert(1)</script>${IMAGE}`]
	])("stays text in %s, shown as written", async (lang, code) => {
		const el = await shown(code, lang)
		expect(el.querySelector("pre.shiki")?.textContent).toBe(code)
		expect(el.querySelector("img, script, rule")).toBeNull()
	})

	it("stays text in code too large to highlight", async () => {
		const code = `${IMAGE}${"A".repeat(MAX_HIGHLIGHT_CHARS)}`
		const el = await shown(code)
		expect(el.querySelector("pre.shiki")).toBeNull()
		expect(el.querySelector("pre")?.textContent).toBe(code)
		expect(el.querySelector("img")).toBeNull()
	})

	it("stays text in the command of an SCA check", async () => {
		const command = `sh -c "grep -E 'a|b' < /etc/passwd && echo ${IMAGE}"`
		const data = {
			id: 1,
			policy_id: "cis",
			title: "A check",
			command,
			condition: "all",
			result: "failed",
			compliance: [],
			rules: []
		}
		const wrapper = mount(ScaResultItemDetails, { props: { data: data as never } })
		await highlighter
		await flushPromises()
		expect(wrapper.element.querySelector("pre.shiki")?.textContent).toBe(command)
		expect(wrapper.element.querySelector("img")).toBeNull()
	})
})
