// Copy text to the clipboard and say whether it worked. @vueuse/core's copy() never throws: a refused
// Clipboard API write falls back to execCommand without checking its answer, so a failure read as success.
// Here the Clipboard API is tried first, then a legacy copy whose execCommand answer is checked.

function legacyCopy(text: string): boolean {
	if (typeof document === "undefined" || typeof document.execCommand !== "function") return false
	const area = document.createElement("textarea")
	area.value = text
	area.setAttribute("readonly", "")
	area.style.position = "fixed"
	area.style.top = "0"
	area.style.left = "0"
	area.style.opacity = "0"
	const active = document.activeElement as HTMLElement | null
	document.body.appendChild(area)
	try {
		area.select()
		return document.execCommand("copy") === true
	} catch {
		return false
	} finally {
		area.remove()
		active?.focus?.({ preventScroll: true })
	}
}

/** True when the text reached the clipboard. */
export async function writeClipboard(text: string): Promise<boolean> {
	try {
		if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
			await navigator.clipboard.writeText(text)
			return true
		}
	} catch {
		// refused (insecure origin, no permission): try the legacy copy
	}
	return legacyCopy(text)
}
