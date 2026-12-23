---
title: ASN-Etiketten
description: ASN-Etiketten für Paperless auf Bögen drucken und diese Bögen von allen anderen Etiketten getrennt halten.
---

Ein ASN-Etikett trägt eine Archivseriennummer für [Paperless-ngx](/de/integrations/paperless/). Labelyard druckt diese Etiketten auf Bögen eines Seitendruckers. Diese Seite beschreibt, wie solche Bögen getrennt gehalten werden. Die Nummern, die Serien und der Druckauftrag folgen auf weiteren Seiten dieser Anleitung.

## ASN-Bögen bleiben für sich

Ein Bogen, den der ASN-Auftrag gedruckt hat, ist ein **ASN-Bogen**. Er nimmt nur Etiketten vom ASN-Auftrag auf, damit ein Bogen mit nummerierten Etiketten nie mit Grocy-Etiketten, Etiketten aus dem Druckeingang oder Etiketten vermischt wird, die du von Hand auf der Artikelseite druckst.

- **Er steht in der Bogenliste wie jeder andere.** Die Bogenliste und die Bogenseite zeigen ihn mit seinen Feldern und deren Zuständen. Bögen, die du vor dieser Funktion gedruckt hast, sind keine ASN-Bögen und verhalten sich wie bisher.
- **Kein anderer Druck wählt ihn aus.** Die Bogenauswahl der Artikelseite und des Druckeingangs lässt ihn weg, und die Etiketten, die Grocy- und Kept-Lieferungen an einen Bogentyp schicken, gehen auf einen anderen Bogen oder beginnen einen neuen.
- **Ein Druck, der ihn nennt, wird abgelehnt.** Wenn du seinen Code eintippst, einen Link zu ihm öffnest oder ihn scannst, sagt die Seite, dass der Bogen für ASN-Etiketten reserviert ist. Die API antwortet mit `409` und dem Code `sheet_reserved_for_asn` beim Bogendruck, bei seiner Vorschau, beim Bogendruck aus dem Druckeingang und bei der Wiederholung einer alten Seite. Es wird nichts reserviert und nichts gedruckt.
- **Eine Handmarkierung ist erlaubt.** Du kannst auf einem ASN-Bogen weiterhin ein Feld von Hand als benutzt markieren, zum Beispiel nachdem du ein Etikett abgezogen hast, und es wieder freigeben. Eine Handmarkierung druckt nichts.
- **Sein eigener Code kann gedruckt werden.** Der Code des Bogens selbst, auf der Rückseite des Trägerpapiers oder im Rand, ist kein Etikett einer anderen Quelle und wird gedruckt wie bei jedem Bogen.

Ein ASN-Bogen bleibt ein ASN-Bogen. Ist er aufgebraucht, heb ihn bei den schon gedruckten Etiketten auf oder verwirf ihn wie jeden Bogen.

## Für Entwickler

`GET /api/v1/asn/sheets?type=<Schlüssel des Bogentyps>` listet die ASN-Bögen eines Typs, die noch ein freies Feld haben, den vollsten zuerst: `code`, `free_cells`, `total_cells` und `last_printed_at`. Die Route braucht den Scope `print`. `GET /api/v1/sheets` zeigt jeden Bogen mit dem Merkmal `asn`, und sein Filter `asn` begrenzt auf ASN-Bögen (`true`) oder auf die übrigen (`false`).
