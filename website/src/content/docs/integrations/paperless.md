---
title: Paperless-ngx
description: Connect Paperless-ngx and print ASN labels for your documents, with numbers that are not in use yet.
---

Labelyard reads Paperless-ngx for one thing: the archive serial numbers (ASN) that documents already carry, so that a new ASN label never gets a number that is in use. It only reads. It never writes to Paperless, and it never reads the content, title, correspondent or tags of a document.

To label documents, use the [ASN pages](/using/asn-labels/): connect Paperless, add a series, then print a sheet of numbered labels. The pages pick free numbers and keep a record of each printed one. Paperless-ngx has no lookup plugin in Labelyard: there is no search and no item page for documents.

## Connect Paperless

1. In Paperless, create an API token for a user who **sees every document**. Paperless has no read-only tokens: a token carries all the rights of its user, and the list of documents shows only the documents that user may see. In practice this means a superuser. A user who does not see every document makes numbers that are in use look free. Labelyard only sends read requests (`GET`).
2. Open **Settings > Integrations > Paperless**, enter the address of Paperless as you open it in the browser (a trailing `/api` is dropped), enter the token and test the connection. Or set `LABELYARD_PAPERLESS_URL` and `LABELYARD_PAPERLESS_TOKEN`.

The token is tied to the address you saved it with: if the address changes, enter the token again. Labelyard never shows the token, logs it or writes it into an error. When Labelyard can prove that the user does not see every document, it warns.

## Connections and series

Labelyard can use more than one Paperless instance. Each one is a **connection** with its own address, token, prefix and number space. The connection **default** is the one in the settings above. Add more under **Settings > Integrations > Paperless**: name, address, token and prefix, then test it.

**Every connection must be a different Paperless.** Labelyard keeps the numbers of each connection apart, so two connections that point to the same Paperless could print the same number twice. Labelyard refuses a second connection that points to the same place as another one, the default included. It compares host, port and path, and it ignores how they are written:

- the scheme (`http` or `https`) and the case of the host name;
- a trailing dot after the host name, the spelling of an IPv6 address, and an internationalised host name against its `xn--` form;
- the spelling of an IPv4 address (`127.1`, `2130706433` and `0x7f.0.0.1` are `127.0.0.1`) and an IPv4-mapped IPv6 address (`::ffff:127.0.0.1`);
- the default port of the scheme, with or without the port: 80 for `http` and 443 for `https` (`https://host:80` is another place than `https://host`);
- percent-encoded letters and digits in the path, `/./` and `/../`, a trailing slash and a trailing `/api`.

Labelyard warns on both connections when a settings change makes the default address equal to another connection. Nothing is blocked then. It cannot tell that another DNS name or an IP address leads to the same Paperless: that is yours to check.

**Two Labelyard installations that use one Paperless** do not see each other's printed numbers. Give each its own range of numbers in its series, or use only one of them.

Labelyard holds at most 20 connections besides the default, and at most 16 series per connection.

The default connection has a name you can choose (the setting **Name**, see below). Its identifier stays `default`.

A connection prints through **series**. A series has a name, a marker, a range of numbers and a padding. A connection without a series cannot print: add a series first.

| Field | Rule |
|---|---|
| Marker | Up to eight letters A to Z, or empty. You may type lower case; Labelyard stores capitals. No digit: Paperless reads every digit after the prefix as part of the number. |
| Range | From 1 up to 4294967295. A series takes numbers only inside its range. Ranges of one connection never overlap, touching ends included. Ranges of different connections may be equal. |
| Padding | 3 to 10 digits. The number is filled with zeros up to this width. |

A series can be changed later: a new marker keeps every number that was printed. A new range is refused when it leaves a printed number outside. If a range overlaps another series, the message names that series and its range.

A series can be deleted when all its numbers are released. Labelyard removes those released numbers with it. A series with a number that is reserved, printed, seen or lost cannot be deleted. A connection with series cannot be removed. Changing the address of a connection to another Paperless, or removing it, also drops its confirmation of the prefix.

### The settings page

**Settings > Integrations > Paperless** is for admins. It lists every connection in a panel of its own: the name, the prefix, the state and, under them, the series of the connection.

- **State.** The badge reads Connected, Not reachable, Access denied or Connection error. While Labelyard has no result yet it reads **Checking**, and the page asks again by itself. **Test connection** at the bottom tests every connection. While a form is open it tests the connection of that form, with the values you typed.
- **Warnings.** A note on the panel says when the token may not see every document, and when another connection points to the same Paperless. Printing stays possible.
- **Token.** The field is write-only. It starts empty, says whether a token is saved, and is empty again after you save. If you change the address of a connection, the form asks for the token again, because Labelyard sends a token only to its own address. The panel says "token (sealed), the hub only reads": Paperless has no read-only token, so Labelyard reads with an ordinary token of a user who sees all documents.
- **Connections.** **Add Paperless connection** opens a form with the name, the address, the token, the timeout, the prefix and the days until a printed number counts as not scanned. Labelyard makes the identifier from the name and never changes it. The default connection opens in the same form, with the settings described below. A value that the container sets is shown locked.
- **Series.** **Add series** and **Edit** open a form below the list with the name, the marker, the first and the last number, and the digits. A digit in the marker is flagged as you type. Labelyard checks the range and the overlap when you save, and the message names the other series and its range. **Looks like** shows the text of the 107th label, built by Labelyard.
- **Save.** The bar at the bottom of the page saves the form that is open. If you leave the page with edits that are not saved, it asks first. If you open another form while one has edits, it asks too. After a refusal the focus moves to the first field that carries a message. A saved form closes with "Saved".
- **A save that is not answered.** When the network drops during a save, the form says that the entry may have been saved, reads the list again and compares it with what you typed. If the entry is there, the form closes with "Saved. The server had not answered". If it is not, the form stays open with everything you typed, the token included, and tells you so. A second **Save** never adds a second connection or series by itself: it looks at the list first.
- **Two admins.** Before a save overwrites a field, Labelyard reads the entry again. If someone else changed that very field since you opened the form, it says what the field is now and sends your change only when you press **Save** again. A field you did not touch is never sent, so a change of another admin there stays. If the entry was deleted meanwhile, the form says so and closes without a question.
- **Delete.** Labelyard asks first and names what goes. A series with numbers in use cannot be deleted. The message says so and points to the numbers page. A connection with series cannot be deleted either: delete its series first. The default connection stays.

A new marker, new digits or a new prefix apply to labels printed from then on. Labels that are already printed keep their text. A page of an older job that failed cannot be printed again after the change (`asn_series_changed`): print a new page.

### The state of a connection

Labelyard tests each connection in the background. A list or a save shows **Checking** until the result is there, so ask again after a moment. A slow Paperless never holds up Labelyard. One test per connection runs at a time, no matter how many people look at the list, and it goes on when a page is closed. A result is reused for a minute.

### The label text

The text and the QR code are `<prefix>-<marker>-<number>`, or `<prefix><number>` without a marker. For the prefix `ASN`, the marker `GEM`, the range from 20001 and the padding 5, the 107th label reads `ASN-GEM-20107`. Without a marker the same number reads `ASN20107`. Paperless cuts off the prefix, drops everything that is not a digit and reads the rest as the number. So the hyphens do no harm, and a marker never holds a digit.

Change the address of a connection and you enter its token again. The token is a Paperless superuser token in practice: Labelyard never shows it, never logs it and never writes it into an error.

## What Labelyard reads

| What | Why |
|---|---|
| The archive serial number of every document that has one | To know which numbers are taken |
| The highest number, also inside the range of a series | To continue after the highest number |
| The number Paperless would give next | As a cross-check of the highest number |
| The barcode prefix, when the token may view the Paperless configuration | To check that the label prefix matches |
| Whether the user sees every document | To warn about a token that does not |

Nothing else is read. The numbers are read live each time a free number is worked out. Labelyard reuses them for 30 seconds, counted from the start of the read. A read that takes longer than that stays usable while a page keeps asking for it, for ten minutes at most, so that a page that waited for it gets its result. Before every print the numbers are checked live again. Labelyard stores no document data. A read of 100,000 numbers takes over a minute, and it goes on even when the request that started it gives up.

Labelyard reads at most 100,000 numbered documents. With more, the read stops with a clear message instead of working from an incomplete list. Labelyard reads in steps of 1,000, each step starting after the last number it has seen, so a document added or deleted during the read does not shift it. The read is not a snapshot: a number that a document gets during the read can be missed. Labelyard's records of the numbers it printed cover that, and so does Paperless, which refuses a scanned page whose number is taken.

## The ASN settings

These settings describe the Paperless connection **default**. Further connections carry their own name, prefix and number of days.

| Setting | Default | Meaning |
|---|---|---|
| Name | `Paperless` | The name of the default connection in lists, 1 to 64 characters, the limit of the name of any other connection. |
| ASN prefix | `ASN` | The text before the number in the barcode. It must match `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX` of Paperless (or the prefix set in the Paperless admin). One to 32 visible characters, no space. |
| Days until a number counts as not scanned | 30 | A printed number that Paperless has not seen after this many days is listed as not scanned (1 to 3650). |

The zero padding of the number belongs to a series, not to these settings.

## Documents in the Paperless trash

A document in the Paperless trash keeps its number until the trash is emptied (30 days by default, `PAPERLESS_EMPTY_TRASH_DELAY`). Paperless does not report such a document, and Labelyard does not read the trash. So the number counts as free and Labelyard can offer it again. Paperless then refuses a scanned page that carries it: the import fails and the file stays in the consume folder. A number that Labelyard holds itself (printed, seen or lost) stays taken.

Empty the Paperless trash before you print a series. Mark a number that fails this way as **lost**, and Labelyard never offers it again. Do not use *Release* for it: that would free it again, as Paperless does not report the document.

## Printing one label through the API

For your own scripts. **This print keeps no record of the number:** Labelyard does not reserve it, so the ASN pages can print the same number again. To number documents, use the [ASN pages](/using/asn-labels/).

1. In Labelyard, create an API key with `print` scope for this purpose (see [API keys](/admin/api-keys/)).
2. Send the text and the QR content yourself in `data`. Pick a number that no series uses:

```bash
curl -X POST https://labelyard.example.com/api/v1/print \
  -H "X-Label-Hub-Key: lh_..." -H "Content-Type: application/json" \
  -d '{"content_type": "qr_one_line",
       "data": {"title": "ASN 000123", "primary_id": "ASN000123",
                "qr_payload": "ASN000123"}}'
```

The response carries the job ID; the [print queue](/using/queue/) shows how to follow it. For many ASN labels at once onto a sheet, use the [ASN pages](/using/asn-labels/).
