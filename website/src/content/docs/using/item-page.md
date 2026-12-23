---
title: The item page
description: "What the item page shows for an item of Snipe-IT, Grocy, Spoolman or Kept: its picture, the label preview, the print controls and the details from the app."
---

Scanning a label or opening a search result shows the item page. From top to bottom on a phone:

1. **The title and the picture.** The picture comes from the app, through the hub: the hub fetches it with the app's own address and token and hands your browser a small copy, so the browser never talks to the app. An item without a picture, or one whose picture does not load, shows a dashed placeholder of the same size. When a picture was expected and did not come, one line says so; everything else still works.
2. **Preview** of the label.
3. **Print**: printer, layout, copies, **Print now** and **Add to print inbox**.
4. **Details from the app.** The fixed facts the integration reports for this item, for example for a Snipe-IT asset its tag, model, manufacturer, serial, category, status, location, company, supplier, purchase date and cost, and the audit dates. The line beside the heading says how fresh they are.

On a wide screen the preview and the details stand on the left and the print controls on the right. On a phone the details are always below the print controls, so they never push the buttons out of reach, also when the on-screen keyboard has taken most of the screen.

## What the details show

- **Fields the app has no value for are left out.** There is no row that says "None".
- **Labels, dates, amounts and numbers follow your language.** The names of the rows ("Serial", "Purchase cost", …) are translated by the hub's web UI.
- **Facts that belong together share a row.** The place and the default place read "Office · Desk 4 (default: Office)", the purchase date and cost "14 Mar 2025 · EUR 1,249.00" under **Purchased**, and an assignee "Sam Example (checked out 3 Nov 2026)". If only one of a pair exists, that one is shown with its own label.
- **Dates, amounts and numbers follow your language.** `2025-03-14` reads "14 Mar 2025" in English and "14.03.2025" in German; an amount with a currency reads "EUR 1,249.00" or "1.249,00 EUR". An amount without a currency is shown as a plain number.
- **A person is hidden unless an admin allows it.** A row that names a person, such as "Assigned to" in Snipe-IT, shows dots and a **Hidden** label with one sentence on where an admin can change it. The setting is **Show person names** in **Settings › Integrations** for that app. The day the asset was checked out belongs to the person and is hidden with the name. The status, such as "Deployed", is not personal and always shows. See [Snipe-IT](/integrations/snipe-it/).

## When the details do not load

If the app does not answer, the panel says that the details could not be loaded and offers **Try again**. Printing does not depend on the details and keeps working. An app that has no details for its items shows no panel.
