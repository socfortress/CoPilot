/**
 * D36: R20's 409 in_use inside a dialog: the server's message, every parent whole and as text (never markup),
 * whom to ask, the hidden count, and that nothing was deleted.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import InUseNotice from "../InUseNotice.vue"

const LONG = `Nightly ${"enrichment ".repeat(30)}end`

describe("inUseNotice", () => {
	it("renders the message verbatim and each parent whole, as text", () => {
		const w = mount(InUseNotice, {
			props: {
				message: "This playbook is used as a sub-playbook by 3 saved playbooks.",
				parents: [
					{ id: "1", name: "<b>x</b>", created_by: "alice", can_edit: false },
					{ id: "2", name: LONG, created_by: "ana", can_edit: true }
				],
				hidden: 1
			}
		})
		expect(w.find(".rb-inuse-message").text()).toBe("This playbook is used as a sub-playbook by 3 saved playbooks.")
		const names = w.findAll(".rb-inuse-name")
		expect(names[0].text()).toBe("<b>x</b>")
		expect(names[0].find("b").exists()).toBe(false)
		expect(names[1].text()).toBe(LONG.trim())
		expect(w.text()).toContain("created by alice")
		expect(w.text()).toContain("Ask alice or an admin")
		expect(w.text()).toContain("You can edit it")
		expect(w.find(".rb-inuse-hidden").text()).toBe("1 more in customers you can't see")
		expect(w.find('[data-testid="rb-in-use-note"]').text()).toBe("Nothing was deleted.")
		expect(w.html()).not.toMatch(/ellipsis|line-clamp/)
	})

	it("marks hidden characters in a parent's name", () => {
		const w = mount(InUseNotice, { props: { message: "m", parents: [{ id: "1", name: "a‮b", created_by: null, can_edit: false }], hidden: 0 } })
		expect(w.find(".rb-inuse-name").text()).toBe("a⟨U+202E⟩b")
		expect(w.text()).toContain("Ask its creator or an admin")
		expect(w.find(".rb-inuse-hidden").exists()).toBe(false)
	})

	it("a refused move says nothing was saved, which customer it keeps, and the ways forward", () => {
		const w = mount(InUseNotice, { props: { message: "m", parents: [], hidden: 0, action: "move", storedScope: "acme" } })
		const note = w.find('[data-testid="rb-in-use-note"]').text()
		expect(note).toContain("Nothing was saved: the playbook keeps customer acme.")
		expect(note).toContain("Set the customer back in Settings")
		expect(note).toContain("Save as copy")
	})
})
