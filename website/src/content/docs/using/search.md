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
| Too slow | The app did not answer in time. Hits it had already delivered are shown. |
| Error | The app answered something the hub could not use. |

An app that is not set up has no group. A failed group can be retried on its own.

## "N+" and "Show all"

Most apps report how many items match. Kept does not count, so its group shows the number with a plus, for example "6+": there are at least that many. A search that Kept could not finish in time also shows the plus.

"Show all" opens the app's own list with the same text. It pages through every match, so nothing is cut silently. The item shown on top is listed there too, so the list can hold one more than the number in the group. The list also takes an empty text and then shows all items, newest first.

The text you search for is never written to the hub's logs.
