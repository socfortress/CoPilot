import type { MenuMixedOption } from "naive-ui/es/menu/src/interface"

import { parentMenuItem, routerLinkItem } from "./helpers"

const EndpointsIcon = "carbon:network-3"

// Only the fleet itself. Detection content moved to Detections, response
// actions to Respond, and vulnerabilities / SCA to Exposure (#1152).
// Sysmon Config deploys to endpoints: admins and responders only (#1219), like the page. The
// criticality rules are one list for every customer, so they are an admin's (#1434).
export function getEndpointsItem(canRespond: boolean, isAdmin: boolean): MenuMixedOption {
	return parentMenuItem("Endpoints", "Endpoints", EndpointsIcon, [
		routerLinkItem("Agents", "Agents"),
		routerLinkItem("Agent Groups", "Groups"),
		...(isAdmin ? [routerLinkItem("Criticality Rules", "CriticalityRules")] : []),
		...(canRespond ? [routerLinkItem("Sysmon Config", "SysmonConfig")] : [])
	])
}
