// Icon names the Response Builder renders. A few names the backend sends (and the builder used) are
// not in the Carbon set, so Iconify answers "not found" and the icon is blank with a console error.

// interim: until D03 fixes the backend icon names, the frontend maps them here.
export const RB_ICON_RENAMES: Record<string, string> = {
	"carbon:virus-scan": "carbon:scan-alt",
	"carbon:bug": "carbon:debug",
	"carbon:compliance": "carbon:rule",
	"carbon:dry-weather": "carbon:play-outline"
}

export const RB_FALLBACK_ICON = "carbon:function"

/** The icon to render for a name: a known-broken name is replaced, an empty one falls back. */
export function rbIcon(name?: string | null): string {
	const n = (name || "").trim()
	if (!n) return RB_FALLBACK_ICON
	return Object.hasOwn(RB_ICON_RENAMES, n) ? RB_ICON_RENAMES[n] : n
}
