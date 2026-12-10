import { readFileSync } from "node:fs"
import { join } from "node:path"
/**
 * SB-26D: what "Read a Shuffle file" returned, in the data pane: the details, the run note, a size Shuffle recorded
 * wrong, and the content. Text is a text node in a box that scrolls inside, whole (never markup, nothing cut here),
 * with its encoding, the lossy note, the truncated banner and a Copy of the whole content; not text shows only its
 * size and SHA-256 (or why none) and whether it matches Shuffle's record; "No such file"; a failed block shows nothing.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ShuffleFileResult from "../ShuffleFileResult.vue"
import {
	CONTENT_LABEL,
	EMPTY_FILE_TEXT,
	FILE_BINARY_NOTE,
	FILE_HASH_SKIPPED,
	FILE_NO_RUN_NOTE,
	FILE_NOT_ACTIVE,
	LOSSY_NOTE,
	NO_SUCH_FILE,
	SHA_MATCHES_TEXT,
	TRUNCATED_BANNER,
	UNTRUSTED_NOTE
} from "../shuffleFiles"
import { binaryResult, FILE_A, notActiveResult, notFoundResult, SHA_A, textResult } from "./fixtures/shuffleFiles"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
const clipboard = vi.hoisted(() => ({ writeClipboard: vi.fn(async () => true) }))
vi.mock("../clipboard", () => clipboard)

function render(data: unknown, status: string = "ok") {
	return mount(ShuffleFileResult, { props: { data, status, label: "read_file_1" } })
}

describe("shuffleFileResult: a text file (SB-26D)", () => {
	it("shows the details, the run note, the encoding, the hashes' match and the content as text", () => {
		const w = render(textResult())
		const details = w.find("[data-test='sf-details']")
		expect(details.text()).toContain("weekly-report.csv")
		expect(details.text()).toContain(FILE_A)
		expect(details.text()).toContain("Weekly export")
		expect(details.text()).toContain("UTC 2026-11-30T10:00:00.000Z")
		expect(w.find("[data-test='sf-run-note']").text()).toBe(FILE_NO_RUN_NOTE)
		expect(w.find("[data-test='sf-encoding']").text()).toBe("UTF-8")
		expect(w.find("[data-test='sf-matches']").text()).toBe("SHA-256 matches Shuffle's record")
		const pre = w.find("[data-test='sf-content']")
		expect(pre.element.tagName).toBe("PRE")
		expect(pre.element.textContent).toBe("host,score\nwin-01,7\n")
		expect(w.find("[data-test='sf-untrusted']").text()).toBe(UNTRUSTED_NOTE)
		expect(w.find("[data-test='sf-truncated']").exists()).toBe(false)
		expect(w.find("[data-test='sf-lossy']").exists()).toBe(false)
		expect(w.find("[data-test='sf-status']").text()).toBe("Active")
	})

	it("markup in the content is text: nothing renders as an element", () => {
		const content = "<img src=x onerror=alert(1)>\n<script>alert(2)</script>\n**bold** [link](https://evil.example)"
		const w = render(textResult({ content, filename: "<b>name</b>" }))
		expect(w.find("[data-test='sf-content']").element.textContent).toBe(content)
		expect(w.find("img").exists()).toBe(false)
		expect(w.find("script").exists()).toBe(false)
		expect(w.find("a").exists()).toBe(false)
		expect(w.find("b").exists()).toBe(false)
		expect(w.find("strong").exists()).toBe(false)
	})

	it("a long content is there whole (it scrolls inside)", () => {
		const big = `${"line of text\n".repeat(24_000)}end`
		const w = render(textResult({ content: big, content_truncated: true }))
		expect(w.find("[data-test='sf-content']").element.textContent).toBe(big)
		expect(w.find("[data-test='sf-truncated']").text()).toBe(TRUNCATED_BANNER)
		expect(w.text()).not.toContain("…")
	})

	it("lossy and UTF-16 say so", () => {
		const lossy = render(textResult({ content: "a�b", content_lossy: true }))
		expect(lossy.find("[data-test='sf-lossy']").text()).toBe(LOSSY_NOTE)
		const u16 = render(textResult({ content_encoding: "utf-16" }))
		expect(u16.find("[data-test='sf-encoding']").text()).toBe("UTF-16")
	})

	it("an empty file says so, with no box and no Copy", () => {
		const w = render(textResult({ content: "", bytes_read: 0 }))
		expect(w.find("[data-test='sf-empty']").text()).toBe(EMPTY_FILE_TEXT)
		expect(w.find("[data-test='sf-content']").exists()).toBe(false)
		expect(w.find("[data-test='sf-copy']").exists()).toBe(false)
	})

	it("copy writes the whole content", async () => {
		const big = "z".repeat(300 * 1024)
		const w = render(textResult({ content: big }))
		await w.find("[data-test='sf-copy']").trigger("click")
		await flushPromises()
		expect(clipboard.writeClipboard).toHaveBeenCalledWith(big)
		expect(w.find("[data-test='sf-copied']").exists()).toBe(true)
	})

	it("a size Shuffle recorded wrong names both figures", () => {
		const w = render(textResult({ size: 10, bytes_read: 21, size_mismatch: true }))
		expect(w.find("[data-test='sf-size-mismatch']").text()).toBe("Shuffle's record says 10 bytes; CoPilot read 21 bytes")
	})
})

describe("shuffleFileResult: not text, not found, not active (SB-26D)", () => {
	it("not text: the heading, the reason, the size, a copyable SHA-256 and that it differs from Shuffle's record", async () => {
		const w = render(binaryResult())
		expect(w.find("[data-test='sf-content']").exists()).toBe(false)
		// the server's reason already says "Not readable as text": the heading is "Content", never the same words twice
		expect(w.find("[data-test='sf-binary-heading']").text()).toBe(CONTENT_LABEL)
		expect(w.text().split("Not readable as text").length - 1).toBe(1)
		expect(w.find("[data-test='sf-binary-reason']").text()).toBe(FILE_BINARY_NOTE)
		expect(w.find("[data-test='sf-binary-size']").text()).toBe("Size 4,096 bytes")
		expect(w.find("[data-test='sf-sha256']").text()).toContain("b".repeat(64))
		expect(w.find("[data-test='sf-matches']").text()).toBe("SHA-256 differs from Shuffle's record")
		await w.find("[data-test='sf-copy-sha256']").trigger("click")
		await flushPromises()
		expect(clipboard.writeClipboard).toHaveBeenCalledWith("b".repeat(64))
	})

	it("a partial hash: why there is no SHA-256, and no match either way", () => {
		const w = render(binaryResult({ sha256: null, hash_complete: false, sha256_matches: null, hash_skipped_reason: FILE_HASH_SKIPPED }))
		expect(w.find("[data-test='sf-sha256']").exists()).toBe(false)
		expect(w.find("[data-test='sf-hash-skipped']").text()).toBe(FILE_HASH_SKIPPED)
		expect(w.find("[data-test='sf-matches']").exists()).toBe(false)
	})

	it("found: false reads 'No such file', with its id only", () => {
		const w = render(notFoundResult(), "empty")
		expect(w.find("[data-test='sf-not-found']").text()).toBe(NO_SUCH_FILE)
		expect(w.find("[data-test='sf-details']").text()).toContain(FILE_A)
		expect(w.find("[data-test='sf-text']").exists()).toBe(false)
		expect(w.find("[data-test='sf-binary']").exists()).toBe(false)
	})

	it("a file not active says why its content was not read", () => {
		const w = render(notActiveResult())
		expect(w.find("[data-test='sf-unread']").text()).toBe(FILE_NOT_ACTIVE)
		expect(w.find("[data-test='sf-status']").text()).toBe("Deleted")
	})

	it("a failed block shows nothing (ResultViewer says its error once)", () => {
		const w = render(textResult(), "error")
		expect(w.find("[data-test='sf-result']").exists()).toBe(false)
	})

	it("shuffle's SHA-256 is in the details whole", () => {
		const w = render(textResult())
		expect(w.find("[data-key='shuffle_sha256']").text()).toContain(SHA_A)
	})

	it("binds no raw HTML or Markdown and cuts nothing", () => {
		const src = readFileSync(join(__dirname, "../ShuffleFileResult.vue"), "utf8")
		expect(src).not.toMatch(/v-html|innerHTML|<Markdown|import Markdown/)
		expect(src).not.toMatch(/line-clamp|text-overflow/)
		expect(src).toMatch(/max-height: 60vh; \/\* rb-cap: scrolls inside \*\//)
	})
})

describe("shuffleFileResult: results Shuffle was never asked for, and partial reads (SB-26D review)", () => {
	it("a dry run's result (no `found`) shows nothing, never 'No such file'", () => {
		const w = render({ resolved_inputs: { file_id: FILE_A }, dry_run: true }, "ok")
		expect(w.find("[data-test='sf-result']").exists()).toBe(false)
		expect(w.text()).not.toContain(NO_SUCH_FILE)
	})

	it("a skipped block with no data shows nothing", () => {
		const w = render(null, "skipped")
		expect(w.find("[data-test='sf-result']").exists()).toBe(false)
	})

	it("a block on a dry run's failure path shows nothing", () => {
		const w = render({ dry_run: true, failure_path: true }, "skipped")
		expect(w.find("[data-test='sf-result']").exists()).toBe(false)
	})

	it("a binary file larger than CoPilot read: Shuffle's recorded size, never the bytes read as its size", () => {
		const w = render(
			binaryResult({ size: 104857600, bytes_read: 266240, sha256: null, hash_complete: false, sha256_matches: null, hash_skipped_reason: FILE_HASH_SKIPPED })
		)
		const size = w.find("[data-test='sf-binary-size']").text()
		expect(size).toBe("Size 104,857,600 bytes")
		expect(size).not.toContain("266,240")
		expect(w.find("[data-test='sf-binary-partial']").text()).toBe("CoPilot read only the first 266,240 bytes")
	})

	it("a partial read with no recorded size reads 'at least' the bytes read", () => {
		const w = render(binaryResult({ size: null, bytes_read: 266240, sha256: null, hash_complete: false, sha256_matches: null }))
		expect(w.find("[data-test='sf-binary-size']").text()).toBe("Size at least 266,240 bytes")
	})

	it("a text file also shows CoPilot's SHA-256, copyable, and the tag names the hash", async () => {
		const w = render(textResult())
		expect(w.find("[data-test='sf-matches']").text()).toBe(SHA_MATCHES_TEXT)
		expect(w.find("[data-test='sf-text-sha256']").text()).toContain(SHA_A)
		await w.find("[data-test='sf-copy-text-sha256']").trigger("click")
		await flushPromises()
		expect(clipboard.writeClipboard).toHaveBeenCalledWith(SHA_A)
	})
})
