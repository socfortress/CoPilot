// The builder's view in the URL (SOAR_BUILDER_DESIGN.md section 2.6): `?view=apps` shows the Apps page on
// the same route, `app` and `action` name what it shows; `?view=approvals` the approvals queue (D38). Every view comes from the query, so a reload, a
// deep link, Back and Forward always show the same thing.
//
// Entering the Apps page from the Editor pushes one history entry (Back returns to the Editor with its
// canvas: leaving the route would drop it); every other change replaces the current one. Leaving the Apps
// page for the Editor (the Editor button, an add, a launch) goes back over that pushed entry rather than
// replacing it, so history never holds two Editor entries in a row (a Back that seemed to do nothing). The
// app and action shown are remembered, so Apps reopens on them. The query only ever chooses what to show:
// nothing is added to a playbook from it.
import type { LocationQuery, LocationQueryRaw, LocationQueryValue } from "vue-router"
import { computed, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

export type BuilderView = "editor" | "apps" | "approvals"

export interface AppsQueryState {
	view: BuilderView
	app: string | null
	action: string | null
}

/** A query value the page reads: a string (or an array's first string) of 1 to 300 characters. */
function queryValue(v: LocationQueryValue | LocationQueryValue[] | undefined): string | null {
	const s = Array.isArray(v) ? v.find(x => typeof x === "string") : v
	return typeof s === "string" && s.length >= 1 && s.length <= 300 ? s : null
}

/** D38: `apps` and `approvals` are views of their own; anything else is the Editor. */
function viewOf(v: string | null): BuilderView {
	return v === "apps" || v === "approvals" ? v : "editor"
}

export function readAppsQuery(query: LocationQuery): AppsQueryState {
	return {
		view: viewOf(queryValue(query.view)),
		app: queryValue(query.app),
		action: queryValue(query.action)
	}
}

/** The query with `patch` applied: other keys (the alert) kept, a null key removed, the Editor's view left out. */
export function withAppsQuery(query: LocationQuery, patch: Partial<AppsQueryState>): LocationQueryRaw {
	const next: LocationQueryRaw = { ...query }
	for (const [key, value] of Object.entries(patch) as [keyof AppsQueryState, string | null | undefined][]) {
		if (value === undefined) continue
		if (value === null || (key === "view" && value === "editor")) delete next[key]
		else next[key] = value
	}
	return next
}

function sameQuery(a: LocationQueryRaw, b: LocationQuery): boolean {
	const ka = Object.keys(a).filter(k => a[k] !== undefined)
	const kb = Object.keys(b)
	if (ka.length !== kb.length) return false
	return ka.every(k => JSON.stringify(a[k]) === JSON.stringify(b[k]))
}

/** The history state key marking the entry enterApps pushed (kept by vue-router's replace on the web). */
export const APPS_HISTORY_MARK = "rbApps"

function markedInBrowserHistory(): boolean {
	if (typeof window === "undefined") return false
	const s = window.history?.state as Record<string, unknown> | null | undefined
	return !!s && s[APPS_HISTORY_MARK] === 1
}

export function useAppsRoute() {
	const route = useRoute()
	const router = useRouter()
	const state = computed(() => readAppsQuery(route.query))
	/** Whether the current Apps entry is the one this builder pushed (memory history keeps no state). */
	let pushedHere = false
	/** The app and action the Apps page last showed: entering it again reopens on them. */
	let lastShown: { app: string | null; action: string | null } = { app: null, action: null }

	watch(
		() => state.value,
		(now, before) => {
			if (before?.view === "apps") lastShown = { app: before.app, action: before.action }
			// the pushed entry stays ours through Apps and Approvals: only back on the Editor is it gone
			if (now.view === "editor") pushedHere = false
		}
	)

	function go(patch: Partial<AppsQueryState>, push = false) {
		const query = withAppsQuery(route.query, patch)
		if (sameQuery(query, route.query)) return
		if (push) router.push({ query, state: { [APPS_HISTORY_MARK]: 1 } })
		else router.replace({ query })
	}

	function enterApps() {
		if (state.value.view === "apps") return
		const app = state.value.app ?? lastShown.app
		const action = state.value.app ? state.value.action : lastShown.action
		// from the Editor one pushed entry (Back returns to it); from Approvals a replace (that entry is already there)
		if (state.value.view === "editor") {
			pushedHere = true
			go({ view: "apps", app, action }, true)
		} else {
			go({ view: "apps", app, action })
		}
	}

	/** D38: the approvals queue, written with replace (a deep link to it stays one entry). */
	function enterApprovals() {
		if (state.value.view === "approvals") return
		go({ view: "approvals" })
	}

	function showEditor() {
		if (state.value.view === "editor") return
		if (pushedHere || markedInBrowserHistory()) {
			// the entry before this one is the Editor this page was entered from: go back to it
			lastShown = { app: state.value.app, action: state.value.action }
			pushedHere = false
			router.back()
			return
		}
		go({ view: "editor" })
	}

	return {
		state,
		/** The Apps page, from the Editor: one history entry, so Back returns to the Editor. */
		enterApps,
		/** D38: the approvals queue (`?view=approvals`), replacing the current entry. */
		enterApprovals,
		/** Opens an app (null: the app grid); its action is cleared. */
		setApp: (id: string | null) => go({ view: "apps", app: id, action: null }),
		/** Opens an action's documentation (null: none). */
		setAction: (ref: string | null) => go({ view: "apps", action: ref }),
		/**
		 * Back to the Editor: over the entry enterApps pushed when there is one, else by replacing this one
		 * (a deep link). The app and action are remembered (or stay in the query), so Apps reopens on the same doc.
		 */
		showEditor
	}
}

export type AppsRouteHandle = ReturnType<typeof useAppsRoute>
