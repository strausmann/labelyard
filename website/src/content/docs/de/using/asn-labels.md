---
title: ASN-Etiketten
description: ASN-Etiketten für Paperless auf Bögen drucken und diese Bögen von allen anderen Etiketten getrennt halten.
---

Ein ASN-Etikett trägt eine Archivseriennummer für [Paperless-ngx](/de/integrations/paperless/). Labelyard druckt diese Etiketten auf Bögen eines Seitendruckers. Diese Seite beschreibt, wie solche Bögen getrennt gehalten werden und welche Nummern es gibt. Sie sagt auch, was du mit einer gedruckten, nie gescannten Nummer tun kannst. Die Serien und der Druckauftrag folgen auf weiteren Seiten dieser Anleitung.

## ASN-Bögen bleiben für sich

Ein Bogen, den der ASN-Auftrag gedruckt hat, ist ein **ASN-Bogen**. Er nimmt nur Etiketten vom ASN-Auftrag auf, damit ein Bogen mit nummerierten Etiketten nie mit Grocy-Etiketten, Etiketten aus dem Druckeingang oder Etiketten vermischt wird, die du von Hand auf der Artikelseite druckst.

- **Er steht in der Bogenliste wie jeder andere.** Die Bogenliste und die Bogenseite zeigen ihn mit seinen Feldern und deren Zuständen. Bögen, die du vor dieser Funktion gedruckt hast, sind keine ASN-Bögen und verhalten sich wie bisher.
- **Kein anderer Druck wählt ihn aus.** Die Bogenauswahl der Artikelseite und des Druckeingangs lässt ihn weg, und die Etiketten, die Grocy- und Kept-Lieferungen an einen Bogentyp schicken, gehen auf einen anderen Bogen oder beginnen einen neuen.
- **Ein Druck, der ihn nennt, wird abgelehnt.** Wenn du seinen Code eintippst, einen Link zu ihm öffnest oder ihn scannst, sagt die Seite, dass der Bogen für ASN-Etiketten reserviert ist. Die API antwortet mit `409` und dem Code `sheet_reserved_for_asn` beim Bogendruck, bei seiner Vorschau, beim Bogendruck aus dem Druckeingang, bei dessen Vorschau und bei der Wiederholung einer alten Seite. Es wird nichts reserviert und nichts gedruckt.
- **Eine Handmarkierung ist erlaubt.** Du kannst auf einem ASN-Bogen weiterhin ein Feld von Hand als benutzt markieren, zum Beispiel nachdem du ein Etikett abgezogen hast, und es wieder freigeben. Eine Handmarkierung druckt nichts.
- **Sein eigener Code kann gedruckt werden.** Der Code des Bogens selbst, auf der Rückseite des Trägerpapiers oder im Rand, ist kein Etikett einer anderen Quelle und wird gedruckt wie bei jedem Bogen.

Ein ASN-Bogen bleibt ein ASN-Bogen. Ist er aufgebraucht, behalte ihn als Beleg oder verwirf ihn wie jeden Bogen.

## Was mit einer Nummer geschieht

Eine Nummer ist für einen Auftrag reserviert, sobald der Auftrag angelegt wird, damit kein anderer Auftrag sie nimmt. Was danach geschieht, hängt davon ab, was über das Etikett bekannt ist. Jede Seite eines Laufs ist ein eigener Seitenauftrag und entscheidet über ihre eigenen Nummern. Eine Seite, die den Drucker nie erreicht hat, gibt sie frei. Eine Seite, die gesendet wurde, folgt ihrem eigenen Ergebnis. Ein Lauf druckt heute einen Bogen, also eine Seite.

- **Der Auftrag ist abgeschlossen.** Die Nummer ist als gedruckt vermerkt, mit Bogen und Feld.
- **Es wurde nichts gedruckt.** Der Auftrag ist gescheitert, bevor der Drucker die Seite bekam, wurde vor dem Start abgebrochen, oder die Seite hat die Druckwarteschlange nie erreicht. Die Nummer ist sofort wieder frei.
- **Das Etikett könnte existieren.** Der Drucker hat die Seite begonnen und ist dann gescheitert, der Auftrag wurde unterbrochen, oder nach einem Neustart weiß niemand, wie er endete. Die Nummer bleibt als gedruckt reserviert. Ein Etikett auf Papier könnte noch gescannt werden, und eine doppelt gedruckte Nummer macht eines ihrer Dokumente unauffindbar.
- **Du markierst Felder als nicht gedruckt.** Die Felder werden für andere Etiketten frei. Die Nummer nicht: Dein Wort, dass kein Etikett da ist, ist kein Beweis. Die Nummer bleibt reserviert, bis du sie bewusst freigibst und bestätigst, dass das alte Etikett vernichtet ist.
- **Du verwirfst einen Bogen, oder das Archiv entfernt einen verworfenen Bogen.** Die Nummern darauf bleiben reserviert. Ein entfernter Bogen behält seinen Code im Eintrag der Nummer, so dass du weiterhin siehst, wo das Etikett war.

## Die vier Mengen von Nummern

Jede Nummer im Bereich einer Serie liegt in genau einer Menge:

| Menge | Was sie ist |
|---|---|
| Vergeben | Ein Dokument in Paperless trägt sie, oder eine gedruckte Nummer wurde dort einmal gefunden (Zustand `seen`). Die Nummer bleibt belegt, auch wenn dieses Dokument später gelöscht wird. |
| Gedruckt, noch nicht gescannt | Labelyard hat sie gedruckt oder druckt sie gerade, und Paperless hat sie noch nicht. Sie ist belegt und nie frei. |
| Verloren | Du hast sie als verloren markiert. Sie wird nie wieder verwendet. |
| Frei | Im Bereich und in keiner der anderen Mengen. Nur diese Nummern werden gedruckt. |

Liest der Hub Paperless und findet dort eine gedruckte Nummer, schließt er sie als `seen`. Das ist ein kleiner Buchhaltungseintrag bei jedem solchen Lesen, und er lässt sich gefahrlos wiederholen. Ein Dokument, dessen Nummer in keiner Serie seiner Verbindung liegt, belegt diese Nummer trotzdem für jede Serie, deren Bereich sie abdeckt.

Dokumente im Papierkorb von Paperless werden nicht gelesen. Siehe [Dokumente im Papierkorb von Paperless](/de/integrations/paperless/#dokumente-im-papierkorb-von-paperless).

## Freie Nummern: Lücken füllen oder fortsetzen

Ein Auftrag nimmt seine Nummern auf eine von zwei Arten:

- **Lücken füllen** nennt zuerst die echten Lücken, danach alles über der höchsten belegten Nummer.
- **Fortsetzen** beginnt nach der höchsten belegten Nummer des Bereichs und sieht nie auf Lücken darunter.

Die Nummernseite zeigt die freie Liste als Abschnitte, zum Beispiel „ASN00107, 00112, 00118 bis 00121, dann ab 00461“. Eine verlorene oder gedruckte Nummer steht nie darin. Fortsetzen liest von Paperless nur die höchste Nummer, es funktioniert also auch bei einem sehr großen Archiv; die Zahlen der vergebenen und freien Nummern sind dann unbekannt, und die Liste überfälliger Nummern ebenso: Sie braucht den Abgleich mit Paperless, den nur „Lücken füllen“ macht.

Neben den Zahlen zeigt die Seite die höchste bisher belegte Nummer, wie viele der freien Nummern echte Lücken darunter sind, auf wie vielen Bögen die gedruckten Nummern stehen (ein entfernter Bogen zählt weiter) und die verlorenen Nummern mit Namen.

Eine Serie kann für Fortsetzen aufgebraucht sein, während Lücken füllen unterhalb der höchsten Nummer noch eine Lücke findet. Die Serienauswahl sagt, welcher der beiden Fälle es ist.

## Die Liste überfälliger Nummern

Eine gedruckte Nummer, die Paperless 30 Tage lang nicht gezeigt hat, steht in der Liste als „seit N Tagen nicht gescannt“. Die Tage stellst du je Verbindung ein. Die Liste nennt den Bogen und das Feld des Etiketts, auch wenn der Bogen aus dem Archiv entfernt wurde, und den Tag, an dem der Hub die Nummer als gedruckt vermerkt hat. Das ist das Ende des Auftrags, nicht der Augenblick, in dem der Drucker das Etikett gemacht hat.

Die Liste hat höchstens 1000 Zeilen; die Gesamtzahl sagt, wie viele es sind. Sind es mehr, stehen die als nicht gedruckt gemeldeten Nummern zuerst und danach die ältesten, so dass eine Nummer, die du eben gemeldet hast, nie von älteren Zeilen abgeschnitten wird.

Eine Nummer steht außerdem sofort in der Liste, ohne dass die Tage abgewartet werden, wenn du die Felder ihrer Seite als nicht gedruckt aufgelöst hast: Die Felder sind wieder frei, die Nummer aber nicht, denn dein Wort, dass es kein Etikett gibt, ist kein Beweis. Die Zeile sagt „als nicht gedruckt gemeldet“ (`reason: reported_not_printed` in der API; die übrigen sagen `not_scanned`). Gib die Nummer frei, nachdem du das Etikett vernichtet hast, oder markiere sie als verloren. Ein Bogen, der aus dem Archiv entfernt wurde, behält den gewöhnlichen Grund „nicht gescannt“, und ein verworfener Bogen folgt seinen Feldern.

Für eine solche Nummer gibt es zwei Aktionen: als verloren markieren oder freigeben.

## Verloren oder freigeben

- **Als verloren markieren** ist die schlichte Schaltfläche. Die Nummer wird nie wieder verwendet, was auch mit dem alten Etikett geschieht. Nichts macht eine verlorene Nummer wieder frei, auch keine Freigabe.
- **Freigeben** ist die zurückhaltende Schaltfläche. Sie verlangt den Haken bei „Ich habe das alte Etikett vernichtet“. Ohne den Haken lehnt der Hub die Freigabe ab, in der Oberfläche und in der API. Eine freigegebene Nummer ist wieder frei.

Beide Aktionen fragen zuerst Paperless nach genau dieser Nummer. Hat Paperless sie schon, wurde das Etikett gescannt: Der Hub schließt die Nummer als `seen` und lehnt die Aktion ab. So wird eine Nummer, die es gibt, nie freigegeben. Antwortet Paperless nicht, ändert sich nichts.

Was eine Aktion tut, hängt vom Zustand der Nummer ab:

| Zustand | Als verloren markieren | Freigeben |
|---|---|---|
| Pending | Abgelehnt: Ein Auftrag druckt sie noch. | Abgelehnt: Die Abrechnung des Auftrags entscheidet. |
| Printed | Die Nummer wird verloren. | Die Nummer wird frei, nach der Bestätigung. |
| Seen | Abgelehnt: Paperless hat sie. | Abgelehnt: Paperless hat sie. |
| Lost | Nichts ändert sich. | Abgelehnt: Eine verlorene Nummer wird nie wieder verwendet. |
| Released | Abgelehnt: Die Nummer ist schon frei. | Nichts ändert sich. |

Eine abgelehnte Aktion antwortet mit einem festen Fehler und dem Zustand der Nummer. Eine Aktion zu wiederholen, die schon geschehen ist, ist gefahrlos und ändert nichts. Zwei Anfragen zur selben Nummer im selben Augenblick haben einen Gewinner: Die andere wird abgelehnt.

## Das Etikett und die Größe der Zelle

Ein ASN-Etikett ist ein QR-Code mit demselben Text daneben, zum Beispiel `ASN-GEM-20107`, gezeichnet auf das ganze Etikett abzüglich eines halben Millimeters Rand. Die Module des QR-Codes sind nie kleiner als ein Viertelmillimeter (drei Punkte bei 300 dpi, sechs bei 600), und ein Text, der nicht passt, wird nie abgeschnitten. Passt er nicht in eine Zeile, bekommt die Nummer unter dem Kopf eine eigene Zeile (`ASN-GEM-` und `20107`); der Hub trennt den Text dort, wo Präfix und Kennung enden und die Nummer beginnt, ein Präfix, das auf eine Ziffer endet, etwa `ASN2`, wird also nie mittendrin geteilt.

Auf der Zelle von 25,4 x 10 mm des A4-Bogens mit 189 Etiketten passen die üblichen Texte, etwa `ASN` und `ASN-GEM-`, bei 300 und bei 600 dpi. Eine Länge ist nicht garantiert: Ob ein Text passt, hängt von der Breite seiner Buchstaben, der Stellenzahl und der Auflösung des Druckers ab, ein langes Präfix oder eine Kennung aus breiten Buchstaben passt also womöglich nicht. Der Hub sagt es dir, bevor er etwas reserviert, und weist den Auftrag mit einer von zwei festen Antworten ab, beide `422`:

- `asn_label_qr_too_small`: Der QR-Code für diesen Text hätte in dieser Zelle Module unter der Untergrenze.
- `asn_label_text_too_long`: Der Text passt nicht vollständig neben den QR-Code.

Nimm ein kürzeres Präfix oder eine kürzere Kennung, oder wähle einen Bogentyp mit größeren Zellen. Ein Bogentyp ohne QR-Codes und runde Zellen werden für ASN-Etiketten abgewiesen. Setzt du mit `LABELYARD_PDF_FONT` eine Schrift, deren Ziffern verschieden breit sind, prüft der Hub die breiteste Ziffer, damit eine Nummer nie scheitert, nachdem ihre Zellen reserviert wurden.

## Ein großes Archiv lesen

100.000 Nummern aus Paperless zu lesen dauert über eine Minute. Eine Anfrage wartet höchstens 20 Sekunden darauf. Danach lautet die Antwort „Paperless wird gelesen, das dauert einen Moment“, und du fragst noch einmal. Das Lesen läuft im Hintergrund weiter, und die nächste Anfrage nimmt sein Ergebnis. Die Antwort trägt den Header `Retry-After` mit 5 Sekunden. Die Zusammenfassung der Serien liest einen Bereich nach dem anderen.

## Wenn Paperless nicht antwortet

Die Nummernseite sagt dann, dass Paperless nicht geantwortet hat, und zeigt die Nummern der letzten Prüfung mit der Uhrzeit, zu der sie gelesen wurden, als nicht aktuell gekennzeichnet. Der Hub hält sie nur im Arbeitsspeicher: Nach einem Neustart, einer geänderten Adresse oder einem geänderten Token, einem geänderten Bereich oder einer gelöschten Serie gibt es keine, und die Seite zeigt nur die Meldung. Sie dienen nur zum Ansehen. Was ein Auftrag nimmt, was eine Freigabe freigibt und was gedruckt wird, entscheidet immer eine Antwort von Paperless in diesem Moment, nie diese Nummern. Die Nummern, die der Hub selbst hält (gedruckt, verloren), liest er jedes Mal aus seiner Datenbank, so dass eine Nummer, die ein Auftrag nach der letzten Prüfung genommen hat, nicht als frei erscheint. Eine Nummer, die jemand nach der letzten Prüfung in Paperless an ein Dokument vergeben hat, kann dagegen noch als frei erscheinen: Das kann der Hub nicht wissen. Der Hub behält die letzte Prüfung von höchstens 16 Serien je Verbindung und von höchstens 64 Serien insgesamt.

## Die Präfix-Prüfung

Paperless liest einen Barcode nur, wenn sein Text mit dem Präfix beginnt, das Paperless erwartet. Die Auftragsseite zeigt das Präfix der Verbindung mit einem Zeichen „Paperless-Präfix“, das es mit dem vergleicht, was Paperless meldet. Der Hub fragt Paperless jedes Mal neu und zeigt, wann er gefragt hat.

| Zustand | Was er bedeutet | Was geschieht |
|---|---|---|
| `match` | Paperless meldet dasselbe Präfix wie die Verbindung. | Mehr ist nicht nötig. |
| `mismatch` | Paperless meldet ein anderes Präfix oder eines, das Labelyard nie drucken kann. Das Zeichen nennt beide Werte oder sagt, dass Paperless ein Präfix verwendet, das Labelyard nicht drucken kann (`mismatch_kind`: `different` oder `not_writable`). | Der Auftrag wird abgelehnt (`asn_prefix_mismatch`). Ändere das Präfix der Verbindung oder von Paperless. Ein Widerspruch wird nie bestätigt. |
| `cannot_be_checked` | Paperless nennt sein Präfix nicht: Die Umgebungsvariable `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX` legt es fest, das Token darf die Konfiguration nicht ansehen, das Paperless ist älter, oder die Antwort ist kein Text. | Du bestätigst einmal, dass das Präfix zu dieser Variablen passt. Bis dahin wird der erste Auftrag abgelehnt (`asn_prefix_unconfirmed`). |

Das erwartete Präfix ist das in der Paperless-Verwaltung gesetzte. Ist dort keines gesetzt und die Variable nicht genannt, ist es das eingebaute `ASN`. Der Vergleich ist genau: derselbe Text, Zeichen für Zeichen, Großbuchstaben eingeschlossen. Ein Präfix von Paperless, das Labelyard nicht schreiben kann (ein Leerzeichen, ein Zeichen außerhalb von ASCII, mehr als 32 Zeichen), ist ein `mismatch` der Art `not_writable` und nie „kann nicht geprüft werden“: Das Präfix einer Verbindung kann ihm nie gleichen, und das Zeichen zeigt den Text nicht.

Die Bestätigung gehört zu einer Verbindung und gilt nur für das Präfix, das du gesehen hast, für die Adresse, für die sie gegeben wurde, und nur solange Paperless sein Präfix nicht nennt. Änderst du das Präfix oder richtest die Verbindung auf ein anderes Paperless, bestätigst du neu. Dieselbe Adresse anders geschrieben (Großbuchstaben, ein Schrägstrich am Ende) ist dasselbe Paperless. Nennt Paperless sein Präfix (`match` oder `mismatch`), während die Prüfung läuft, löscht der Hub die gespeicherte Bestätigung: Sie wurde für ein Präfix gegeben, das sich nicht lesen ließ, und sie kommt nicht zurück, wenn das Token später das Recht zum Lesen verliert. Bestätigen bei einem `match` speichert nichts. Auch wenn du die Adresse einer Verbindung weg und wieder zurück bewegst, kommt ihre Bestätigung nicht zurück; der Hub löscht sie, sobald eine Prüfung die andere Adresse sieht. Ein Fall bleibt offen: Bewegst du die Adresse der Standard-Verbindung in den Einstellungen weg und wieder zurück und lief dazwischen keine Prüfung, ist die Bestätigung noch da und gilt wieder, weil sie wieder genau für dieses Präfix an genau dieser Adresse gegeben wurde. Die Bestätigung verlangt das Präfix, das du gesehen hast: Hat es sich inzwischen geändert, lautet die Antwort `asn_prefix_changed`, und nichts wird bestätigt.

Die Präfix-Prüfung wartet höchstens 10 Sekunden auf einen freien Abfrageplatz (die Antwort lautet dann `asn_busy`: Paperless wurde nicht gefragt) und, sobald sie einen hat, höchstens 20 Sekunden auf Paperless; danach lautet die Antwort „Paperless hat nicht geantwortet“. Der Text, den Paperless meldet, wird als Text angezeigt, ist auf 32 druckbare Zeichen begrenzt und wird nie in ein Protokoll geschrieben.

## Wenn ein Auftrag abgewiesen wird

Der Auftrag prüft alles, bevor er etwas reserviert. Ein abgewiesener Auftrag hinterlässt nichts: keine Zelle, keinen Bogen, keine Nummer. Er druckt genau die Liste von Nummern, die du in der Vorschau gesehen hast; er wählt nie von sich aus andere Nummern.

| Code | Status | Was es bedeutet | Was du tun kannst |
|---|---|---|---|
| `asn_preview_stale` | 409 | Eine Nummer der Vorschau ist nicht mehr frei: Paperless hat sie einem Dokument gegeben, ein anderer Auftrag hält sie, der Bogen oder die Serie hat sich geändert, oder die Liste passt nicht mehr zu den Zellen. Die Antwort enthält eine frische Vorschau. | Sieh dir die neue Liste an und drucke erneut. |
| `asn_previewed_invalid` | 422 | Die Liste ist keine, wie eine Vorschau sie liefert: ein Wert, der keine ganze Zahl ist, eine Nummer außerhalb des Bereichs der Serie, eine doppelte Nummer, mehr als 1000 Nummern oder mehr als freie Zellen. | Hole eine neue Vorschau. |
| `asn_reading` | 409 | Der Hub liest die Nummern der Serie noch aus Paperless. | Frage gleich noch einmal; die Antwort trägt den Header `Retry-After`. |
| `asn_series_exhausted` | 422 | Die Serie hat keine freie Nummer mehr. | Wähle eine andere Serie oder erweitere den Bereich. |
| `asn_series_short` | 422 | Die Serie hat weniger freie Nummern, als der Auftrag braucht. | Drucke weniger Etiketten. |
| `asn_sheet_not_usable` | 409 | Der Bogen zum Aufbrauchen ist kein aktiver ASN-Bogen des gewählten Bogentyps. | Wähle einen anderen Bogen. |

Die Prüfung der Liste hat zwei Teile. Der Hub fragt Paperless nach genau den Nummern der Liste, außerhalb jeder Sperre. Danach vergleicht er die Liste mit seinen eigenen Aufzeichnungen, innerhalb der Transaktion, die die Zellen reserviert, sodass zwei Aufträge zur selben Zeit nie eine Nummer teilen. Liegen die Nummern zu weit auseinander, um einzeln nachzufragen (mehr als 16 Gruppen von Nummern, die mehr als 1000 auseinanderliegen; ein reifes Archiv erreicht das mit 17 Lücken), liest der Hub stattdessen einmal den ganzen Bereich der Serie. Dieser Lesevorgang ist so alt, wie er gedauert hat: Sekunden bei einem Bereich von einigen hundert Nummern, Minuten bei einem, der ein großes Archiv überspannt, und ein Bereich mit mehr als 100.000 nummerierten Dokumenten antwortet mit `asn_too_many_documents`, obwohl sich die Nummern einzeln hätten prüfen lassen.

Eines bleibt, das der Hub nicht sehen kann: eine Nummer, die ein Dokument nach der Prüfung und vor dem Einscannen ihres Etiketts bekommt. Paperless selbst weist eine gescannte Seite ab, deren Nummer vergeben ist. Das ist ein fehlgeschlagener Scan, kein stilles Duplikat.

## Für Entwickler

`POST /api/v1/asn/preview` und `POST /api/v1/asn/jobs` brauchen den Scope `print`. Beide nehmen `connection`, `series`, `sheet_type`, `printer_id`, `mode` (`new` oder `use_up`), `sheet_id` (`use_up`), `count` oder `complete` (`new`) und `number_mode` (`fill_gaps` oder `continue`); der Auftrag nimmt zusätzlich `previewed`, die Nummern der Vorschau. Die Vorschau antwortet mit `numbers`, `count`, `free` (`runs` und `open_from`), `head`, `padding`, `ends_at` und `highest`, nie mit einem Satz, oder mit HTTP 202 `{"state": "reading"}` und einem Header `Retry-After`, solange ein großer Bereich gelesen wird. Der Auftrag antwortet mit HTTP 202 und `batch_id`, `pages` und `numbers`.

`GET /api/v1/asn/sheets?type=<Schlüssel des Bogentyps>` listet die ASN-Bögen eines Typs, die noch ein freies Feld haben, den vollsten zuerst: `id` (was `sheet_id` eines Auftrags nennt), `code`, `free_cells`, `total_cells` und `last_printed_at`. Die Route braucht den Scope `print`. `GET /api/v1/sheets` zeigt jeden Bogen mit dem Merkmal `asn`, und sein Filter `asn` begrenzt auf ASN-Bögen (`true`) oder auf die übrigen (`false`).

Diese Routen brauchen den Scope `print`:

- `GET /api/v1/asn/numbers?connection=<id>&series=<id>&mode=fill_gaps|continue&count=<n>` antwortet mit den Zahlen (`assigned`, `printed`, `lost`, `free` sowie `gaps` und `printed_sheets`), `highest` (die höchste im Bereich belegte oder vergebene Nummer), `lost_numbers` (die niedrigsten 1000 verlorenen Nummern, die Gesamtzahl steht in `counts.lost`), der freien Liste als `free.runs` (`first`, `last`) mit einem optionalen `free.open_from`, dem Etikettenanfang `head` und dem `padding` sowie der Liste überfälliger Nummern (`number`, `sheet_code`, `cell`, `days`, `printed_at`, `reason`: `not_scanned` oder `reported_not_printed`) und `checked_at` (wann das Lesen der vergebenen Nummern begann, bei `continue` `null`). Mit `mode=continue` sind die Liste überfälliger Nummern, `stale_total`, `assigned`, `free` und `gaps` `null`: Die Liste lies mit `fill_gaps`. Sie antwortet nie mit einem Satz. Bei einem großen Archiv antwortet sie mit HTTP 202, `{"state": "reading"}` und einem Header `Retry-After`.
- `GET /api/v1/asn/connections/<id>/series/summary` antwortet mit einer Zeile je Serie mit `next_free`, `exhausted`, `continue_exhausted`, `free_count`, `gaps` und `highest`. Eine Zeile, die noch gelesen wird, hat `state: reading` und `null` bei `exhausted`, `continue_exhausted`, `gaps` und `highest`, und die Antwort ist HTTP 202 mit einem Header `Retry-After`. Ein ausgelasteter Hub antwortet mit `asn_busy` (409) und demselben Header.
- `POST /api/v1/asn/connections/<id>/numbers/<number>/lost` markiert eine Nummer als verloren.
- `POST /api/v1/asn/connections/<id>/numbers/<number>/release` gibt eine Nummer frei. Der Body ist `{"confirm_label_destroyed": true}`; ohne ihn lautet die Antwort `422` mit `asn_release_needs_confirmation`.
- `GET /api/v1/asn/connections/<id>/prefix-check` antwortet mit `{"configured", "expected", "state", "mismatch_kind", "confirmed", "checked_at"}`. `state` ist `match`, `mismatch` oder `cannot_be_checked` (dann ist `expected` `null`). `mismatch_kind` ist nur bei einem `mismatch` gesetzt: `different` (`expected` nennt das andere Präfix) oder `not_writable` (`expected` ist `null`). `confirmed` sagt, dass eine Bestätigung genau dieses Präfixes an dieser Adresse vorliegt; es ist nur bei `cannot_be_checked` je wahr. Jeder Aufruf fragt Paperless: Behalte `checked_at` und rechne das Alter selbst aus, statt zu pollen. Der Aufruf schreibt nur Buchführung, idempotent: Er löscht eine Bestätigung, die nicht mehr gilt (siehe oben).
- `POST /api/v1/asn/connections/<id>/prefix-confirmation` nimmt `{"prefix": "<das konfigurierte Präfix, das du gesehen hast>"}` (höchstens 32 Zeichen, sonst `422`) und antwortet mit demselben Body. Sie hält die Bestätigung nur bei einem `cannot_be_checked` fest; bei einem `match` speichert sie nichts und antwortet `confirmed: false`. Ein `mismatch` antwortet mit `422` und `asn_prefix_mismatch` und speichert nichts; ein anderes als das aktuelle Präfix oder ein Präfix, eine Adresse oder ein Client, die sich geändert haben, während Paperless gefragt wurde oder das Schreiben auf seine Sperre wartete, antwortet mit `409` und `asn_prefix_changed`. Ein ausgelasteter Hub antwortet mit `409` und `asn_busy`. Sie wird protokolliert, und die Protokollzeile enthält keinen Wert.

Markieren als verloren und Freigeben antworten beide mit `{"number", "state", "changed", "sheet_code", "cell"}`, und beide werden protokolliert. Die Freigabe prüft die Bestätigung, bevor sie die Verbindung oder die Nummer nachschlägt; eine unbekannte Verbindung ohne Bestätigung antwortet also mit `422`, nicht mit `404`. Die Fehler haben feste Codes: `asn_number_not_found` (404), `asn_number_state_conflict` (409, mit dem Zustand in `error_detail`), `asn_too_many_documents` (422), `asn_busy` (409) und `integration_lookup_failed` (502). Bei der Nummern-Route behält die 502 ihren festen Text, und ihr `error_detail` ist `{"last_known": …}`: die `fill_gaps`-Antwort der letzten vollständigen Lesung als `numbers` mit ihrer Zeit als `read_at`, oder `null`, wenn es keine gibt (auch bei `mode=continue`).
