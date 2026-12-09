/**
 * DE-7: BlockSentence renders a sentence as text nodes: words as text, each operand whole inside its own <bdi>, an
 * unknown operator inside <code><bdi>. Untrusted text never becomes markup, hidden characters show as their
 * ⟨U+XXXX⟩ markers, and a long sentence collapses behind a visible "Show all" toggle with every character still there.
 */
import type { BlockSentence as Sentence, SentencePart } from "../blockSentence"
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import BlockSentence from "../BlockSentence.vue"

function sentence(parts: SentencePart[]): Sentence {
	return { type: "decision", parts, text: parts.map(p => p.text).join("") }
}

const DECISION_LINE = sentence([
	{ kind: "word", text: "If " },
	{ kind: "operand", text: "vt_1 · last_analysis_stats.malicious", source: "block", mono: true },
	{ kind: "word", text: " is greater than " },
	{ kind: "operand", text: "“0”", source: "literal", mono: false }
])

describe("de-7 BlockSentence", () => {
	it("renders words as text and operands inside <bdi>, spacing kept", () => {
		const w = mount(BlockSentence, { props: { sentence: DECISION_LINE } })
		expect(w.text()).toBe("If vt_1 · last_analysis_stats.malicious is greater than “0”")
		const bdis = w.findAll("bdi.rb-sent-op")
		expect(bdis.map(b => b.text())).toEqual(["vt_1 · last_analysis_stats.malicious", "“0”"])
		expect(bdis[0].classes()).toContain("rb-sent-op--block")
		expect(bdis[1].classes()).toContain("rb-sent-op--literal")
		expect(w.find("[data-test=block-sentence]").classes()).toContain("rb-sent--card")
		expect(w.find("button").exists()).toBe(false)
	})

	it("an unknown operator is its raw key inside <code><bdi>", () => {
		const w = mount(BlockSentence, {
			props: { sentence: sentence([{ kind: "word", text: "If " }, { kind: "code", text: "matches_regex" }]), size: "panel" }
		})
		expect(w.find("code.rb-sent-code > bdi").text()).toBe("matches_regex")
		expect(w.find("[data-test=block-sentence]").classes()).toContain("rb-sent--panel")
	})

	it("operand text never becomes markup, and hidden characters show as markers", () => {
		const evil = "“<b>x</b>‮exe.txt”"
		const w = mount(BlockSentence, { props: { sentence: sentence([{ kind: "word", text: "If " }, { kind: "operand", text: evil, source: "literal", mono: false }]) } })
		expect(w.find("b").exists()).toBe(false)
		expect(w.text()).toContain("<b>x</b>")
		expect(w.text()).toContain("⟨U+202E⟩")
		expect(w.text()).not.toContain("‮")
		expect(w.html()).toContain("&lt;b&gt;")
	})

	it("a long sentence collapses behind 'Show all (N characters)', nothing sliced", async () => {
		const long = "x".repeat(300)
		const s = sentence([
			{ kind: "word", text: "If " },
			{ kind: "operand", text: `“${long}”`, source: "literal", mono: false }
		])
		const w = mount(BlockSentence, { props: { sentence: s, size: "row" } })
		expect(w.find(".rb-sent-body").classes()).toContain("rb-sent--collapsed")
		const btn = w.find("button")
		expect(btn.text()).toBe(`Show all (${s.text.length} characters)`)
		expect(btn.attributes("aria-expanded")).toBe("false")
		expect(btn.classes()).toEqual(expect.arrayContaining(["nodrag", "nopan", "nokey"]))
		expect(w.text()).toContain(long)
		await btn.trigger("click")
		expect(w.find(".rb-sent-body").classes()).not.toContain("rb-sent--collapsed")
		expect(w.find("button").text()).toBe("Show less")
		expect(w.find("button").attributes("aria-expanded")).toBe("true")
	})

	it("the toggle's click and keys don't reach the row it sits in", async () => {
		let rowClicks = 0
		let rowKeys = 0
		const s = sentence([{ kind: "operand", text: "y".repeat(260), source: "literal", mono: false }])
		const host = document.createElement("div")
		host.addEventListener("click", () => rowClicks++)
		host.addEventListener("keydown", () => rowKeys++)
		document.body.appendChild(host)
		const w = mount(BlockSentence, { props: { sentence: s }, attachTo: host })
		await w.find("button").trigger("click")
		await w.find("button").trigger("keydown", { key: "Enter" })
		expect(rowClicks).toBe(0)
		expect(rowKeys).toBe(0)
		w.unmount()
		host.remove()
	})
})
