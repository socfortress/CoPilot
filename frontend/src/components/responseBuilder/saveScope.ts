// D36: who a Save is for. Since R20 only an admin may create, change or re-scope a SHARED playbook (customer_code
// null): the server refuses anyone else with a 403. So the builder never defaults a non-admin to Shared, never
// offers them Shared, and turns their Save on a shared (or someone else's) playbook into "Save as copy". The server
// stays the authority; these rules only keep the UI from proposing what it would refuse. Pure.

export interface ScopeOption {
	label: string
	value: string
}

/** "" in a scope select = Shared (all customers), the value an admin picks to send customer_code null. */
export const SHARED_SCOPE = ""
export const SHARED_SCOPE_LABEL = "Shared (all customers)"

/**
 * The scope the Save-as modal opens on. A scope already chosen wins. An admin copying a loaded playbook keeps its
 * scope (null = Shared stays Shared for them), and an admin's explicit Shared pick ("") is Shared. Otherwise the customer in context (the alert's or the launch
 * customer), else the global customer filter's one customer, else null: for a non-admin null means "pick a
 * customer", never Shared.
 */
export function initialSaveScope(opts: {
	current: string | null
	isAdmin: boolean
	loadedSaved: boolean
	context: string | null
	globalCodes: readonly string[]
}): string | null {
	// An admin's explicit Shared pick (SHARED_SCOPE, "") stays Shared; for anyone else "" means nothing picked.
	if (opts.isAdmin && opts.current !== null && !opts.current.trim()) return null
	const current = (opts.current ?? "").trim()
	if (current) return current
	if (opts.isAdmin && opts.loadedSaved) return null
	const context = (opts.context ?? "").trim()
	if (context) return context
	const codes = opts.globalCodes.filter(c => typeof c === "string" && c.trim())
	return codes.length === 1 ? codes[0].trim() : null
}

/**
 * The scope select's options: Shared first for an admin only, then the caller's customers (as GET /customers
 * answered them), then any code in play that list lacks (the loaded playbook's, the context's), labelled by the
 * code itself. Each code once.
 */
export function scopeOptions(opts: {
	isAdmin: boolean
	customers: readonly ScopeOption[]
	extraCodes: readonly (string | null | undefined)[]
}): ScopeOption[] {
	const out: ScopeOption[] = opts.isAdmin ? [{ label: SHARED_SCOPE_LABEL, value: SHARED_SCOPE }] : []
	const seen = new Set<string>()
	for (const c of opts.customers) {
		if (!c.value || seen.has(c.value)) continue
		seen.add(c.value)
		out.push({ label: c.label || c.value, value: c.value })
	}
	for (const raw of opts.extraCodes) {
		const code = (raw ?? "").trim()
		if (!code || seen.has(code)) continue
		seen.add(code)
		out.push({ label: code, value: code })
	}
	return out
}

/**
 * Whether Save may update the loaded playbook in place (PUT). An admin may update any saved playbook; anyone else
 * only their own, and never a shared one (R20's SHARED_EDIT_ADMIN_ONLY). New, a template or a reopened run: never.
 */
export function canUpdateInPlace(opts: {
	isSaved: boolean
	isAdmin: boolean
	user: string | null | undefined
	createdBy: string | null | undefined
	storedScope: string | null | undefined
}): boolean {
	if (!opts.isSaved) return false
	if (opts.isAdmin) return true
	const scope = (opts.storedScope ?? "").trim()
	return !!opts.user && !!opts.createdBy && opts.createdBy === opts.user && !!scope
}

/**
 * Whether the caller may delete a saved playbook: its creator or an admin (the server's `_can_modify`, which also
 * covers a shared playbook its creator made). The server stays the authority.
 */
export function canDeletePlaybook(opts: { isAdmin: boolean; user: string | null | undefined; createdBy: string | null | undefined }): boolean {
	if (opts.isAdmin) return true
	return !!opts.user && !!opts.createdBy && opts.createdBy === opts.user
}
