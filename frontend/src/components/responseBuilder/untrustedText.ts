// Text the Response Builder shows but did not write (block labels, bindings, commands, parameters,
// summaries, errors, result values) can carry characters that change how it reads without being
// seen: bidi overrides and isolates (U+202E makes "exe.txt" read "txt.exe"), zero-width characters,
// control characters, invisible fillers. Every such character is shown as a visible marker, the way
// Talon's approval card does, so what the analyst reads is what will run.

// Cc (tab, newline and the CR of a CRLF line end are kept), Cf, Zl, Zp, lone surrogates, every
// Default_Ignorable_Code_Point and U+2800 (the blank braille pattern, a common invisible filler).
const HIDDEN = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Cs}\p{Default_Ignorable_Code_Point}\u2800]/gu

/**
 * Tab and newline read as what they are. So does a CR right before a newline: a CRLF line end
 * (Windows output) renders as one line break and hides nothing. A lone CR is still marked.
 */
function isKept(ch: string, s: string, at: number): boolean {
	return ch === "\n" || ch === "\t" || (ch === "\r" && s.charCodeAt(at + 1) === 10)
}

/** The marker shown in place of a hidden character, e.g. ⟨U+202E⟩. */
export function marker(ch: string): string {
	const cp = ch.codePointAt(0) ?? 0
	return `⟨U+${cp.toString(16).toUpperCase().padStart(4, "0")}⟩`
}

/** The text with every hidden character replaced by its marker; anything else is unchanged. */
export function visibleText(text: unknown): string {
	if (text === null || text === undefined) return ""
	const s = String(text)
	return s.replace(HIDDEN, (ch: string, at: number) => (isKept(ch, s, at) ? ch : marker(ch)))
}

/**
 * The text without the characters `visibleText` would mark (tab, newline and a CRLF's CR are kept).
 * For matching only (search normalisation): what is shown always goes through `visibleText`.
 */
export function stripHidden(text: unknown): string {
	if (text === null || text === undefined) return ""
	const s = String(text)
	return s.replace(HIDDEN, (ch: string, at: number) => (isKept(ch, s, at) ? ch : ""))
}

/** Whether `visibleText` would put a marker in this text. */
export function hasHiddenChars(text: unknown): boolean {
	if (text === null || text === undefined) return false
	const s = String(text)
	for (const m of s.matchAll(HIDDEN)) {
		if (!isKept(m[0], s, m.index ?? 0)) return true
	}
	return false
}

const ESCAPES: Record<string, string> = {
	"\\": "\\\\",
	"\"": "\\\"",
	"\n": "\\n",
	"\r": "\\r",
	"\t": "\\t"
}

/**
 * A string as a JSON literal for display: quoted, with quote, backslash, newline, CR and tab escaped,
 * so a value can never close its own quotes early or draw a fake row under its key. Any other hidden
 * character is a ⟨U+XXXX⟩ marker, as everywhere else.
 */
export function quotedText(text: string): string {
	return `"${visibleText(text.replace(/[\\"\n\r\t]/g, ch => ESCAPES[ch] ?? ch))}"`
}

/** Whether a key would read ambiguously unquoted in a tree row (a quote, a backslash, a line break, a ": "). */
export function keyNeedsQuotes(key: string): boolean {
	return /["\\\n\r\t]|: /.test(key)
}

export const HIDDEN_CHARS_WARNING = "Contains hidden or direction-changing characters, shown as ⟨U+…⟩ markers"
