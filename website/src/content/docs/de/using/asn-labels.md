---
title: ASN-Etiketten
description: ASN-Etiketten für Paperless auf Bögen drucken und diese Bögen von allen anderen Etiketten getrennt halten.
---

Ein ASN-Etikett trägt eine Archivseriennummer für [Paperless-ngx](/de/integrations/paperless/). Labelyard druckt diese Etiketten auf Bögen eines Seitendruckers. Diese Seite beschreibt, wie du sie druckst, wie solche Bögen getrennt gehalten werden, welche Nummern es gibt, was mit einer Nummer geschieht, wenn etwas schiefgeht, und was du mit einer gedruckten, nie gescannten Nummer tun kannst.

## ASN-Etiketten drucken

Ein Auftrag druckt einen Bogen. Öffne in der Seitenleiste **Paperless-ASN** und drücke **ASN-Etiketten drucken**. Du wählst vier Dinge, und Labelyard zeigt dir die Nummern, bevor es etwas druckt. Vorher muss eine [Paperless-Verbindung mit einer Serie](/de/integrations/paperless/#verbindungen-und-serien) eingerichtet sein.

1. **Das Paperless und die Serie.** Eine Serie ist ein Bereich von Nummern auf einer Paperless-Verbindung, mit eigener Kennung und eigener Nummernbreite. Eine Verbindung ohne Serie kann nicht drucken: Lege zuerst eine Serie an. **Jede Verbindung muss ein anderes Paperless sein.** Labelyard hält die Nummern jeder Verbindung getrennt, deshalb könnten zwei Verbindungen auf dasselbe Paperless dieselbe Nummer zweimal drucken; es lehnt eine zweite Verbindung zur selben Stelle ab (siehe [Paperless](/de/integrations/paperless/)). Dass zwei verschiedene Adressen zum selben Paperless führen, kann es nicht erkennen; das behältst du im Blick. **Zwei Labelyard-Installationen, die dasselbe Paperless nutzen,** sehen die gedruckten Nummern der anderen nicht: Gib jeder einen eigenen Nummernbereich.
2. **Der Bogentyp und der Drucker.** Angeboten werden nur Seitendrucker, keine Bandgeräte. Der Bogentyp muss QR-Codes erlauben: Ein Typ ohne QR-Codes und ein Typ mit runden Zellen werden für ASN-Etiketten abgewiesen, ebenso ein Etikett, dessen Text nicht in die Zelle passt (siehe [Das Etikett und die Größe der Zelle](#das-etikett-und-die-größe-der-zelle)).
3. **Ein neuer Bogen oder ein angefangener.** *Neuen Bogen vorbereiten* beginnt einen frischen Bogen. Drucke ihn ganz (alle Zellen außer der, die den eigenen Code des Bogens trägt) oder teilweise mit einer Anzahl: Der Rest des Bogens bleibt für später frei. *Angebrochenen Bogen aufbrauchen* nimmt einen angefangenen ASN-Bogen des gewählten Typs und füllt genau seine freien Zellen, der Bogen ist danach voll. Angeboten werden nur ASN-Bögen des gewählten Typs; jeder andere Bogen wird mit `asn_sheet_not_usable` abgewiesen.
4. **Wie die Nummern genommen werden.** *Lücken füllen* oder *Nur nach der höchsten Nummer weiterzählen*; siehe [Freie Nummern](#freie-nummern-lücken-füllen-oder-fortsetzen).

**Die Vorschau** nennt die Nummern, die der Auftrag nehmen würde, als Läufe und offenes Ende, zum Beispiel „20107, 20112, 20118 bis 20121, dann ab 20461“, mit ihrer Anzahl und dem Ende der Liste. Sie reserviert nichts und ist nur ein Rat: Ein anderer Auftrag oder ein Scan in Paperless kann die Nummern ändern, bevor du druckst. Bei einem sehr großen Archiv sagt die Vorschau zuerst, dass sie Paperless noch liest; frage nach einem Moment noch einmal.

**Der Druck** druckt genau die Liste, die du gesehen hast, in der Reihenfolge der Zellen. Er wählt nie von sich aus andere Nummern. Bevor er etwas reserviert, prüft er die Liste zweimal: Er fragt Paperless nach genau diesen Nummern und vergleicht sie dann, in dem Schritt, der die Zellen reserviert, mit dem, was Labelyard selbst hält. Ist eine Nummer deiner Liste nicht mehr frei (Paperless hat sie einem Dokument gegeben, ein anderer Auftrag hält sie, oder der Bogen oder die Serie hat sich geändert), wird der Auftrag mit `asn_preview_stale` abgewiesen und zeigt dir die neue Liste; es wird nichts reserviert, und eine Nummer wird nie stillschweigend ersetzt. Sieh dir die neue Liste an und drucke erneut. Ein abgewiesener Auftrag hinterlässt nichts: keine Zelle, keinen Bogen und keine Nummer. Das gilt auch für einen Auftrag, den der Hub abweist, weil er gerade anhält (`hub_stopping`, siehe [Aktualisieren](/de/admin/upgrades/#was-das-anhalten-macht)): Er fragt die Druckwarteschlange, bevor er Paperless fragt, und einen Bogen, den er schon angelegt hatte, löscht er wieder, wenn nie etwas darauf war. Die laufende Nummer des Bogens wird nicht zurückgegeben: Der nächste Bogen bekommt den nächsten Code, ein abgewiesener Auftrag kann also eine Lücke in den Bogencodes lassen, aber nie denselben Code zweimal.

Der Druck selbst läuft wie jeder andere Bogendruck, über das Netzwerk an den Drucker, mit der Kalibrierung des Schachts und ohne Browser-Dialog. Solange er in der Warteschlange steht, kannst du ihn abbrechen (die Nummern sind dann wieder frei).

**Leere den Papierkorb von Paperless, bevor du eine Serie druckst.** Ein Dokument im Papierkorb behält seine Nummer, bis der Papierkorb geleert wird, aber Paperless meldet es Labelyard nicht. Labelyard zählt die Nummer deshalb als frei und kann sie drucken. Paperless weist die gescannte Seite dann ab: Der Import schlägt fehl, und die Datei bleibt im Ordner für den Import liegen. Markiere eine Nummer, die so scheitert, als **verloren** (nicht *Freigeben*, das würde sie wieder frei machen), dann bietet Labelyard sie nie wieder an. Siehe [Dokumente im Papierkorb von Paperless](/de/integrations/paperless/#dokumente-im-papierkorb-von-paperless).

**Das Präfix.** Paperless liest ein Etikett nur, wenn sein Text mit dem Präfix beginnt, das Paperless erwartet. Der Auftrag wird abgewiesen, wenn das Präfix nicht passt (`asn_prefix_mismatch`), und, wenn Paperless sein Präfix nicht nennt, bis du es einmal bestätigt hast (`asn_prefix_unconfirmed`). Siehe [Die Präfix-Prüfung](#die-präfix-prüfung).

## Die ASN-Seiten

Drei Seiten gehören zu den ASN-Etiketten. Der Eintrag **Paperless-ASN** in der Seitenleiste erscheint, sobald eine Paperless-Verbindung eingerichtet und ein Seitendrucker aktiviert ist; er öffnet die Nummernseite.

- **ASN-Etiketten drucken** (`/asn/print`) ist der Auftrag. Zuerst kommen die Serien, jede mit Verbindung, Bereich und nächster freier Nummer. Eine Serie mit aufgebrauchtem Bereich steht in der Liste, lässt sich aber nicht wählen und nennt den Grund. Eine Verbindung ohne Serie sagt „Zuerst eine Serie anlegen“. Danach wählst du Bogentyp, neuen oder angebrochenen Bogen, Nummerierung und Seitendrucker. Das Feld rechts nennt die Nummern, ihre Anzahl und das Ende der Liste. Es zeichnet den Bogen als Karte: benutzte Zellen, Zellen dieses Auftrags, freie Zellen. Der Knopf nennt, was gedruckt wird. Solange eine Verbindung noch getestet wird, steht dort nur „Verbindung wird geprüft“. Die Seite warnt, wenn zwei Verbindungen auf dasselbe Paperless zeigen oder das Token vielleicht nicht alle Dokumente sieht. Drucken bleibt dann möglich. Antwortet Paperless nicht, sagt die Seite das, und der Drucken-Knopf bleibt aus. Das Bogen-Feld unterscheidet drei Fälle: Es sagt „Bogentypen werden gelesen…“, solange die Liste unterwegs ist, „Die Bogentypen konnten nicht gelesen werden“ mit der Schaltfläche „Erneut versuchen“, wenn die Anfrage scheiterte, und „Kein Bogentyp kann einen QR-Code tragen“ mit einem Link zum Bogenarchiv, wenn der Hub wirklich keinen hat. Eine Anzahl verlangt es in keinem dieser Fälle. Lehnt der Hub eine zu hohe Anzahl ab, sagt das Feld, wie viele Etiketten passen, und bietet diese Zahl an. Ein Bogentyp ohne Zelle für ein Etikett sagt das und bietet keine Anzahl an. Kommt auf einen Druck nie eine Antwort zurück, sagt die Seite, dass der Auftrag vielleicht besteht, auch nach dem Neuladen, und die Warnung bleibt, bis du sagst, was passiert ist: **Es wurde nichts gestartet** oder **Ein Auftrag wurde gestartet**. Sie verweist auf die Seite „Aufträge“ (**Aufträge öffnen**) und nennt als Hilfe die Aufträge, die seit deinem Druck entstanden sind (Zeit, Serie, Anzahl); sie entscheidet nie für dich. Der Drucken-Knopf geht weiter, aber ein Druck fragt zuerst, ob ein weiterer Bogen gedruckt werden soll. Die Vorschau und die Nummern werden neu gelesen, wenn du nach über einer Minute zum Tab zurückkommst. Ein Lesen, das zehn Minuten läuft, wird nicht mehr abgefragt und bietet **Noch einmal fragen** an. Ein Schlüssel unter dem Drucken-Recht sieht keinen Eintrag in der Seitenleiste; öffnet er die Adresse trotzdem, sagt die Seite, dass ein Druck- oder Admin-Schlüssel nötig ist.
- **ASN-Nummern** (`/asn`) zeigt die drei Mengen mit ihren Zahlen, den Nummernstrahl, die gedruckten und nie gescannten Nummern und die verlorenen. Gibt es mehrere Verbindungen oder Serien, wählst du oben eine aus. Nummern, deren Seite du als nicht gedruckt markiert hast, stehen getrennt mit ihrem Grund. **Als verloren markieren** ist der schlichte Knopf und fragt nichts. **Freigeben** verlangt, dass du das Vernichten des alten Etiketts ankreuzt. Nach beiden nennt die Seite Bogen und Zelle der Nummer.
- **ASN-Etikett** (`/asn/label`) zeigt ein Etikett in der Nahansicht mit QR-Code und Text, drei Etiketten in etwa echter Größe, die Werte des Bogens und die Bogenkarte.

**Drücke den Drucken-Knopf nur einmal.** Die Seite sendet je Druck eine Anfrage. Solange die Antwort aussteht, ist der Knopf aus. Kommt die Antwort nie an, sagt die Seite, dass der Auftrag vielleicht existiert, und verweist auf die Aufträge-Seite. Ein neuer Druck fragt dann zuerst **Weiteren Bogen drucken?**: **Weiteren Bogen drucken** sendet ihn noch einmal, **Nicht drucken** sendet nichts. Sieh auf der Aufträge-Seite nach, bevor du antwortest.

## ASN-Bögen bleiben für sich

Ein Bogen, den der ASN-Auftrag gedruckt hat, ist ein **ASN-Bogen**. Er nimmt nur Etiketten vom ASN-Auftrag auf, damit ein Bogen mit nummerierten Etiketten nie mit Grocy-Etiketten, Etiketten aus dem Druck-Eingang oder Etiketten vermischt wird, die du von Hand auf der Eintragsseite druckst.

- **Er steht in der Bogenliste wie jeder andere.** Die Bogenliste und die Bogenseite zeigen ihn mit seinen Feldern und deren Zuständen. Bögen, die du vor dieser Funktion gedruckt hast, sind keine ASN-Bögen und verhalten sich wie bisher.
- **Kein anderer Druck wählt ihn aus.** Die Bogenauswahl der Eintragsseite und des Druck-Eingangs lässt ihn weg, und die Etiketten, die Grocy- und Kept-Lieferungen an einen Bogentyp schicken, gehen auf einen anderen Bogen oder beginnen einen neuen.
- **Ein Druck, der ihn nennt, wird abgelehnt.** Wenn du seinen Code eintippst, einen Link zu ihm öffnest oder ihn scannst, sagt die Seite, dass der Bogen für ASN-Etiketten reserviert ist. Die API antwortet mit `409` und dem Code `sheet_reserved_for_asn` beim Bogendruck, bei seiner Vorschau, beim Bogendruck aus dem Druck-Eingang, bei dessen Vorschau und bei der Wiederholung einer alten Seite. Es wird nichts reserviert und nichts gedruckt.
- **Eine Handmarkierung ist erlaubt.** Du kannst auf einem ASN-Bogen weiterhin ein Feld von Hand als benutzt markieren, zum Beispiel nachdem du ein Etikett abgezogen hast, und es wieder freigeben. Eine Handmarkierung druckt nichts.
- **Sein eigener Code kann gedruckt werden.** Der Code des Bogens selbst, auf der Rückseite des Trägerpapiers oder im Rand, ist kein Etikett einer anderen Quelle und wird gedruckt wie bei jedem Bogen.

Ein ASN-Bogen bleibt ein ASN-Bogen. Ist er aufgebraucht, behalte ihn als Beleg oder verwirf ihn wie jeden Bogen.

## Was mit einer Nummer geschieht

Eine Nummer ist für einen Auftrag reserviert, sobald der Auftrag angelegt wird, damit kein anderer Auftrag sie nimmt. Was danach geschieht, hängt davon ab, was über das Etikett bekannt ist. Jede Seite eines Laufs ist ein eigener Seitenauftrag und entscheidet über ihre eigenen Nummern. Eine Seite, die den Drucker nie erreicht hat, gibt sie frei. Eine Seite, die gesendet wurde, folgt ihrem eigenen Ergebnis. Ein Lauf druckt heute einen Bogen, also eine Seite.

- **Der Auftrag ist abgeschlossen.** Die Nummer ist als gedruckt vermerkt, mit Bogen und Feld.
- **Es wurde nichts gedruckt.** Der Auftrag ist gescheitert, bevor der Drucker die Seite bekam, wurde vor dem Start abgebrochen, oder die Seite hat die Druckwarteschlange nie erreicht. Die Nummer ist sofort wieder frei.
- **Der Hub startet neu, während die Seite in der Warteschlange steht.** Die Seite wird nach dem Neustart gedruckt, im selben Auftrag und mit denselben Nummern, solange ihre Zellen noch für sie gehalten werden. Sind sie es nicht mehr, endet die Seite als gescheitert, ohne zu drucken. Ihre Nummern werden dadurch nicht frei: Der nächste Abgleich des Hubs hält sie als gedruckt, und sie stehen in der Liste der alten Nummern. Gib sie dort frei, sobald du weißt, dass kein Etikett existiert. Ein Neustart reserviert eine Seite nie ein zweites Mal.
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

Dokumente im Papierkorb von Paperless werden nicht gelesen: Ihre Nummern zählen als frei, außer Labelyard hält sie selbst (gedruckt, gesehen oder verloren). Siehe [Dokumente im Papierkorb von Paperless](/de/integrations/paperless/#dokumente-im-papierkorb-von-paperless).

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

Eine Nummer steht außerdem sofort in der Liste, ohne dass die Tage abgewartet werden, wenn du die Felder ihrer Seite als nicht gedruckt aufgelöst hast: Die Felder sind wieder frei, die Nummer aber nicht, denn dein Wort, dass es kein Etikett gibt, ist kein Beweis. Die Zeile sagt „Als nicht gedruckt markiert“ (`reason: reported_not_printed` in der API; die übrigen sagen `not_scanned`). Gib die Nummer frei, nachdem du das Etikett vernichtet hast, oder markiere sie als verloren. Ein Bogen, der aus dem Archiv entfernt wurde, behält den gewöhnlichen Grund „nicht gescannt“, und ein verworfener Bogen folgt seinen Feldern.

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
| `asn_count_above_room` | 422 | Du hast mehr Etiketten angefragt, als auf den Bogen passen. `error_detail.room` ist die größte Zahl, die passt (die Zelle für den Bogencode eines neuen Bogens zählt nicht mit). | Frage so viele oder weniger an, oder wähle einen Bogentyp mit mehr Zellen. |
| `asn_number_taken` | 409 | Du druckst eine fehlgeschlagene Seite noch einmal, und eine ihrer Nummern ist jetzt vom Hub gehalten oder in Paperless vergeben. Es wurde nichts reserviert. | Siehe [Eine fehlgeschlagene Seite noch einmal drucken](#eine-fehlgeschlagene-seite-noch-einmal-drucken). |
| `asn_preview_stale` | 409 | Die Vorschau ist veraltet: Paperless hat eine ihrer Nummern einem Dokument gegeben, ein anderer Auftrag hält sie, die Serie hat sich geändert, oder die Zellen des Bogens haben sich seit der Vorschau geändert (eine Zelle von Hand markiert oder freigegeben, ein anderer Auftrag, eine doppelt gesendete Anfrage). Die Antwort enthält eine frische Vorschau. | Sieh dir die neue Liste an und drucke erneut. |
| `asn_previewed_invalid` | 422 | Die Liste ist keine, wie eine Vorschau sie liefert: ein Wert, der keine ganze Zahl ist, eine Nummer außerhalb des Bereichs der Serie, eine doppelte Nummer oder mehr als 1000 Nummern. Eine Liste, die in Ordnung ist, aber länger oder kürzer als die freien Zellen, ist nicht ungültig, sondern `asn_preview_stale`. | Erstelle eine neue Vorschau. |
| `asn_reading` | 409 | Der Hub liest die Nummern der Serie noch aus Paperless. | Frage gleich noch einmal; die Antwort trägt den Header `Retry-After`. |
| `asn_series_changed` | 409 | Du druckst eine fehlgeschlagene Seite noch einmal, aber ihre Verbindung oder Serie wurde nach dem Druck der Etiketten geändert oder entfernt, oder der Text auf den Etiketten ist nicht mehr der Text ihrer Nummern (Präfix, Kennung, Breite der Nummern oder Bereich haben sich geändert). | Drucke eine neue Seite. |
| `asn_series_exhausted` | 422 | Die Serie hat keine freie Nummer, die diese Art der Nummerierung nehmen kann. Mit `fill_gaps` ist gar nichts frei. Mit `continue` ist über der höchsten Nummer nichts mehr frei, und darunter können noch Lücken frei sein. `error_detail.mode` sagt, welcher Fall es ist. | Erweitere den Bereich oder nimm eine andere Serie; mit `continue` nimm `fill_gaps`, wenn unter der höchsten Nummer noch Lücken frei sind, und fülle sie. |
| `asn_series_short` | 422 | Die Serie hat weniger freie Nummern, als der Auftrag braucht. `error_detail.available` ist, wie viele noch frei sind, und `error_detail.fill`, was der Auftrag verlangt hat. | `count` (neuer Bogen mit Anzahl): frage bis zu `available` Etiketten an. `complete` (ganzer neuer Bogen): bereite stattdessen einen Bogen mit Anzahl vor. `use_up` (ein angefangener Bogen hat keine Anzahl, die du senken könntest): wähle einen Bogen mit weniger freien Zellen oder bereite einen neuen Bogen mit Anzahl vor. Oder erweitere den Bereich. |
| `asn_sheet_full` | 409 | Auf dem Bogen zum Aufbrauchen ist jetzt keine Zelle mehr frei: Jemand hat Zellen markiert, oder eine gleiche Anfrage (ein Doppelklick, ein Wiederholen nach einer verlorenen Antwort) hat ihn zuerst gefüllt. Diese Anfrage hat nichts reserviert. | Wähle einen anderen Bogen oder bereite einen neuen vor. Hast du die Anfrage zweimal gesendet, wird die erste gerade gedruckt. |
| `asn_sheet_not_usable` | 409 | Der Bogen zum Aufbrauchen ist kein aktiver ASN-Bogen des gewählten Bogentyps. | Wähle einen anderen Bogen. |

Die Prüfung der Liste hat zwei Teile. Der Hub fragt Paperless nach genau den Nummern der Liste, außerhalb jeder Sperre. Danach vergleicht er die Liste mit seinen eigenen Aufzeichnungen, innerhalb der Transaktion, in der die Zellen reserviert werden, sodass zwei Aufträge zur selben Zeit nie eine Nummer teilen. Liegen die Nummern zu weit auseinander, um einzeln nachzufragen (mehr als 16 Gruppen von Nummern, die mehr als 1000 auseinanderliegen; ein reifes Archiv erreicht das mit 17 Lücken), nimmt der Hub stattdessen das Lesen des ganzen Bereichs der Serie: ein laufendes oder eines, das vor höchstens einer Minute endete und vor höchstens fünf Minuten begann, und ein neues nur, wenn es keines gibt. Das Lesen eines großen Archivs dauert Minuten, länger, als der Hub auf eine Antwort wartet; die erste Anfrage antwortet deshalb mit `asn_reading` und endet. Frage innerhalb der Minute noch einmal, dann findet die Wiederholung dasselbe Lesen, und Paperless wird einmal gefragt, nicht einmal je Anfrage. Diese Prüfung ist schwächer als die Hauptprüfung: Der Stand ist so alt, wie das Lesen begann (nie mehr als fünf Minuten und nie mehr als eine Minute nach dem Ende des Lesens), eine Nummer, die ein Dokument in den letzten Minuten bekam, kann also fehlen, und Paperless lehnt eine gescannte Seite ab, deren Nummer vergeben ist (der Import schlägt fehl, nichts bleibt verborgen). Ein Bereich mit mehr als 100.000 nummerierten Dokumenten antwortet mit `asn_too_many_documents`, obwohl sich die Nummern einzeln hätten prüfen lassen.

Eines bleibt, das der Hub nicht sehen kann: eine Nummer, die ein Dokument nach der Prüfung und vor dem Einscannen ihres Etiketts bekommt. Paperless selbst weist eine gescannte Seite ab, deren Nummer vergeben ist. Das ist ein fehlgeschlagener Scan, kein stilles Duplikat.

## Eine fehlgeschlagene Seite noch einmal drucken

Eine Seite, die fehlgeschlagen ist oder abgebrochen wurde, lässt sich aus der Auftragsliste noch einmal drucken. Der erneute Druck bringt **dieselben Etiketten auf dieselben Zellen desselben Bogens, mit denselben Nummern**, als neuen Auftrag. Er wählt nie andere Nummern und druckt nie einen Text, den seine Nummer nicht hat. Er prüft in dieser Reihenfolge, und jede Antwort hinterlässt nichts (keine Zelle, keine Nummer, keinen neuen Auftrag):

1. **Was der Hub selbst weiß.** Der Bogen muss noch existieren und darf nicht verworfen sein, und keine Zelle der Seite darf auf deine Bestätigung warten (`cells_unconfirmed`). Öffne die Bogenseite und sag dem Hub für jede dieser Zellen, ob das Etikett herausgekommen ist („gedruckt“) oder nicht („nicht gedruckt“, siehe [Bögen](/de/using/sheets/)); drucke die Seite danach noch einmal. Eine Seite, die aus einem dieser Gründe nicht noch einmal gedruckt werden kann, antwortet mit genau diesem Grund, auch wenn Paperless gerade nicht antwortet: Der Hub fragt Paperless dafür nicht.
2. **Die Serie der Seite.** Die Seite merkt sich ihre Verbindung und ihre Serie. Ist eine von beiden weg, hält der Bereich eine Nummer der Seite nicht mehr, oder ist der Text auf den Etiketten nicht mehr der Text ihrer Nummern (du hast nach dem ersten Druck das Präfix, die Kennung oder die Breite der Nummern geändert), lautet die Antwort `asn_series_changed`. Gespeicherter Text und Nummer gehören zusammen: Der Hub druckt keinen alten Text, den Paperless als andere Nummer oder gar nicht lesen könnte, und druckt auch nicht stillschweigend einen neuen Text auf eine Seite, die mit einem anderen gemacht wurde. Drucke stattdessen eine neue Seite; die Nummern einer Seite, die fehlschlug, bevor etwas gedruckt wurde, sind wieder frei. Hattest du ihre Zellen als „nicht gedruckt“ gemeldet, bleiben ihre Nummern als gedruckt gehalten, bis du sie in der Liste der alten Nummern freigibst; eine neue Vorschau nennt bis dahin andere Nummern. Eine Seite ohne Verbindung und Serie antwortet mit `job_not_retryable`.
3. **Das Präfix.** Dieselben Regeln wie bei einem neuen Auftrag: `asn_prefix_mismatch` und `asn_prefix_unconfirmed`.
4. **Paperless, nach genau den Nummern der Seite.** Eine Nummer, die jetzt ein Dokument trägt, ist `asn_number_taken`. Paperless wird nach genau diesen Nummern jedes Mal neu gefragt; nur wenn sie zu weit auseinanderliegen, um einzeln nachzufragen, nimmt der Hub das Lesen des ganzen Bereichs, dasselbe wie bei einem Auftrag (siehe oben). Antwortet Paperless nicht, lautet die Antwort „Paperless did not answer“ (`integration_lookup_failed`, 502): Nichts wurde reserviert, frag noch einmal. Liest der Hub gerade die Nummern einer großen Serie oder andere Bereiche, lautet die Antwort `asn_reading` oder `asn_busy` mit einem `Retry-After`-Header: Frag in einem Moment noch einmal.
5. **Die Nummern und die Zellen zusammen.** Der Hub hält die Nummern wieder und reserviert die Zellen in einem Schritt, oder keines von beidem. Eine Nummer, die ein anderer Auftrag hält oder die gedruckt, gesehen oder verloren ist, ist `asn_number_taken`; nur eine Nummer, die du freigegeben hast, wird wieder genommen.

Zwei Fälle kommen absichtlich als `asn_number_taken` zurück:

- **Du hast die Zellen als „nicht gedruckt“ gemeldet.** Die Zellen sind wieder frei, aber dein Wort, dass kein Etikett existiert, ist kein Beweis, also bleibt die Nummer gesperrt, als gedruckt vermerkt. Sie steht sofort in der Liste der alten Nummern. Gib sie dort frei, nachdem du das alte Etikett vernichtet hast (oder markiere sie als verloren), und drucke dann eine neue Seite.
- **Ein zweiter erneuter Druck derselben Seite**, während der erste die Zellen und die Nummern hält, wird ebenfalls abgewiesen (`cells_taken` oder `asn_number_taken`). Der erste erneute Druck ist jetzt die Seite.

Eine Seite einer anderen Quelle auf einem ASN-Bogen wird weiterhin mit `sheet_reserved_for_asn` abgewiesen; nur Seiten des ASN-Auftrags werden auf einem ASN-Bogen noch einmal gedruckt. Der erneute Druck läuft auf dem Drucker der fehlgeschlagenen Seite und antwortet mit `printer_disabled`, wenn er ausgeschaltet ist.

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

Markieren als verloren und Freigeben antworten beide mit `{"number", "state", "changed", "sheet_code", "cell"}`, und beide werden protokolliert. Die Freigabe prüft die Bestätigung, bevor sie die Verbindung oder die Nummer nachschlägt; eine unbekannte Verbindung ohne Bestätigung antwortet also mit `422`, nicht mit `404`. Die Fehler haben feste Codes: `asn_number_not_found` (404), `asn_number_state_conflict` (409, mit dem Zustand in `error_detail`), `asn_too_many_documents` (422), `asn_busy` (409), `integration_lookup_failed` (502) und `integration_not_configured` (503). Bei der Nummern-Route behält die 502 ihren festen Text, und ihr `error_detail` ist `{"last_known": …}`: die `fill_gaps`-Antwort der letzten vollständigen Lesung als `numbers` mit ihrer Zeit als `read_at`, oder `null`, wenn es keine gibt (auch bei `mode=continue`).
