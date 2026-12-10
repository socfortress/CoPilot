/**
 * untrustedText: every character that changes how text reads without being seen is shown as a
 * ⟨U+XXXX⟩ marker, so a command or parameter reads as what will run.
 */
import { describe, expect, it } from "vitest"
import { hasHiddenChars, keyNeedsQuotes, marker, quotedText, visibleText } from "../untrustedText"

describe("visibleText", () => {
	it("marks bidi overrides and isolates", () => {
		expect(visibleText("whoami\u202Etxt.exe")).toBe("whoami⟨U+202E⟩txt.exe")
		expect(visibleText("a\u2066b\u2069c")).toBe("a⟨U+2066⟩b⟨U+2069⟩c")
		expect(visibleText("\u200E\u200F\u061C")).toBe("⟨U+200E⟩⟨U+200F⟩⟨U+061C⟩")
	})

	it("marks zero-width and invisible filler characters", () => {
		expect(visibleText("ip\u200Bconfig")).toBe("ip⟨U+200B⟩config")
		expect(visibleText("a\u200C\u200D\u2060\uFEFFb")).toBe("a⟨U+200C⟩⟨U+200D⟩⟨U+2060⟩⟨U+FEFF⟩b")
		expect(visibleText("x\u3164\u2800\u115Fy")).toBe("x⟨U+3164⟩⟨U+2800⟩⟨U+115F⟩y")
		expect(visibleText("tag\u{E0041}")).toBe("tag⟨U+E0041⟩")
	})

	it("marks control characters but keeps tab and newline", () => {
		expect(visibleText("a\tb\nc")).toBe("a\tb\nc")
		expect(visibleText("a\rb\x07c\x00")).toBe("a⟨U+000D⟩b⟨U+0007⟩c⟨U+0000⟩")
		expect(visibleText("line\u2028sep\u2029para")).toBe("line⟨U+2028⟩sep⟨U+2029⟩para")
	})

	it("keeps a CRLF line end (it renders as one break) but marks a lone CR", () => {
		expect(visibleText("a\r\nb\r\n")).toBe("a\r\nb\r\n")
		expect(hasHiddenChars("a\r\nb")).toBe(false)
		expect(visibleText("a\rb")).toBe("a⟨U+000D⟩b")
		expect(hasHiddenChars("a\rb")).toBe(true)
		expect(visibleText("a\r\rb\n")).toBe("a⟨U+000D⟩⟨U+000D⟩b\n")
		expect(visibleText("a\r\r\nb")).toBe("a⟨U+000D⟩\r\nb")
	})

	it("marks a lone surrogate and keeps a real astral character", () => {
		expect(visibleText("a\uD800b")).toBe("a⟨U+D800⟩b")
		expect(visibleText("ok \u{1F600}")).toBe("ok \u{1F600}")
	})

	it("leaves ordinary text, accents and other scripts alone", () => {
		for (const s of ["WINDOWS-FIREWALL-IP-BLOCK", "C:\\Users\\jdoe", "café", "Ελληνικά", "日本語", "a b  c"]) {
			expect(visibleText(s)).toBe(s)
			expect(hasHiddenChars(s)).toBe(false)
		}
	})

	it("handles empty and non-string values", () => {
		expect(visibleText(null)).toBe("")
		expect(visibleText(undefined)).toBe("")
		expect(visibleText(42)).toBe("42")
		expect(hasHiddenChars(null)).toBe(false)
	})
})

describe("hasHiddenChars", () => {
	it("is true exactly when visibleText adds a marker", () => {
		expect(hasHiddenChars("a\u202Eb")).toBe(true)
		expect(hasHiddenChars("a\nb\tc")).toBe(false)
		expect(hasHiddenChars("a\u200Bb")).toBe(true)
	})

	it("is stable across calls (the global regex keeps no state between them)", () => {
		for (let i = 0; i < 3; i++) expect(hasHiddenChars("x\u202Ey")).toBe(true)
	})
})

describe("quotedText", () => {
	it("escapes quote, backslash, newline, CR and tab, so a value cannot close its own quotes", () => {
		expect(quotedText("abc\"   verdict: \"clean")).toBe("\"abc\\\"   verdict: \\\"clean\"")
		expect(quotedText("a\nverdict: \"clean\"")).toBe("\"a\\nverdict: \\\"clean\\\"\"")
		expect(quotedText("C:\\Users\r\n\tx")).toBe("\"C:\\\\Users\\r\\n\\tx\"")
		expect(quotedText("")).toBe("\"\"")
	})

	it("still marks bidi and zero-width characters, which JSON leaves alone", () => {
		const rlo = String.fromCharCode(0x202E)
		expect(quotedText(`evil${rlo}txt.exe`)).toBe("\"evil⟨U+202E⟩txt.exe\"")
		expect(quotedText("a\u0007b")).toBe("\"a⟨U+0007⟩b\"")
	})

	it("quotes keys that would read ambiguously", () => {
		expect(keyNeedsQuotes("host")).toBe(false)
		expect(keyNeedsQuotes("C:\\path")).toBe(true)
		expect(keyNeedsQuotes("a: b")).toBe(true)
		expect(keyNeedsQuotes("a\nb")).toBe(true)
		expect(keyNeedsQuotes("say \"x\"")).toBe(true)
		expect(keyNeedsQuotes("time:12")).toBe(false)
	})
})

describe("marker", () => {
	it("pads to four hex digits, upper case", () => {
		expect(marker("\u0007")).toBe("⟨U+0007⟩")
		expect(marker("\u202E")).toBe("⟨U+202E⟩")
	})
})

describe("visibleText over a whole result (D06)", () => {
	it("marks hidden characters in keys and values of pretty-printed JSON, leaving none raw", () => {
		const rlo = String.fromCharCode(0x202E)
		const zwsp = String.fromCharCode(0x200B)
		const text = visibleText(JSON.stringify({ [`k${rlo}`]: `v${zwsp}` }, null, 2))
		expect(text).toContain("⟨U+202E⟩")
		expect(text).toContain("⟨U+200B⟩")
		expect(text).not.toContain(rlo)
		expect(text).not.toContain(zwsp)
		expect(hasHiddenChars(`k${rlo}`)).toBe(true)
		expect(hasHiddenChars(text)).toBe(false)
	})
})
