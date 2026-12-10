// DE-5c: CoPilot's page footer ("Made with … Copyright", MainFooter.vue) sits below the page in the layout's own
// scroll area, right after #app-view. A builder sized to the window covered the canvas's bottom strip with it: a
// card's "View results" near the bottom edge was under the footer. The builder now subtracts the footer's measured
// height (and the toolbar's) from its own, so the canvas, its toolbar and the cards end above the footer at every
// width. It only reads the layout: the footer is never hidden (the theme store that would hide it is persisted, so
// it would stay hidden on every other page after a reload) and nothing outside the builder is edited.
import type { Ref } from "vue"
import { onBeforeUnmount, onMounted, ref } from "vue"

/** The layout's footer element (MainFooter.vue's root). */
export const APP_FOOTER_SELECTOR = "footer.footer"

/** The layout footer below the page holding `root`; null outside the vertical layout (no #app-main) or with the footer off. */
export function findAppFooter(root: Element | null | undefined): HTMLElement | null {
	return root?.closest("#app-main")?.querySelector<HTMLElement>(APP_FOOTER_SELECTOR) ?? null
}

/** The whole pixels a footer takes (rounded up, so a fractional height never leaves a sliver covered); 0 for none. */
export function footerHeight(el: { offsetHeight: number } | null | undefined): number {
	const h = el?.offsetHeight
	return typeof h === "number" && Number.isFinite(h) && h > 0 ? Math.ceil(h) : 0
}

/**
 * The footer's height in pixels, kept current: a ResizeObserver follows the footer itself (its text wraps on a narrow
 * window, and its font changes at 700px), and a MutationObserver on the footer's parent follows it being shown or
 * hidden (its v-if). 0 when there is no footer.
 */
export function useFooterSafeArea(rootRef: Ref<HTMLElement | null>): Ref<number> {
	const px = ref(0)
	let resize: ResizeObserver | null = null
	let mutation: MutationObserver | null = null
	let watched: HTMLElement | null = null

	function measure() {
		const footer = findAppFooter(rootRef.value)
		px.value = footerHeight(footer)
		if (resize && footer !== watched) {
			if (watched) resize.unobserve(watched)
			if (footer) resize.observe(footer)
		}
		watched = footer
	}

	onMounted(() => {
		if (typeof ResizeObserver !== "undefined") resize = new ResizeObserver(() => measure())
		const parent = rootRef.value?.closest("#app-view")?.parentElement ?? null
		if (parent && typeof MutationObserver !== "undefined") {
			mutation = new MutationObserver(() => measure())
			mutation.observe(parent, { childList: true })
		}
		measure()
	})
	onBeforeUnmount(() => {
		resize?.disconnect()
		mutation?.disconnect()
		resize = null
		mutation = null
		watched = null
	})
	return px
}
