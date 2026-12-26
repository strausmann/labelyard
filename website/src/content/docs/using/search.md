---
title: Search
description: One search across Snipe-IT, Grocy, Spoolman and Kept, what partial results mean and what "Show all" does.
---

The search field asks every connected app at once: Snipe-IT, Grocy, Spoolman and Kept. The answer has one group per app, each with its first few hits and the number of matches the app reports. Type at least two characters.

## Exact ids come first

When your text is an id of one app, that item is shown on top and is left out of its group. Ids are an asset tag, a numeric ID (`12` or `#12`), a label link and a location such as `loc:12`. If two apps recognise the same text, both items are shown. If the item does not exist, nothing is shown on top and the group lists its ordinary matches.

An ordinary word is not an id. A word such as `garage` is a valid Kept short ID by its letters, and a word such as `laptop` is a valid Snipe-IT asset tag by its characters. The hub only treats them as ids when the item exists. A Kept code typed with a hyphen (`7KQ-4MZ`) is one too; words such as `hot-dog` are not.

## Partial results

An app that is slow, unreachable or broken does not stop the search. Its group says what happened, and the other groups still answer:

| Status | Meaning |
|---|---|
| Unreachable | The hub could not connect to the app. |
| Too slow | The app did not answer in time. Hits it had already delivered are shown and marked as partial. |
| Error | The app answered something the hub could not use. |

An app that is not set up has no group. A failed group can be retried on its own: **Search \<app\> again** asks only that app and puts its answer into the list, the other groups stay as they are.

## "N+" and "Show all"

Most apps report how many items match. Kept does not count, so its group shows the number with a plus, for example "6+": there are at least that many. A search that Kept could not finish in time also shows the plus.

"Show all" opens the app's page with your text in **Filter this list**. The list loads 50 matches at a time and **Show more** brings the next ones, up to the last. The item shown on top is listed there too, so the list can hold one more than the number in the group; the page says so. For Kept the count keeps its plus while there is more to load. The list also takes an empty text and then lists what the app has: Grocy by name, Snipe-IT locations first and then the newest assets, Spoolman the newest spools, Kept the newest things.

The text you search for is never written to the hub's logs.

## In the top bar and on the phone

The search across integrations lives in a dialog with its own field and a **Close** button. On a desktop, type in the field in the top bar: its first suggestion is **Search all integrations for …**, and **Enter** (or a click) opens the dialog with your text. Printers, jobs and a direct lookup of an ID are listed in the top bar as before. On a phone the magnifier opens the dialog; it fills the screen height, and the field, the first hits and **Close** stay in view when the keyboard is open. The rest scrolls inside the dialog.

- **Keyboard:** for a name the first hit is active, ahead of any printer or job the top bar also found; for an ID its direct lookup comes first. **Arrow up** and **down** move over the hits, **Enter** opens the active one, **Escape** closes the dialog. **Enter** on a plain name opens the first hit; if the answer is not there yet, it opens the first hit as soon as it arrives.
- **Counts:** the line under the field says what was found, for example "7 results in 5 integrations" or "1 exact match · 3 more results". An app that did not answer is not counted as answered: "5 results in 4 of 5 integrations". The partial hits of a slow app are counted, as a lower bound with a plus. A count with a plus is a lower bound.
- **Exact match:** an item named by an ID is listed first, with the app it comes from, and not again in its group. Two exact matches are both listed.
- **An app that did not answer** gets a calm notice with **Search \<app\> again** (it says "Still no answer" if the second try fails too; the button and **Show all** wait while the list on screen belongs to older text), and its group says "Not searched this time. This is not “no results”." If no app answered, the box says so and offers **Open Settings › Integrations**.
- **Show all N** opens that app's page with your text in **Filter this list** and goes to the list. On a desktop the cursor is in the filter; on a phone no keyboard opens by itself. Kept shows "Show all 6+". The filter is kept in the page address, so coming back from an item shows the same list.
- **Collecting:** every hit has **Add to print inbox**, as on the app page.
- Names are searched in every app that can list its items. For an ID, and for apps that cannot list items, the box also offers a direct lookup; a text without spaces that contains a digit is treated as a possible ID.

## Search in one app

Every app page (Snipe-IT, Grocy, Spoolman, Kept) has one field, **Search or enter an ID**. Type a name and the hits appear as you type, about 0.3 seconds after your last key and from two characters on. Type an ID and **Enter** opens that item directly, without a list.

The field takes as an ID: a printed label link, a location such as `loc:12`, a number (`12` or `#12`), an asset tag such as `AT-0042` or `ASN00107`, and a Kept short ID such as `7KQ-4MZ`. Everything else is searched. If a name happens to look like an ID, search it from the global field above, which also lists the matches.

Each hit shows its picture, its name, what kind of item it is and what helps you recognise it: tag, model and serial number, then the state and the place. A hit without a picture shows a quiet placeholder. What the app does not send is not shown. A hit never names a person. The person-names switch in the app's settings changes only the item page, and whether the Snipe-IT search looks at who has an asset.

- **Many matches:** the field shows the first 50 hits. It says so, and **Show all … in the list below** puts your text into **Filter this list**, which pages through every match.
- **Keyboard:** the first hit is active. **Arrow up** and **down** move, **Enter** opens the active hit, **Escape** closes the list and a second **Escape** empties the field.
- **Open or collect:** a click on the row opens the item. **Add to print inbox** on the right puts the item into the [print inbox](/using/print-inbox/) without opening it.
- **Closing:** the list closes when you leave the field and comes back when you return. The **×** button in the field empties it and keeps the cursor there.
- **No results for “…”** is a normal answer and says so. If the app cannot be reached the page says that, without repeating your text, and **Search again** asks once more. If the app could not read every item of a very large collection, the page says so; enter the ID to open the one you miss.
- **On a phone** the field and the first hits stay in view with the on-screen keyboard open.
