// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5a-1 — Settings › Integrations › Kept › Label webhook: not set up, enabled and healthy, secret rotated (previous secret still valid).

import { P5CSS, kept, tabContent, views } from "../p5alib.mjs";

export default {
  file: "p5a-01-kept-webhook-tab",
  title: "P5a-1 Settings: Kept label webhook",
  views: ["none", "ok", "rotated", "german"],
  viewSpecs: [{ id: "none" }, { id: "ok" }, { id: "rotated" }, { id: "german" }],
  css: P5CSS,
  body: () =>
    kept(
      views(
        { none: tabContent("none"), ok: tabContent("ok"), rotated: tabContent("rot"), german: tabContent("ok", "de") },
        {
          none: [
            "State 1, not set up. The tab sits next to Connection (address <code>/settings/integrations/kept/webhook</code>, tab id <code>webhook</code>). The switch is off and cannot be switched on: enabling needs a secret (<code>422 secret_required</code>), and the line under the title says so instead of leaving a dead control. The address is already shown and can be copied; the secret block has one action, “Generate and set secret”.",
            "The secret is made in the browser and shown once in a dialog (P5a-2). The reminders sit in their own box on the page, not in a tooltip: leave Header name empty, allow private addresses in Kept, keep both clocks right. They are the three things that fail first in practice.",
            "The receiver works without the P4 Kept connection, so the page says so here (the head shows “Not set up” for the connection). The default decision starts as “Print in the inbox” (nothing prints until someone writes a rule), and there are no preset rules (B15): the rules panel shows three example rules as text. Open point: should each example get an “Add this rule” button that opens the editor filled in? Not in the spec; not drawn.",
          ],
          ok: [
            "State 2, enabled and healthy. The first panel shows the switch with its state in words and two facts: when the last label arrived and what happened to it, and the result of the last Test webhook (the answer Kept saw; a test never prints). A refused call is not hidden: it is listed below with a reason in words, and an admin finds the exact reason code in the webhook log.",
            "The secret block shows only the fingerprint (first 8 hex characters of a hash, not a credential) and when it was set. Rotate and Remove are the only actions; Remove also switches the webhook off, and would ask first (confirmation not drawn). The default decision has no copies field: copies come from Kept, and the field is a read-only box saying so, the same box the rule editor shows (P5a-3).",
            "Below the default: a read-only summary of the four Kept rules and the last five calls, built from P3-8 and P3-9. Phone: panels stack, the URL wraps and the Copy button drops below it, rule and call rows wrap.",
          ],
          rotated: [
            "State 3, secret rotated, previous secret still valid. The secret block gains a box with the previous fingerprint, the minutes left of the 60-minute overlap as a number, the clock time it ends and a bar. The bar is a second cue only; the minutes and the time are in words. “Remove previous now” ends the overlap at once.",
            "The box says what to do in order: change the secret in Kept, press Test webhook there, remove the previous secret. The countdown is a snapshot here (29 min left at 15:12); the real page recomputes it on load and re-reads it every minute. After the end time the box disappears, and the server refuses the old secret from that second.",
          ],
          german: ["German view for text length: the longer words wrap inside the panels, the setup box and the call rows. Same page as “ok”."],
        },
      ),
      [],
    ),
};
