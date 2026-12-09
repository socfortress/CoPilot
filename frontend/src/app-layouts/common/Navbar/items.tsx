import type { MenuMixedOption } from "naive-ui/es/menu/src/interface"

import { useAuthStore } from "@/stores/auth"
import { renderIcon } from "@/utils"

import { detectionsItem } from "./items/detections"
import { getEndpointsItem } from "./items/endpoints"
import { exposureItem } from "./items/exposure"
import { routerLinkItem } from "./items/helpers"
import { incidentsItem } from "./items/incidents"
import { investigateItem } from "./items/investigate"
import { getPlatformItem } from "./items/platform"
import { reportsItem } from "./items/reports"
import { getRespondItem } from "./items/respond"

const OverviewIcon = "carbon:dashboard"
const CustomersIcon = "carbon:user-multiple"
const AiAnalystIcon = "carbon:machine-learning-model"
const SocManagementIcon = "carbon:dashboard-reference"

/**
 * The sidebar, ordered the way SOC work happens: triage, investigate, respond,
 * tune detections, reduce exposure, then administer (#1152).
 *
 * Every leaf's key is its route name. Navbar.vue highlights the current page by
 * route name, so renaming or moving an item never breaks that as long as the
 * key stays the route name. The two keys that aren't route names open a panel
 * instead of a page (see Navbar.vue's handleMenuSelect).
 */
export default function getItems(): MenuMixedOption[] {
	// Read inside the Navbar's computed, so the menu follows the signed-in
	// user's role without a reload.
	const authStore = useAuthStore()

	return [
		{
			...routerLinkItem("Overview", "Overview"),
			icon: renderIcon(OverviewIcon)
		},
		{
			...routerLinkItem("SOC Management", "SocManagement"),
			icon: renderIcon(SocManagementIcon)
		},
		{
			...routerLinkItem("AI Analyst", "AiAnalyst"),
			icon: renderIcon(AiAnalystIcon)
		},
		incidentsItem,
		investigateItem,
		getRespondItem(authStore.canRespond),
		detectionsItem,
		exposureItem,
		getEndpointsItem(authStore.canRespond, authStore.isAdmin),
		{
			...routerLinkItem("Customers", "Customers"),
			icon: renderIcon(CustomersIcon)
		},
		reportsItem,
		getPlatformItem(authStore.isAdmin)
	]
}
