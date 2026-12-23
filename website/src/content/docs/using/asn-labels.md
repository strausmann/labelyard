---
title: ASN labels
description: Print Paperless ASN labels onto sheets and keep those sheets apart from every other label.
---

An ASN label carries one archive serial number for [Paperless-ngx](/integrations/paperless/). Labelyard prints these labels onto sheets of a page printer. This page describes how such sheets are kept apart. The numbers, the series and the print job come on later pages of this guide.

## ASN sheets are kept apart

A sheet that the ASN job printed is an **ASN sheet**. It takes labels from the ASN job only. A sheet of numbered labels never ends up mixed with Grocy labels, inbox labels or labels you print by hand from an item page.

- **The sheet list shows it like any other sheet.** The list and the sheet page show its cells and their states. Sheets you printed before this feature are not ASN sheets and behave as before.
- **No other print chooses it.** The sheet chooser of the item page and of the print inbox leaves it out. The labels that Grocy and Kept deliveries send to a sheet type go to another sheet or start a new one.
- **A print that names it is refused.** When you type its code, open a link to it or scan it, the page says that the sheet is reserved for ASN labels. The API answers `409` with the code `sheet_reserved_for_asn` for the sheet print, its preview, the inbox sheet print and a retry of an old page. Nothing is reserved and nothing is printed.
- **A hand mark is allowed.** You can still mark a cell as used by hand on an ASN sheet, for example after you peeled a label off, and free it again. A hand mark prints nothing.
- **Its own code can be printed.** The code of the sheet itself, on the back of the liner or in the margin, is not a label of another source and is printed as for any sheet.

An ASN sheet stays an ASN sheet. When it is used up, keep it with the labels already printed, or discard it as you discard any sheet.

## For developers

`GET /api/v1/asn/sheets?type=<sheet type key>` lists the ASN sheets of a type that still have a free cell, the fullest first: `code`, `free_cells`, `total_cells` and `last_printed_at`. It needs the `print` scope. `GET /api/v1/sheets` shows every sheet with an `asn` flag, and its `asn` filter narrows to ASN sheets (`true`) or to the others (`false`).
