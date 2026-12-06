/** An alert's asset shows its agent's ids only when one of the customer's agents was matched to it. */
import type { Asset } from "@/types/assets"
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import Chip from "@/components/common/Chip.vue"
import AlertAssets from "../AlertAssets.vue"

function asset(id: number, over: Partial<Asset>): Asset {
	return {
		id,
		asset_name: "dc01",
		agent_id: null,
		velociraptor_id: null,
		customer_code: "ACME",
		index_id: "evt-1",
		index_name: "wazuh-acme_0",
		alert_linked: 42,
		alert_context_id: 7,
		...over
	}
}

describe("alertAssets", () => {
	it("names the matched agent, and nothing for an asset without one", () => {
		const assets = [asset(1, { agent_id: "001", velociraptor_id: "C.0011223344556677" }), asset(2, {})]
		const wrapper = mount(AlertAssets, { props: { alert: { assets } as never } })

		expect(wrapper.findAllComponents(Chip).map(chip => chip.props("value"))).toEqual(["001", "C.0011223344556677"])
		const cards = wrapper.findAll(".card-entity")
		expect(cards.map(card => card.find(".content-box").exists())).toEqual([true, false])
		expect(cards[1].text()).toContain("#2 - dc01")
	})
})
