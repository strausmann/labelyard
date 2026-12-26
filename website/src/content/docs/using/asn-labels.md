---
title: ASN labels
description: Print Paperless ASN labels onto sheets and keep those sheets apart from every other label.
---

An ASN label carries one archive serial number for [Paperless-ngx](/integrations/paperless/). Labelyard prints these labels onto sheets of a page printer. This page describes how to print them, how such sheets are kept apart, which numbers exist, what happens to a number when something goes wrong, and what you can do with a number that was printed and never scanned.

## Print ASN labels

One job prints one sheet. Open **Paperless ASN** in the sidebar and press **Print ASN labels**. You choose four things, and Labelyard shows you the numbers before it prints anything. A [Paperless connection and a series](/integrations/paperless/#connections-and-series) must be set up first.

1. **The Paperless and the series.** A series is a range of numbers on one Paperless connection, with its own marker and its own number width. A connection without a series cannot print: add a series first. **Every connection must be a different Paperless.** Labelyard keeps the numbers of each connection apart, so two connections that point to the same Paperless could print the same number twice; it refuses a second connection to the same place (see [Paperless](/integrations/paperless/)). It cannot see that two different addresses lead to one Paperless, so that is for you to keep in mind. **Two Labelyard installations that use one Paperless** do not see each other's printed numbers: give each its own range of numbers.
2. **The sheet type and the printer.** Only page printers are offered, no tape printers. The sheet type must allow QR codes: a type without QR codes and a type with round cells are refused for ASN labels, and so is a label whose text does not fit the cell (see [The label and the size of the cell](#the-label-and-the-size-of-the-cell)).
3. **A new sheet or a started one.** *Prepare a new sheet* starts a fresh sheet. Print it complete (every cell except the one that holds the sheet's own code) or partly with a count: the rest of the sheet stays free for later. *Use up a started sheet* takes a started ASN sheet of the chosen type and fills exactly its free cells, so the sheet is full afterwards. Only ASN sheets of the chosen type are offered; any other sheet is refused with `asn_sheet_not_usable`.
4. **How the numbers are taken.** *Fill gaps* or *Only continue after the highest number*; see [Free numbers](#free-numbers-fill-gaps-or-continue).

**The preview** names the numbers the job would take, as runs and an open end, for example "20107, 20112, 20118 to 20121, then from 20461", with their count and where the list ends. Nothing is reserved by it, and it is only advice: another job or a scan in Paperless can change the numbers before you print. For a very large archive the preview first says that it is still reading Paperless; ask again after a moment.

**The print** prints exactly the list you saw, in the order of the cells. It never picks other numbers on its own. Before it reserves anything it checks the list twice: it asks Paperless about exactly those numbers, and then, in the step that reserves the cells, it compares them with what Labelyard holds itself. When a number of your list is not free any more (Paperless gave it to a document, another job holds it, or the sheet or series changed), the job is refused with `asn_preview_stale` and shows you the new list; nothing is reserved, and a number is never swapped silently. Look at the new list and print again. A refused job leaves nothing behind: no cell, no sheet and no number. That includes a job the hub refuses because it is stopping (`hub_stopping`, see [Upgrades](/admin/upgrades/#what-stopping-does)): it asks the print queue before it asks Paperless, and a sheet it had already made is deleted again when nothing was ever on it. The sheet's own running number is not given back: the next sheet gets the next code, so a refused job can leave a gap in the sheet codes and never the same code twice.

The print itself goes out like any other sheet print, over the network to the printer, with the calibration of the tray applied and without a browser dialog. You can cancel it while it waits in the queue (the numbers are free again then).

**Before you print a series, empty the Paperless trash.** A document in the trash keeps its number until the trash is emptied, but Paperless does not report it to Labelyard, so Labelyard counts that number as free and can print it. Paperless then refuses the scanned page: the import fails and the file stays in the consume folder. Mark a number that fails this way as **lost** (not *Release*, which would free it again) and Labelyard never offers it again. See [Documents in the Paperless trash](/integrations/paperless/#documents-in-the-paperless-trash).

**The prefix.** Paperless reads a label only when its text starts with the prefix that Paperless expects. The job is refused when the prefix does not match (`asn_prefix_mismatch`), and, when Paperless does not tell its prefix, until you confirmed it once (`asn_prefix_unconfirmed`). See [The prefix check](#the-prefix-check).

## The ASN pages

Three pages belong to the ASN labels. The sidebar entry **Paperless ASN** appears once a Paperless connection is set up and a page printer is enabled; it opens the numbers page.

- **Print ASN labels** (`/asn/print`) is the job. The series come first, each with its connection, its range and its next free number. A series whose range is used up is listed but cannot be chosen, and says why. A connection without a series says "Add a series first". Then you choose the sheet type, a new or a started sheet, the numbering and the page printer. The panel on the right names the numbers, the count and where the list ends. It draws the sheet as a map: cells already used, cells this job fills, cells that stay free. The button names what it will print. While a connection is still being tested, the page says "Checking the connection" and nothing more. It warns when two connections point to the same Paperless, or when the token may not see every document. Printing stays possible then. When Paperless does not answer, the page says so and the print button stays off. The sheet panel tells three cases apart: it says "Reading the sheet types…" while the list is on its way, "The sheet types could not be read" with a Try again button when the request failed, and "No sheet type can carry a QR code" with a link to the sheet archive when the hub really has none. In none of them does it ask for a count. If the hub refuses a count that is too high, the count field says how many labels fit and offers that number. A sheet type with no cell for a label says so and offers no count. If the answer to a print never comes back, the page says that the job may exist, also after you reload it, and the warning stays until you say what happened: **Nothing was started** or **A job was started**. It links to the Jobs page and names the jobs created since your press (time, series, count) as a help; it never decides for you. The print button still works, but a press asks first whether to print another sheet. The preview and the numbers are read again when you come back to the tab after a minute. A read that runs for ten minutes stops being asked and offers **Ask again**. A key below the print scope sees no sidebar entry; if it opens the address anyway, the page says that a print or admin key is needed.
- **ASN numbers** (`/asn`) shows the three sets with their counts, the number line, the numbers that were printed and never scanned, and the lost numbers. Pick another connection or series at the top if you have more than one. Numbers whose page you marked as not printed are listed apart, with their reason. **Mark lost** is the plain button and needs no question. **Release** asks you to tick that the old label is destroyed; after either one the page names the sheet and the cell of the number.
- **ASN label** (`/asn/label`) shows one label close up with its QR code and text, three labels at about true size, the values of the sheet and the sheet map.

**Press the print button once.** The page sends one request per press. While the answer is awaited, the button is off. When the answer never arrives, the page says that the job may exist and links to the Jobs page. A new press then asks **Print another sheet?** first: **Print another sheet** sends it again, **Do not print** sends nothing. Look at the Jobs page before you answer.

## ASN sheets are kept apart

A sheet that the ASN job printed is an **ASN sheet**. It takes labels from the ASN job only. A sheet of numbered labels never ends up mixed with Grocy labels, inbox labels or labels you print by hand from an item page.

- **The sheet list shows it like any other sheet.** The list and the sheet page show its cells and their states. Sheets you printed before this feature are not ASN sheets and behave as before.
- **No other print chooses it.** The sheet chooser of the item page and of the print inbox leaves it out. The labels that Grocy and Kept deliveries send to a sheet type go to another sheet or start a new one.
- **A print that names it is refused.** When you type its code, open a link to it or scan it, the page says that the sheet is reserved for ASN labels. The API answers `409` with the code `sheet_reserved_for_asn` for the sheet print, its preview, the inbox sheet print, its preview and a retry of an old page. Nothing is reserved and nothing is printed.
- **A hand mark is allowed.** You can still mark a cell as used by hand on an ASN sheet, for example after you peeled a label off, and free it again. A hand mark prints nothing.
- **Its own code can be printed.** The code of the sheet itself, on the back of the liner or in the margin, is not a label of another source and is printed as for any sheet.

An ASN sheet stays an ASN sheet. When it is used up, keep it as a record, or discard it as you discard any sheet.

## What happens to a number

A number is held for a job from the moment the job is created, so no other job takes it. What happens next depends on what is known about the label. Each page of a run is its own page job and decides for its own numbers. A page that never reached the printer frees them. A page that was sent follows its own outcome. A run prints one sheet today, so a run is one page.

- **The job completed.** The number is recorded as printed, with its sheet and cell.
- **Nothing was printed.** The job failed before the printer got the page, was cancelled before it started, or the page never reached the print queue. The number is free again at once.
- **The hub restarts while the page waits in the queue.** The page is printed after the restart, under the same job and with the same numbers, as long as its cells are still held for it. When they are not, the page ends as failed without printing. Its numbers are then not freed by that: the next sweep of the hub holds them as printed, and they show in the stale list. Release them there once you know that no label exists. A restart never reserves a page a second time.
- **The label may exist.** The printer started the page and then failed, the job was interrupted, or nobody knows how it ended after a restart. The number stays held as printed. A label on paper could still be scanned, and a number printed twice makes one of its documents unfindable.
- **You mark cells as not printed.** The cells become free for other labels. The number does not: your word that a label is not there is no proof, so the number stays held until you release it on purpose and confirm that the old label is destroyed.
- **You discard a sheet, or the archive removes a discarded sheet.** The numbers on it stay held. A removed sheet keeps its code in the record of the number, so you can still tell where the label was.

## The four sets of numbers

Every number in the range of a series is in exactly one set:

| Set | What it is |
|---|---|
| Assigned | A document in Paperless carries it, or a printed number was found there once (state `seen`). The number stays taken when that document is deleted later. |
| Printed, not yet scanned | Labelyard printed it, or a job is printing it right now, and Paperless does not hold it yet. It is held and never free. |
| Lost | You marked it lost. It is never used again. |
| Free | Inside the range and in none of the other sets. Only these numbers are ever printed. |

When the hub reads Paperless and finds a printed number there, it closes that number as `seen`. This is a small bookkeeping write that happens on every such read, and it repeats safely. A document whose number lies in no series of its connection still holds that number for every series whose range covers it.

Documents in the Paperless trash are not read: their numbers count as free unless Labelyard holds them itself (printed, seen or lost). See [Documents in the Paperless trash](/integrations/paperless/#documents-in-the-paperless-trash).

## Free numbers: fill gaps or continue

A job takes its numbers in one of two ways:

- **Fill gaps** lists the real gaps first, then everything above the highest taken number.
- **Continue** starts after the highest taken number of the range and never looks at gaps below it.

The numbers page shows the free list as runs, for example "ASN00107, 00112, 00118 to 00121, then from 00461". A lost or printed number is never in it. Continue reads only the highest number from Paperless, so it also works on a very large archive; the counts of assigned and free numbers are then unknown, and so is the stale list: it needs the comparison with Paperless that only fill gaps makes.

Next to the counts the page shows the highest number taken so far, how many of the free numbers are real gaps below it, on how many sheets the printed numbers are (a removed sheet still counts), and the lost numbers by name.

A series can be used up for continue while fill gaps still finds a gap below the highest number. The series picker says which of the two it is.

## The stale list

A printed number that Paperless has not shown for 30 days is listed as "not scanned for N days". You set the days per connection. The list names the sheet and the cell of the label, also when the sheet was removed from the archive, and the day the hub recorded the number as printed. That is the end of the job, not the moment the printer made the label.

The list holds at most 1000 rows; the total says how many there are. When there are more, the numbers reported as not printed come first and then the oldest ones, so a number you just reported is never cut off by older rows.

A number is also listed at once, without waiting for the days, when you resolved the cells of its page as not printed: the cells are free again, but the number is not, because your word that no label exists is no proof. The row says "Marked as not printed" (`reason: reported_not_printed` in the API; the others say `not_scanned`). Release the number after you destroyed the label, or mark it lost. A sheet that was removed from the archive keeps the plain "not scanned" reason, and a discarded sheet follows its cells.

Two actions are possible for such a number: mark it lost, or release it.

## Lost or release

- **Mark lost** is the plain button. The number is never used again, whatever happens to the old label. Nothing frees a lost number, not even a release.
- **Release** is the quiet button. It asks you to tick "I have destroyed the old label". Without the tick the hub refuses the release, in the interface and in the API. A released number is free again.

Both actions ask Paperless about that one number first. When Paperless already holds it, the label was scanned: the hub closes the number as `seen` and refuses the action, so a number that exists is never freed. When Paperless does not answer, nothing changes.

What each action does depends on the state of the number:

| State | Mark lost | Release |
|---|---|---|
| Pending | Refused: a job is still printing it. | Refused: the settlement of the job decides. |
| Printed | The number becomes lost. | The number becomes free, after the confirmation. |
| Seen | Refused: Paperless holds it. | Refused: Paperless holds it. |
| Lost | Nothing changes. | Refused: a lost number is never used again. |
| Released | Refused: the number is free already. | Nothing changes. |

A refused action answers a fixed error with the state of the number. Repeating an action that already happened is safe and changes nothing. Two requests on one number at the same moment have one winner: the other one is refused.

## The label and the size of the cell

An ASN label is a QR code with the same text beside it, for example `ASN-GEM-20107`, drawn on the whole label less a margin of half a millimetre. The modules of the QR code are never smaller than a quarter of a millimetre (three dots at 300 dpi, six at 600), and a text that does not fit is never cut. When it does not fit in one line the number gets a line of its own below the head (`ASN-GEM-` and `20107`); the hub cuts the text where the prefix and the marker end and the number starts, so a prefix that ends in a digit, such as `ASN2`, is never split inside.

On the 25.4 x 10 mm cell of the A4 sheet with 189 labels the usual texts, such as `ASN` and `ASN-GEM-`, fit at 300 and at 600 dpi. No length is guaranteed: whether a text fits depends on the width of its letters, the padding and the resolution of the printer, so a long prefix or a marker of wide letters may not fit. The hub tells you before it reserves anything and refuses the job with one of two fixed answers, both `422`:

- `asn_label_qr_too_small`: the QR code for this text would have modules below the floor in this cell.
- `asn_label_text_too_long`: the text does not fit in full next to the QR code.

Use a shorter prefix or a shorter marker, or choose a sheet type with larger cells. A sheet type without QR codes and round cells are refused for ASN labels. If you set a font with `LABELYARD_PDF_FONT` whose digits have different widths, the hub checks the widest digit, so a number never fails after its cells were reserved.

## Reading a large archive

Reading 100,000 numbers from Paperless takes more than a minute. A request waits at most 20 seconds for it. After that the answer is "Reading Paperless, this takes a moment" and you ask again. The read goes on in the background, and the next request takes its result. The answer carries a `Retry-After` header of 5 seconds. The summary of the series reads one range after the other.

## When Paperless does not answer

The numbers page then says that Paperless did not answer, and shows the numbers of the last check with the time it was made, marked as not current. The hub keeps them in its memory only: a restart, a changed address or token, a changed range or a deleted series leaves none, and then the page shows the message alone. They are only to look at. What a job takes, what a release frees and what is printed is always decided on an answer of Paperless given at that moment, never on these numbers. The numbers the hub holds itself (printed, lost) are read from its database each time, so a number a job took after the last check is not shown as free. A number that someone gave a document in Paperless after the last check, on the other hand, can still be shown as free: the hub cannot know it. The hub keeps the last check of at most 16 series per connection and of at most 64 series in all.

## The prefix check

Paperless reads a barcode only when its text starts with the prefix that Paperless expects. The job page shows the prefix of the connection with a badge, "Paperless prefix", that compares it with what Paperless reports. The hub asks Paperless again every time and shows when it asked.

| State | What it means | What happens |
|---|---|---|
| `match` | Paperless reports the same prefix as the connection. | Nothing more is needed. |
| `mismatch` | Paperless reports another prefix, or one that Labelyard can never print. The badge names both values, or says that Paperless uses a prefix Labelyard cannot print (`mismatch_kind`: `different` or `not_writable`). | The job is refused (`asn_prefix_mismatch`). Change the prefix of the connection or of Paperless. A mismatch is never confirmed. |
| `cannot_be_checked` | Paperless does not tell its prefix: the environment variable `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX` sets it, the token may not view the configuration, the Paperless is older, or the answer is not a text. | You confirm once that the prefix matches that variable. Until then the first job is refused (`asn_prefix_unconfirmed`). |

The expected prefix is the one set in the Paperless admin. When none is set there and the variable is not named, it is the built-in `ASN`. The comparison is exact: the same text, character for character, capital letters included. A prefix of Paperless that Labelyard cannot write (a space, a character outside ASCII, more than 32 characters) is a `mismatch` of kind `not_writable`, never "cannot be checked": the prefix of a connection can never equal it, and the badge does not show the text.

The confirmation belongs to one connection and counts only for the prefix you saw and the address it was given for, and only while Paperless does not tell its prefix. When you change the prefix, or point the connection at another Paperless, you confirm again. The same address typed another way (capital letters, a trailing slash) is the same Paperless. When Paperless tells its prefix (`match` or `mismatch`) while the check runs, the hub deletes the stored confirmation: it was given for a prefix that could not be read, and it does not come back when the token later loses the right to read it. Confirming while the check says `match` stores nothing. Moving the address of a connection away and back does not bring its confirmation back either; the hub deletes it as soon as a check sees the other address. One case is left open: when you move the address of the default connection in the settings and move it back and no check ran in between, the confirmation is still there and counts again, because it is again the one for exactly this prefix at exactly this address. The confirmation asks for the prefix you saw: when it changed in the meantime, the answer is `asn_prefix_changed` and nothing is confirmed.

The prefix check waits at most 10 seconds for a free lookup slot (the answer is then `asn_busy`: Paperless was not asked) and, once it holds one, at most 20 seconds for Paperless; after that the answer is "Paperless did not answer". The text that Paperless reports is shown as text, limited to 32 printable characters, and is never written to a log.

## When a job is refused

The job checks everything before it reserves anything. A refused job leaves nothing behind: no cell, no sheet, no number. It prints exactly the list of numbers that you saw in the preview; it never picks other numbers on its own.

| Code | Status | What it means | What to do |
|---|---|---|---|
| `asn_count_above_room` | 422 | You asked for more labels than the sheet takes. `error_detail.room` is the most it takes (the sheet code cell of a new sheet is not counted). | Ask for that many or fewer, or choose a sheet type with more cells. |
| `asn_number_taken` | 409 | You print a failed page again, and a number of it is held by the hub or assigned in Paperless now. Nothing was reserved. | See [Print a failed page again](#print-a-failed-page-again). |
| `asn_preview_stale` | 409 | The preview is out of date: Paperless gave one of its numbers to a document, another job holds it, the series changed, or the cells of the sheet changed since the preview (a cell marked by hand, a cell freed, another job, a request sent twice). The answer carries a fresh preview. | Look at the new list and print again. |
| `asn_previewed_invalid` | 422 | The list is not what a preview gives: a value that is no whole number, a number outside the range of the series, a number twice, or more than 1000 numbers. A list that is well formed but longer or shorter than the cells to fill is not invalid; it is `asn_preview_stale`. | Ask for a new preview. |
| `asn_reading` | 409 | The hub is still reading the numbers of the series from Paperless. | Ask again in a moment; the answer carries a `Retry-After` header. |
| `asn_series_changed` | 409 | You print a failed page again, but its connection or series was changed or removed after the labels were made, or the text on the labels is not the text their numbers have now (the prefix, the marker, the width of the numbers or the range changed). | Print a new page. |
| `asn_series_exhausted` | 422 | The series has no free number this way of numbering can use. With `fill_gaps` nothing is free at all. With `continue` nothing is left above the highest number, and gaps below it may still be free. `error_detail.mode` says which. | Widen the range or use another series; with `continue`, use `fill_gaps` when gaps are left below the highest number, and fill them. |
| `asn_series_short` | 422 | The series has fewer free numbers left than this job needs. `error_detail.available` is how many are left and `error_detail.fill` what the job asked for. | `count` (a new sheet with a count): ask for up to `available` labels. `complete` (a whole new sheet): prepare a sheet with a count instead. `use_up` (a started sheet has no count to lower): choose a sheet with fewer free cells or prepare a new sheet with a count. Or widen the range. |
| `asn_sheet_full` | 409 | The sheet to use up has no free cell left now: someone marked the cells, or an identical request (a double click, a retry after a lost answer) filled it first. Nothing was reserved by this request. | Choose another sheet or prepare a new one. If you sent the request twice, the first one is printing. |
| `asn_sheet_not_usable` | 409 | The sheet to use up is not an active ASN sheet of the chosen sheet type. | Choose another sheet. |

The check of the list has two parts. The hub asks Paperless about exactly the numbers of the list, outside every lock. Then it compares the list with its own records inside the transaction that reserves the cells, so two jobs at the same time never share a number. When the numbers are too far apart to ask about one by one (more than 16 groups of numbers lying more than 1000 apart, which a mature archive reaches with 17 gaps), the hub uses the read of the whole range of the series instead: the one that is running, or one that ended at most a minute ago and began at most five minutes ago, and a new one only when there is none. A read of a large archive takes minutes, longer than the hub waits for an answer, so the first request answers `asn_reading` and ends; ask again within the minute and the repeat finds the same read, so Paperless is asked once, not once per request. This check is weaker than the main one: the set is as old as the read began (never more than five minutes, and never more than a minute past the end of the read), so a number a document got in the last minutes may be missing, and Paperless refuses a scanned page whose number is taken (the import fails, nothing is hidden). A range with more than 100,000 numbered documents answers `asn_too_many_documents` although the numbers could have been checked one by one.

One thing remains that the hub cannot see: a number that a document gets after the check and before you scan its label. Paperless itself refuses a scanned page whose number is taken. That is a failed scan, not a silent duplicate.

## Print a failed page again

A page that failed or was cancelled can be printed again from the jobs list. The retry prints **the same labels on the same cells of the same sheet, with the same numbers**, as a new job. It never picks other numbers and never prints a text that its number does not have. It checks in this order, and each answer leaves nothing behind (no cell, no number, no new job):

1. **What the hub knows by itself.** The sheet must exist and not be discarded, and no cell of the page may wait for your confirmation (`cells_unconfirmed`). Open the sheet page and tell the hub for each of those cells whether the label came out ("printed") or not ("not printed", see [sheets](/using/sheets/)); then print the page again. A page that cannot be printed again for one of these reasons answers with that reason, also while Paperless is down: the hub does not ask Paperless for it.
2. **The series of the page.** The page remembers its connection and its series. When either is gone, when the range no longer holds a number of the page, or when the text on the labels is not the text their numbers have now (you changed the prefix, the marker or the width of the numbers after the first print), the answer is `asn_series_changed`. The stored text and the number belong together: the hub does not print an old text that Paperless could read as another number or not at all, and it does not quietly print a new text on a page that was made with another one. Print a new page instead; the numbers of a page that failed before anything was printed are free again. When you had resolved its cells as "not printed", its numbers stay held as printed until you release them in the stale list, so a new preview names other numbers until you do. A page without its connection and series answers `job_not_retryable`.
3. **The prefix.** The same rules as a new job: `asn_prefix_mismatch` and `asn_prefix_unconfirmed`.
4. **Paperless, about exactly the numbers of the page.** A number that a document holds now is `asn_number_taken`. Paperless is asked about exactly these numbers every time; only when they are too far apart to ask one by one does the hub use the read of the whole range, the same one as for a job (see above). When Paperless does not answer, the answer is "Paperless did not answer" (`integration_lookup_failed`, 502): nothing was reserved, ask again. When the hub is still reading the numbers of a big series, or reads other ranges at the moment, the answer is `asn_reading` or `asn_busy` with a `Retry-After` header: ask again in a moment.
5. **The numbers and the cells together.** The hub holds the numbers again and reserves the cells in one step, or neither. A number that another job holds, or that is printed, seen or lost, is `asn_number_taken`; only a number you released is taken again.

Two cases come back as `asn_number_taken` on purpose:

- **You resolved the cells as "not printed".** The cells are free again, but your word that no label exists is no proof, so the number stays held as printed. It is in the stale list at once. Release it there after you destroyed the old label (or mark it lost), then print a new page.
- **A second retry of the same page** while the first retry holds the cells and the numbers is refused too (`cells_taken` or `asn_number_taken`). The first retry is the page now.

A page of another source on an ASN sheet is still refused with `sheet_reserved_for_asn`; only pages of the ASN job are printed again onto an ASN sheet. A retry prints on the printer of the failed page, and answers `printer_disabled` when it is switched off.

## For developers

`POST /api/v1/asn/preview` and `POST /api/v1/asn/jobs` need the `print` scope. Both take `connection`, `series`, `sheet_type`, `printer_id`, `mode` (`new` or `use_up`), `sheet_id` (`use_up`), `count` or `complete` (`new`) and `number_mode` (`fill_gaps` or `continue`); the job also takes `previewed`, the numbers of the preview. The preview answers `numbers`, `count`, `free` (`runs` and `open_from`), `head`, `padding`, `ends_at` and `highest`, never a sentence, or HTTP 202 `{"state": "reading"}` with a `Retry-After` header while a large range is read. The job answers HTTP 202 with `batch_id`, `pages` and `numbers`.

`GET /api/v1/asn/sheets?type=<sheet type key>` lists the ASN sheets of a type that still have a free cell, the fullest first: `id` (what a job's `sheet_id` names), `code`, `free_cells`, `total_cells` and `last_printed_at`. It needs the `print` scope. `GET /api/v1/sheets` shows every sheet with an `asn` flag, and its `asn` filter narrows to ASN sheets (`true`) or to the others (`false`).

These routes need the `print` scope. A number belongs to a Paperless connection, not to a printer, so a key that is restricted to printers can use them for every connection:

- `GET /api/v1/asn/numbers?connection=<id>&series=<id>&mode=fill_gaps|continue&count=<n>` answers the counts (`assigned`, `printed`, `lost`, `free`, and `gaps` and `printed_sheets`), `highest` (the highest number held or assigned in the range), `lost_numbers` (the lowest 1000 lost numbers, the total is `counts.lost`), the free list as `free.runs` (`first`, `last`) with an optional `free.open_from`, the label `head` and the `padding`, and the stale list (`number`, `sheet_code`, `cell`, `days`, `printed_at`, `reason`: `not_scanned` or `reported_not_printed`), and `checked_at` (when the read of the assigned numbers began, `null` for `continue`). With `mode=continue` the stale list, `stale_total`, `assigned`, `free` and `gaps` are `null`: read the stale list with `fill_gaps`. It never answers a sentence. Over a large archive it answers HTTP 202 with `{"state": "reading"}` and a `Retry-After` header.
- `GET /api/v1/asn/connections/<id>/series/summary` answers one row per series with `next_free`, `exhausted`, `continue_exhausted`, `free_count`, `gaps` and `highest`. A row that is still read has `state: reading` and `null` for `exhausted`, `continue_exhausted`, `gaps` and `highest`, and the answer is HTTP 202 with a `Retry-After` header. A busy hub answers `asn_busy` (409) with the same header.
- `POST /api/v1/asn/connections/<id>/numbers/<number>/lost` marks a number lost.
- `POST /api/v1/asn/connections/<id>/numbers/<number>/release` releases a number. The body is `{"confirm_label_destroyed": true}`; without it the answer is `422` with `asn_release_needs_confirmation`.
- `GET /api/v1/asn/connections/<id>/prefix-check` answers `{"configured", "expected", "state", "mismatch_kind", "confirmed", "checked_at"}`. `state` is `match`, `mismatch` or `cannot_be_checked` (then `expected` is `null`). `mismatch_kind` is only set for a `mismatch`: `different` (`expected` names the other prefix) or `not_writable` (`expected` is `null`). `confirmed` says that a confirmation of exactly this prefix at this address is recorded; it is only ever true for `cannot_be_checked`. Every call asks Paperless, so keep `checked_at` and compute the age yourself instead of polling. The call writes only bookkeeping, idempotently: it deletes a confirmation that no longer applies (see above).
- `POST /api/v1/asn/connections/<id>/prefix-confirmation` takes `{"prefix": "<the configured prefix you saw>"}` (at most 32 characters, else `422`) and answers the same body. It records the confirmation only for a `cannot_be_checked`; for a `match` it stores nothing and answers `confirmed: false`. A `mismatch` answers `422` with `asn_prefix_mismatch` and stores nothing; another prefix than the current one, or a prefix, address or client that changed while Paperless was asked or while the write waited for its lock, answers `409` with `asn_prefix_changed`. A busy hub answers `409` with `asn_busy`. It is audited, and the audit line holds no value.

Mark lost and release both answer `{"number", "state", "changed", "sheet_code", "cell"}`, and both are audited. The release checks the confirmation before it looks up the connection or the number, so an unknown connection without the confirmation answers `422`, not `404`. The errors have fixed codes: `asn_number_not_found` (404), `asn_number_state_conflict` (409, with the state in `error_detail`), `asn_too_many_documents` (422), `asn_busy` (409), `integration_lookup_failed` (502) and `integration_not_configured` (503). On the numbers route the 502 keeps its fixed text, and its `error_detail` is `{"last_known": …}`: the `fill_gaps` answer of the last complete read as `numbers` with its time as `read_at`, or `null` when there is none (also for `mode=continue`).
