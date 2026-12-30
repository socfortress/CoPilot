import flourite from "flourite"
import { codeThemes, getHighlighter, loadLanguages, supportedLanguage } from "@/utils/highlighter"

/**
 * Highlights the code an element holds: `<div v-shiki="{ lang }"><pre>{{ code }}</pre></div>`.
 *
 * The code can be somebody else's (a log line, an attacker's script). It is read as the text the block
 * shows, never as its HTML, and what goes back into the page is Shiki's, which escapes it. So the
 * block must hold it as text too: `{{ code }}`, never `v-html`.
 */
const vShiki = {
	created: async (el: HTMLElement, binding: { value: { lang?: string; fallbackLang?: string } }) => {
		const block = el.children[0]

		if (!block) return

		const code = block.textContent ?? ""

		let flouriteDetect = null
		if (!binding?.value?.lang) {
			const fl = flourite(code, { shiki: true }).language
			if (fl !== "unknown") {
				flouriteDetect = fl
			}
		}

		const language = binding?.value?.lang || flouriteDetect || binding?.value?.fallbackLang || "text"

		const formattedCode = (val: string) => {
			try {
				return JSON.stringify(JSON.parse(val), null, 4)
			} catch {
				return val
			}
		}

		const highlighter = await getHighlighter()
		await loadLanguages(highlighter, [language])
		const html = highlighter.codeToHtml(formattedCode(code), {
			lang: supportedLanguage(highlighter, language),
			themes: codeThemes
		})
		el.innerHTML = html
	}
}

export default vShiki
