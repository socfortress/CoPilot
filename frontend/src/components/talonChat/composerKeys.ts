/**
 * The keys of the Talon chat's composers, v1's and v2's (#1442), as in most chat tools: Enter
 * sends, Shift+Enter writes a new line. Ctrl or ⌘ with Enter sends too, as in the Customer
 * Portal's chat; Alt with Enter is left to the browser.
 *
 * Enter never sends while an input method is composing: there it confirms the composed text
 * (Japanese, Chinese or Korean input, a dead key). Chrome, Edge and Firefox say so with
 * `isComposing`; Safari fires the keydown that confirms a composition after `compositionend`, with
 * `isComposing` false and `keyCode` 229, so that counts as composing too.
 *
 * A composer that gets a send key prevents its default whether or not it sends: Enter in an empty
 * composer, or while a reply streams, does nothing, and the text stays as it was.
 */

/** Whether this keydown sends the composer's message. */
export function sendsMessage(event: KeyboardEvent): boolean {
	if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return false
	return !event.shiftKey && !event.altKey
}

/** The hint beside the send button while a message can be sent. */
export const SEND_HINT = "Enter to send · Shift+Enter for a new line"
/** The hint while a reply streams: Enter waits for it, and the button stops it. */
export const SEND_HINT_STREAMING = "Enter sends once Talon has answered"
