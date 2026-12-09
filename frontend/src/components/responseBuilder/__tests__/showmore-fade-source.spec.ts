/**
 * SH11 (a): a collapsed description is faded only when it really overflows. The fade is CSS (mask-image), which jsdom
 * doesn't apply, so the specs that mount LibraryPanel and CatalogRow can only see the `faded` class: this reads their
 * styles and pins that every mask-image sits under a selector requiring both `.clamped` and `.faded`, so a description
 * that fits exactly (clamped, not faded) is never masked. Read with node:fs, as no-truncation.spec does (vitest turns
 * `?raw` style imports into empty strings).
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

const FILES = ["LibraryPanel.vue", "CatalogRow.vue"]

/** Each mask-image declaration with the nested selectors open around it (SCSS `&` joined to its parent). */
function maskSelectors(source: string): string[] {
	const style = source.slice(source.indexOf("<style"))
	const stack: string[] = []
	const out: string[] = []
	let buf = ""
	for (const ch of style) {
		if (ch === "{") {
			stack.push(buf.trim().split("\n").pop()?.trim() ?? "")
			buf = ""
		} else if (ch === "}") {
			stack.pop()
			buf = ""
		} else if (ch === ";") {
			if (/^\s*(?:-webkit-)?mask-image\s*:/.test(buf.split("\n").pop() ?? buf)) {
				out.push(stack.reduce((sel, part) => (part.startsWith("&") ? sel + part.slice(1) : `${sel} ${part}`.trim()), ""))
			}
			buf = ""
		} else {
			buf += ch
		}
	}
	return out
}

describe("show-more fade selectors (SH11)", () => {
	it.each(FILES)("%s masks a description only when it is both clamped and faded", file => {
		const source = readFileSync(join(__dirname, "..", file), "utf8")
		const sels = maskSelectors(source)
		expect(sels.length).toBeGreaterThan(0)
		for (const sel of sels) {
			const last = sel.split(" ").pop() ?? ""
			expect(last, sel).toContain(".clamped")
			expect(last, sel).toContain(".faded")
		}
	})
})
