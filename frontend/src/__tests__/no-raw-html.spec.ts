import { readdirSync, readFileSync } from "node:fs"
import { join, relative } from "node:path"
import { describe, expect, it } from "vitest"

/**
 * Text from elsewhere (a log line, a case's name) must never reach the page as HTML: script in it would
 * run in the reader's session. `{{ text }}` and `h("strong", text)` show it as text. The few files that
 * put HTML into the page themselves are listed here, with why that is safe.
 */
const ALLOWED: Record<string, string> = {
	"components/copilotSearches/GraylogSyntaxReference.vue": "its own fixed notes, nothing from outside",
	"directives/v-shiki.ts": "what Shiki makes of a block's text, which it escapes"
}

const WRITES_HTML =
	/\bv-html\b|\b(?:inner|outer)HTML\b|\binsertAdjacentHTML\b|\bcreateContextualFragment\b|\bsetHTMLUnsafe\b|\bdocument\.write/

const SRC = join(__dirname, "..")

function sourceFiles(dir: string): string[] {
	return readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
		const path = join(dir, entry.name)
		if (entry.isDirectory()) return entry.name === "__tests__" ? [] : sourceFiles(path)
		return /\.(?:ts|tsx|vue)$/.test(entry.name) ? [path] : []
	})
}

function withoutComments(source: string): string {
	return source
		.replace(/<!--[\s\S]*?-->/g, "")
		.replace(/\/\*[\s\S]*?\*\//g, "")
		.replace(/(^|\s)\/\/.*$/gm, "$1")
}

describe("raw HTML", () => {
	it("is put into the page only where it is known to be safe", () => {
		const writers = sourceFiles(SRC)
			.filter(file => WRITES_HTML.test(withoutComments(readFileSync(file, "utf8"))))
			.map(file => relative(SRC, file))
		expect(writers.sort()).toEqual(Object.keys(ALLOWED).sort())
	})
})
