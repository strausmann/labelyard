---
title: Snipe-IT
description: Print asset and location labels from Snipe-IT.
---

The Snipe-IT plugin looks up assets and locations in your Snipe-IT and prints their labels, with a QR code that leads back to the item.

## Setup

1. In Snipe-IT, create a personal API token for a user that may read assets and locations.
2. In Labelyard, open **Settings > Integrations > Snipe-IT**, enter the Snipe-IT address and the token, and test the connection. Or set `LABELYARD_SNIPEIT_URL` and `LABELYARD_SNIPEIT_API_KEY`.
3. Optional: enter the **Public web address** of Snipe-IT, the address people open, so the item page shows an "Open in Snipe-IT" link and printed codes lead there. See [Public web address](/integrations/#public-web-address).

## Printing

Scan or type one of these on the lookup page:

- an asset tag, for example `AT-0042`,
- a numeric asset ID, for example `42`. If another asset has the tag `42`, the tag wins; write `id:42` for the asset with that ID,
- a location with the `loc:` prefix: a numeric ID (`loc:17`) or a location code (`loc:SH-A01-D03`). The hub finds a code by name, ignoring case: the location is named like the code, or like the code followed by a dash (`-`, `–` or `—`) **with a space on both sides** and a title. For the code `SH`, the names `SH` and `SH - Shelf` match; `SH-A01 - D03` does not, because a dash without spaces belongs to a longer code. If two locations answer to the same code, the hub refuses the scan (HTTP 409, `app-lookup-ambiguous`) instead of picking one. The answer lists up to ten of them as `candidates` (`id` and `name`) and the number of matches as `total`; the scan page shows them. A code that matches more location names than the hub reads (at most 20 pages of the page size Snipe-IT allows: 2,000 names at the default of 100; for example a very short code) is refused with HTTP 422 `app-lookup-too-broad`; use a longer code. If your Snipe-IT limits the page size (`MAX_RESULTS`), the hub reads the code search in pages of that size; the limit stays 20 pages, so a smaller page size means fewer names. An answer that is cut short or has a row without a name is treated as a Snipe-IT failure, never as "no match",
- or a label link the hub printed earlier (`/asset/…`, `/loc/…`).

From a script, the same lookup in one step:

```bash
curl -X POST https://labelyard.example.com/api/v1/print \
  -H "X-Label-Hub-Key: lh_..." -H "Content-Type: application/json" \
  -d '{"content_type": "qr_two_lines", "lookup": {"app": "snipeit", "identifier": "42"}}'
```

## Search and list

Open the Snipe-IT list in Labelyard and type into the search box. The hub asks Snipe-IT for the matching **locations first, then the matching assets** (newest change first) and shows them as one list with one total. A word is matched by Snipe-IT's own search: an asset's name, tag, serial or model, a location's name. A blank search lists everything.

Each row shows the kind (asset or location), the name and the facts that tell items apart: for an asset its tag, model, serial, status and location, for a location its code, its parent and how many assets it holds, with the item's picture when Snipe-IT has one. No person (who an asset is checked out to) is part of a row.

The pictures are fetched by the hub with the same token. Snipe-IT writes a picture's address from its own public address, so the hub accepts an address under the Snipe-IT address you entered or under the **Public web address**, and nothing else; a picture on another host is not shown.

The token needs only read access: the hub sends nothing but `GET` requests to Snipe-IT.

From a script, `GET /api/v1/lookup/snipeit?q=…` lists or searches. See the [API reference](/developers/api/).

## Assets at a location

Scan a location label (a code such as `SH-A01`, or `loc:<id>`) and the page lists the **assets at that location**, with the location's **sub-locations** as links. The sub-locations of `SH-A01` are the locations whose names start with `SH-A01-` (`SH-A01-D03` is one, `SH-A010` is not); the hub finds at most 200 of them. Turn on **Include sub-locations** to add their assets to the list, each showing the child code as its location. The list shows at most 1000 assets per request; when a limit cuts it, the answer says so (`truncated`). The hub requests 200 assets per page; if your Snipe-IT clamps the page lower, the 1000 limit is reached later and the answer says `truncated`, nothing is skipped. A request makes at most 24 asset reads in all, and a sub-location that holds no assets is listed but not read; when the reads run out with sub-locations left, the answer says `truncated`. A code that cannot be a location code (a space, `%`, `/`) answers **422 `location_code_invalid`** without asking Snipe-IT; "not found" only comes from a search that was made. Print the picked assets from the list like any other list: the batch print takes the same ids.

### The location page

The page shows the location's code, its parent and how many assets it holds, a link into Snipe-IT, the assets with their tag, model and status, and the sub-locations as links. One bar above the list carries the selection: a box for **Select all** (it ticks the assets of the page you see, and shows a dash while only some are ticked), the count ("3 of 6 selected"), **Add to print inbox** and **Print 3 labels**. **Print a label for this location** prints the location's own label. No person is shown on a row.

- **Printing:** one line above the buttons says where the labels print: the printer, the loaded tape or roll, and the layout. **Change** opens the same printer and layout controls as an item page. It is one setting for **Print 3 labels** and **Print a label for this location**, it starts from the printer you chose last on an item page (else the first enabled one), and changing the page or the sub-locations switch leaves it as it is. When printing is not possible, the buttons are off and the line says why and what still works: a page printer prints onto sheets from the print inbox, so use **Add to print inbox**; a roll the hub cannot print on, no printer, or a read key are named the same way. The line follows the printer: when you enter the window again, or press **Change**, the tape is read again, and a printer that was not reachable when last checked gets a warning after the line, which keeps printer, tape and layout (the hub still refuses a print it cannot make).
- **What a press did:** the result (added, sent, or why not) stands in the bar, so you see it wherever the list is scrolled to. A press while another one is sending does nothing, and pressing **Add to print inbox** again after a failure retries the same press: a line the hub already stored is not stored twice. A result that arrives after you changed the page or the switch says it belongs to the list you left, and the ticks you made since stay as they are.
- **Long lists:** a list over 50 assets is shown in pages of 50 and says so, with **Previous page** and **Next page**. A selection covers the assets of the page you see, up to 50: add or print them, then go to the next page. Changing the page, or turning **Include sub-locations** on or off, clears the ticks and says so, so nothing you no longer see is added or printed. **Select all N** appears once the whole page is ticked and the list has at most 100 assets (two pages): it selects every asset of the list in one step. The assets of the other page are then selected without being on screen, and the count says so ("80 of 80 selected, 30 of them on the other page"). Unticking **Select all** clears the whole selection, those assets included (the same one click when only assets of the other page are left); unticking one row removes only that row, and the box shows a dash as long as something is selected but not everything. Print and Add never send an asset that neither a tick nor that text shows. A longer list, or one the hub could only read in part, offers no **Select all N**; a truncated list says which bounds apply (assets, sub-locations and reads of Snipe-IT per request).
- **One page for each answer:** the assets; **Which location?** when several locations carry the code (up to 10, each with an **Open** link); **No location with this code or ID**, only after Snipe-IT was asked and found nothing; **Snipe-IT could not be reached**, which says that nothing is known about the code; the calm notice that the code is too short; **This is not a location code** for a text that cannot be one (it is not sent to Snipe-IT, and the page says so); and **Snipe-IT is not set up**, with the way to the settings.
- **Scanning:** the link on a location label, or the text `loc:<code>`, opens this page.

The code is looked up once per request. The outcomes are fixed texts that never repeat the code you sent:

- **404 `location_not_found`**: no location has this code.
- **409 `app-lookup-ambiguous`**: several locations carry the code; the answer lists up to 10 of them (`id`, `name`) and how many there are in all, so you can scan the right one by its `loc:<id>`.
- **422 `app-lookup-too-broad`**: the code matches too many locations to read; use a longer code.
- **503**: Snipe-IT is not set up; **502**: Snipe-IT failed or did not answer in time.

The rows carry no person: the **Show person names** switch changes nothing here, because an asset's assignee is never part of a row. From a script: `GET /api/v1/lookup/snipeit/loc/{code or id}/assets?page=&page_size=&include_sublocations=` (read scope). See the [API reference](/developers/api/).

## Item details

The item page shows **Details from Snipe-IT** below the print controls. For an asset: tag, name, model, manufacturer, serial, category, status, assigned to (with the day it was checked out, shown only with person names on), location, default location, company, supplier, purchase date, purchase cost, last audit and next audit. For a location: name, code, parent, address and the number of assets. Fields Snipe-IT leaves empty are not shown. Dates are shown in your language's format; the cost is a plain amount, because Snipe-IT sends an asset's cost without a currency. The day an asset was checked out is Snipe-IT's own value in the time zone of the Snipe-IT server and is shown unshifted: it is the day Snipe-IT's own page shows, which near midnight can differ from the day in your time zone.

**Assigned to is hidden by default.** It names a person, so the row says that the asset is assigned without saying to whom, until an admin turns on **Show person names** in the **Item details** panel of **Settings > Integrations > Snipe-IT** (the setting `integrations.snipeit.show_person_names`, off by default). While it is off, the hub does not read the name from Snipe-IT at all: it appears in no answer, search result, log line or error, and the search does not look at who has an asset (a name typed into the search finds an asset only if the name also appears in one of the fields listed next): while the switch is off the hub searches assets only by tag, name, serial, model, model number, manufacturer, category, status, location, default location, company and supplier, and locations by name and address, because Snipe-IT's own search would also match the assignee. Notes, custom fields and the order number are not searched. The text is one phrase in one field, for assets and locations alike (`red laptop` finds "Red laptop room", not "Laptop room red"). A leading `!`, `not:`, `is:` or `is_not:` is not passed on as a Snipe-IT operator, and `%` and `_` are plain characters. The search reads at most 200 locations and 200 assets (the list then says there are more), and its pages share one read for 30 seconds. This search relies on the field filter (`filter` with `filter_operator=or`), which was **verified on Snipe-IT 8.8.7**; other versions are untested. An older Snipe-IT that ignores the filter shows fewer rows, never a person's. Turn the switch on for Snipe-IT's full search. The status, such as "Deployed", is not personal and always shows. Turning the switch on shows names from then on; nothing was stored while it was off. A page that is already open in another browser tab or on another device keeps what it shows until it loads again; the page where you saved the switch drops the names at once.

From a script: `GET /api/v1/lookup/snipeit/{tag}/details` (read scope). A hidden field has `value: null` and its key in `restricted`. See the [API reference](/developers/api/).
