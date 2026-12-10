/**
 * PB-4: the catalogue's OS default comes from the alert's endpoint, never from the Wazuh manager that received the
 * event (an asset with role "collector").
 */
import { describe, expect, it } from "vitest"
import { endpointHostOs } from "../alertAssets"

describe("endpointHostOs", () => {
	it("skips a collector asset and returns the endpoint's OS", () => {
		expect(
			endpointHostOs([
				{ hostname: "wazuh-manager", agent_id: "000", os: "Ubuntu 22.04", role: "collector" },
				{ hostname: "ws-01", agent_id: "012", os: "Microsoft Windows 10" }
			])
		).toBe("Microsoft Windows 10")
	})

	it("skips an asset without a known OS", () => {
		expect(endpointHostOs([{ hostname: "a", os: null }, { hostname: "b", os: "  " }, { hostname: "c", os: "Debian 12" }])).toBe("Debian 12")
	})

	it("is null when only collectors or unknown OS are left", () => {
		expect(endpointHostOs([{ hostname: "wazuh-manager", agent_id: "000", os: "Ubuntu 22.04", role: "collector" }])).toBeNull()
		expect(endpointHostOs([{ hostname: "a" }])).toBeNull()
		expect(endpointHostOs([])).toBeNull()
		expect(endpointHostOs(null)).toBeNull()
		expect(endpointHostOs(undefined)).toBeNull()
	})
})
