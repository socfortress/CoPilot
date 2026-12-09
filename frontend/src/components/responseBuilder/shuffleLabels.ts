// SH2 polish: the names behind a Shuffle block's ids, so a block card reads "OpenCTI" and the credential's label
// instead of two raw ids. Filled when the Shuffle catalogue is read (catalog.ts); a playbook reopened before the
// catalogue loads, or naming an app the customer no longer has, keeps showing the ids. Imports only the leaf
// shuffleCategories.ts: blockView.ts and catalog.ts both read it.
//
// RB-31: the names are one customer's (the customer whose Shuffle catalogue named them, `labelsFor`) and are read only
// while the builder lists that customer's Shuffle (the scope useCatalog registers): another customer's (or, after a
// logout, another user's) credential label never shows in place of an id. Naming them for another customer forgets the
// previous one's first; a logout, a user change and an unavailable or shared Shuffle forget them too (useCatalog).
import { anyToolCategory, parseCategoryRef, parseLabelRef } from "./shuffleCategories"

const appNames = new Map<string, string>()
const credentialLabels = new Map<string, string>()
const workflowNames = new Map<string, string>()
/** The customer whose Shuffle named what the maps hold; null when they hold nothing. */
let labelsFor: string | null = null
/** The customer whose Shuffle the builder lists now (useCatalog's); none registered reads unscoped (pure tests). */
let scope: (() => string | null) | null = null

/** RB-31: tells the labels which customer the builder lists now (useCatalog registers its Shuffle customer). */
export function setShuffleLabelScope(fn: (() => string | null) | null): void {
	scope = fn
}

/** The maps hold one customer's names and that customer is the one listed now (or no scope is registered). */
function readable(): boolean {
	return labelsFor !== null && (!scope || scope() === labelsFor)
}

/** The maps are about to hold this customer's names: another customer's are forgotten first. */
function ownedBy(customer: string): void {
	if (labelsFor === customer) return
	appNames.clear()
	credentialLabels.clear()
	workflowNames.clear()
	labelsFor = customer
}

/** Remember the display names of one of `customer`'s Shuffle apps and its saved credentials. */
export function rememberShuffleLabels(
	customer: string,
	appId: string,
	appName: string,
	credentials: readonly { id: string; label: string }[]
): void {
	ownedBy(customer)
	if (appId && appName) appNames.set(appId, appName)
	for (const c of credentials) {
		if (c.id && c.label && c.label !== c.id) credentialLabels.set(c.id, c.label)
	}
}

/** SB-6: remember a Shuffle workflow's name (read with `customer`'s workflows), for a "Recent runs" block's card. */
export function rememberShuffleWorkflowName(customer: string, workflowId: string, name: string): void {
	ownedBy(customer)
	if (workflowId && name.trim() && name !== workflowId) workflowNames.set(workflowId, name)
}

/**
 * SB-6: the name of the workflow a "Recent runs" block's `workflow_id` holds; null when unknown (the workflows not
 * read yet, or not the customer's). Kept apart from `shuffleValueLabel`, so the read / write / change workflow
 * blocks' auto names and summaries never move.
 */
export function shuffleWorkflowName(workflowId: string): string | null {
	return readable() ? (workflowNames.get(workflowId) ?? null) : null
}

/**
 * SH5/SH6: a Shuffle block's `app_id` (or a workflow block's `workflow_id`) may name the app by its name,
 * `name:<App name>`, which the backend resolves in the run customer's Shuffle at validate and launch, so a template
 * stays portable across customers. The builder never rewrites it to an id.
 */
export const SHUFFLE_NAME_REF = "name:"

/** The app (or workflow) name a `name:<App>` value names; null for anything else (a real id, a blank name). */
export function shuffleNameRef(value: unknown): string | null {
	if (typeof value !== "string" || !value.startsWith(SHUFFLE_NAME_REF)) return null
	const name = value.substring(SHUFFLE_NAME_REF.length) // rb-allow-slice: strips the name: prefix, never shown cut
	return name.trim() ? name : null
}

/** How a `name:<App>` value reads on the card and in Configure. */
export function matchedAtLaunchText(name: string): string {
	return `${name} (matched in the customer's Shuffle at launch)`
}

/** The text of SH5's `shuffle_app_missing` issue, said in Configure once the catalogue shows the app isn't there. */
export function shuffleAppMissingText(name: string): string {
	return `This customer's Shuffle has no ${name} app`
}

/** The name to show for a Shuffle block's `app_id` / `credential_id` literal; null when unknown. */
export function shuffleValueLabel(inputName: string, value: string): string | null {
	// SH10: an "any tool" block names the category's chosen tool and the action by its label, both matched at launch
	if (inputName === "app_id") {
		const key = parseCategoryRef(value)?.key
		const display = key ? anyToolCategory(key)?.display : null
		if (display) return `Any ${display} (this customer's chosen tool, matched at launch)`
	}
	if (inputName === "action") {
		const label = parseLabelRef(value)
		if (label) return `${label.label} (the chosen tool's action with this label, matched at launch)`
	}
	if (inputName === "app_id" || inputName === "workflow_id") {
		const ref = shuffleNameRef(value)
		if (ref) return matchedAtLaunchText(ref)
	}
	// RB-31: an app's name and a credential's label only for the customer listed now
	if (inputName === "app_id") return readable() ? (appNames.get(value) ?? null) : null
	if (inputName === "credential_id") return readable() ? (credentialLabels.get(value) ?? null) : null
	return null
}

/** RB-31: forgets `customer`'s names (its Shuffle is unavailable now, or shared with another customer). */
export function forgetShuffleLabels(customer: string): void {
	if (labelsFor === customer) clearShuffleLabels()
}

/** Forgets every name and label (a logout, a user change, tests). */
export function clearShuffleLabels(): void {
	appNames.clear()
	credentialLabels.clear()
	workflowNames.clear()
	labelsFor = null
}
