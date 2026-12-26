---
title: Paperless-ngx
description: Paperless-ngx verbinden und ASN-Etiketten für deine Dokumente drucken, mit Nummern, die noch nicht in Gebrauch sind.
---

Labelyard liest Paperless-ngx für genau eines: die Archivseriennummern (ASN), die Dokumente schon tragen. So bekommt ein neues ASN-Etikett nie eine Nummer, die in Gebrauch ist. Labelyard liest nur. Es schreibt nie nach Paperless und liest weder Inhalt, Titel, Korrespondent noch Schlagwörter eines Dokuments.

Für Dokumente nimmst du die [ASN-Seiten](/de/using/asn-labels/): Verbinde Paperless, leg eine Serie an und drucke dann einen Bogen mit nummerierten Etiketten. Die Seiten wählen freie Nummern und merken sich jede gedruckte. Für Paperless-ngx hat Labelyard kein Such-Plugin: Es gibt keine Suche und keine Eintragsseite für Dokumente.

## Paperless verbinden

1. Leg in Paperless ein API-Token für einen Benutzer an, der **jedes Dokument sieht**. Paperless kennt keine Tokens nur zum Lesen: Ein Token trägt alle Rechte seines Benutzers, und die Dokumentenliste zeigt nur die Dokumente, die dieser Benutzer sehen darf. In der Praxis heißt das: ein Superuser. Ein Benutzer, der nicht jedes Dokument sieht, lässt Nummern frei aussehen, die in Gebrauch sind. Labelyard schickt nur lesende Anfragen (`GET`).
2. Öffne **Einstellungen > Integrationen > Paperless**, trag die Adresse von Paperless ein, so wie du sie im Browser öffnest (ein angehängtes `/api` wird entfernt), dazu das Token, und teste die Verbindung. Oder setz `LABELYARD_PAPERLESS_URL` und `LABELYARD_PAPERLESS_TOKEN`.

Das Token gehört zu der Adresse, mit der es gespeichert wurde: Ändert sich die Adresse, gib das Token neu ein. Es wird nie angezeigt, protokolliert oder in einen Fehler geschrieben. Kann Labelyard beweisen, dass der Benutzer nicht jedes Dokument sieht, warnt es.

## Verbindungen und Serien

Labelyard kann mehrere Paperless-Instanzen nutzen. Jede ist eine **Verbindung** mit eigener Adresse, eigenem Token, eigenem Präfix und eigenem Nummernraum. Die Verbindung **default** ist die aus den Einstellungen oben. Weitere legst du unter **Einstellungen > Integrationen > Paperless** an: Name, Adresse, Token und Präfix, danach testest du sie.

**Jede Verbindung muss ein anderes Paperless sein.** Labelyard hält die Nummern jeder Verbindung getrennt, deshalb könnten zwei Verbindungen auf dasselbe Paperless dieselbe Nummer zweimal drucken. Labelyard lehnt eine zweite Verbindung ab, die auf dieselbe Stelle zeigt wie eine andere, default eingeschlossen. Es vergleicht Host, Port und Pfad und ignoriert, wie sie geschrieben sind:

- das Schema (`http` oder `https`) und die Groß- und Kleinschreibung des Hostnamens;
- einen Punkt am Ende des Hostnamens, die Schreibweise einer IPv6-Adresse und einen internationalisierten Hostnamen gegen seine `xn--`-Form;
- die Schreibweise einer IPv4-Adresse (`127.1`, `2130706433` und `0x7f.0.0.1` sind `127.0.0.1`) und eine IPv4-abgebildete IPv6-Adresse (`::ffff:127.0.0.1`);
- den Standardport des Schemas, mit oder ohne Portangabe: 80 für `http` und 443 für `https` (`https://host:80` ist eine andere Stelle als `https://host`);
- prozentkodierte Buchstaben und Ziffern im Pfad, `/./` und `/../`, einen Schrägstrich am Ende und ein angehängtes `/api`.

Labelyard warnt an beiden Verbindungen, wenn eine Änderung der Einstellungen die Adresse von default einer anderen Verbindung gleich macht. Blockiert wird dann nichts. Es kann nicht erkennen, dass ein anderer DNS-Name oder eine IP-Adresse zum selben Paperless führt: Das prüfst du selbst.

**Zwei Labelyard-Installationen, die dasselbe Paperless nutzen,** sehen die gedruckten Nummern der anderen nicht. Gib jeder in ihrer Serie einen eigenen Nummernbereich, oder nimm nur eine davon.

Labelyard verwaltet höchstens 20 Verbindungen neben default und höchstens 16 Serien je Verbindung.

Die Verbindung default hat einen Namen, den du wählen kannst (die Einstellung **Name**, siehe unten). Intern heißt sie weiter `default`.

Eine Verbindung druckt über **Serien**. Eine Serie hat einen Namen, eine Kennung, einen Nummernbereich und eine Zahl von Stellen. Eine Verbindung ohne Serie kann nicht drucken: Leg zuerst eine Serie an.

| Feld | Regel |
|---|---|
| Kennung | Bis zu acht Buchstaben von A bis Z, oder leer. Du kannst Kleinbuchstaben tippen; Labelyard speichert Großbuchstaben. Keine Ziffer: Paperless liest jede Ziffer nach dem Präfix als Teil der Nummer. |
| Bereich | Von 1 bis 4294967295. Eine Serie nimmt Nummern nur aus ihrem Bereich. Bereiche einer Verbindung überlappen nie, auch nicht an den Enden. Bereiche verschiedener Verbindungen dürfen gleich sein. |
| Stellen | 3 bis 10 Stellen. Die Nummer wird mit Nullen auf diese Breite aufgefüllt. |

Eine Serie kannst du später ändern: Eine neue Kennung behält alle gedruckten Nummern. Ein neuer Bereich wird abgelehnt, wenn er eine gedruckte Nummer ausschließt. Überlappt ein Bereich eine andere Serie, nennt die Meldung diese Serie und ihren Bereich.

Eine Serie lässt sich löschen, wenn alle ihre Nummern freigegeben sind. Labelyard entfernt diese freigegebenen Nummern mit. Eine Serie mit einer Nummer, die reserviert, gedruckt, gesehen oder verloren ist, lässt sich nicht löschen. Eine Verbindung mit Serien lässt sich nicht entfernen. Änderst du die Adresse einer Verbindung auf ein anderes Paperless oder entfernst du sie, verfällt auch ihre Bestätigung des Präfixes.

### Die Einstellungsseite

**Einstellungen > Integrationen > Paperless** ist für Admins. Sie zeigt jede Verbindung in einem eigenen Feld: den Namen, das Präfix, den Zustand und darunter die Serien der Verbindung.

- **Zustand.** Das Abzeichen zeigt Verbunden, Nicht erreichbar, Zugriff verweigert oder Verbindungsfehler. Solange Labelyard noch kein Ergebnis hat, steht dort **Wird geprüft**, und die Seite fragt von selbst noch einmal. **Verbindung testen** unten testet jede Verbindung. Ist ein Formular offen, testet es die Verbindung dieses Formulars mit den Werten, die du getippt hast.
- **Hinweise.** Ein Hinweis im Feld sagt, wenn das Token womöglich nicht jedes Dokument sieht und wenn eine andere Verbindung auf dasselbe Paperless zeigt. Drucken bleibt möglich.
- **Token.** Das Feld ist nur zum Schreiben da. Es beginnt leer, sagt, ob ein Token gespeichert ist, und ist nach dem Speichern wieder leer. Änderst du die Adresse einer Verbindung, fragt das Formular erneut nach dem Token, denn Labelyard schickt ein Token nur an die eigene Adresse. Das Feld nennt es „Token (versiegelt), der Hub liest nur“. Paperless kennt kein Token nur zum Lesen. Deshalb liest Labelyard mit einem gewöhnlichen Token eines Benutzers, der alle Dokumente sieht.
- **Verbindungen.** **Paperless-Verbindung hinzufügen** öffnet ein Formular mit Name, Adresse, Token, Zeitlimit, Präfix und den Tagen, nach denen eine gedruckte Nummer als nicht gescannt gilt. Labelyard leitet aus dem Namen einen festen internen Schlüssel ab und ändert ihn nie. Die Verbindung default öffnet sich im selben Formular, mit den Einstellungen, die unten beschrieben sind. Ein Wert, den der Container setzt, erscheint gesperrt.
- **Serien.** **Serie hinzufügen** und **Bearbeiten** öffnen unter der Liste ein Formular mit Name, Kennung, erster und letzter Nummer und Stellen. Eine Ziffer in der Kennung wird beim Tippen angezeigt. Bereich und Überschneidung prüft Labelyard beim Speichern, und die Meldung nennt die andere Serie und ihren Bereich. **Sieht so aus** zeigt den Text des 107. Etiketts, so wie Labelyard ihn baut.
- **Speichern.** Die Leiste unten speichert das offene Formular. Verlässt du die Seite mit ungespeicherten Änderungen, fragt sie vorher. Öffnest du ein anderes Formular, während eines Änderungen hat, fragt sie ebenfalls. Nach einer Ablehnung springt der Fokus in das erste Feld mit einer Meldung. Ein gespeichertes Formular schließt sich mit „Gespeichert“.
- **Ein Speichern ohne Antwort.** Bricht das Netz beim Speichern ab, sagt das Formular, dass der Eintrag vielleicht gespeichert wurde, liest die Liste noch einmal und vergleicht sie mit dem, was du getippt hast. Steht der Eintrag dort, schließt sich das Formular mit „Gespeichert. Der Server hatte nicht geantwortet“. Steht er nicht dort, bleibt das Formular mit allem offen, was du getippt hast, das Token eingeschlossen, und sagt es dir. Ein zweites **Speichern** legt nie von selbst eine zweite Verbindung oder Serie an: Es sieht zuerst in die Liste.
- **Zwei Admins.** Bevor ein Speichern ein Feld überschreibt, liest Labelyard den Eintrag noch einmal. Hat jemand anderes genau dieses Feld geändert, seit du das Formular geöffnet hast, sagt es, was das Feld jetzt ist, und schickt deine Änderung erst, wenn du noch einmal auf **Speichern** drückst. Ein Feld, das du nicht angefasst hast, wird nie geschickt, die Änderung eines anderen Admins dort bleibt also stehen. Wurde der Eintrag inzwischen gelöscht, sagt das Formular es und schließt sich ohne Rückfrage.
- **Löschen.** Labelyard fragt zuerst und nennt, was verschwindet. Eine Serie mit Nummern in Gebrauch lässt sich nicht löschen. Die Meldung sagt das und verweist auf die Nummernseite. Eine Verbindung mit Serien lässt sich auch nicht löschen: Lösche zuerst ihre Serien. Die Verbindung default bleibt.

Eine neue Kennung, neue Stellen oder ein neues Präfix gelten für Etiketten, die ab dann gedruckt werden. Bereits gedruckte Etiketten behalten ihren Text. Eine fehlgeschlagene Seite eines älteren Auftrags lässt sich nach der Änderung nicht mehr erneut drucken (`asn_series_changed`): Drucke eine neue Seite.

### Der Zustand einer Verbindung

Labelyard testet jede Verbindung im Hintergrund. Eine Liste oder ein Speichern zeigt **Wird geprüft**, bis das Ergebnis da ist; frag nach einem Moment noch einmal. Ein langsames Paperless hält Labelyard nie auf. Je Verbindung läuft ein Test zur Zeit, egal wie viele die Liste ansehen. Er läuft weiter, wenn eine Seite geschlossen wird. Ein Ergebnis gilt eine Minute lang.

### Der Text des Etiketts

Text und QR-Code lauten `<Präfix>-<Kennung>-<Nummer>`, ohne Kennung `<Präfix><Nummer>`. Beim Präfix `ASN`, der Kennung `GEM`, dem Bereich ab 20001 und 5 Stellen lautet das 107. Etikett `ASN-GEM-20107`. Ohne Kennung lautet dieselbe Nummer `ASN20107`. Paperless schneidet das Präfix ab, entfernt alles, was keine Ziffer ist, und liest den Rest als Nummer. Die Bindestriche schaden also nicht, und eine Kennung enthält nie eine Ziffer.

Änderst du die Adresse einer Verbindung, gibst du ihr Token neu ein. Das Token ist in der Praxis ein Superuser-Token von Paperless: Labelyard zeigt es nie, protokolliert es nie und schreibt es nie in einen Fehler.

## Was Labelyard liest

| Was | Wozu |
|---|---|
| Die Archivseriennummer jedes Dokuments, das eine hat | Um zu wissen, welche Nummern vergeben sind |
| Die höchste Nummer, auch innerhalb des Bereichs einer Serie | Um nach der höchsten Nummer weiterzuzählen |
| Die Nummer, die Paperless als Nächste vergeben würde | Als Gegenprobe der höchsten Nummer |
| Das Barcode-Präfix, wenn das Token die Konfiguration von Paperless ansehen darf | Um zu prüfen, ob das Präfix des Etiketts passt |
| Ob der Benutzer jedes Dokument sieht | Um vor einem Token zu warnen, bei dem das nicht so ist |

Mehr wird nicht gelesen. Die Nummern werden jedes Mal live gelesen, wenn freie Nummern bestimmt werden. Labelyard verwendet sie 30 Sekunden lang weiter, vom Beginn des Lesens an gezählt. Dauert das Lesen länger, gilt das Ergebnis weiter, solange eine Seite danach fragt, höchstens zehn Minuten, damit eine Seite, die darauf gewartet hat, es auch bekommt. Vor jedem Druck werden die Nummern noch einmal live geprüft. Labelyard speichert keine Dokumentdaten. Das Lesen von 100.000 Nummern dauert über eine Minute und läuft weiter, auch wenn die Anfrage, die es gestartet hat, aufgibt.

Labelyard liest höchstens 100.000 Dokumente mit Nummer. Bei mehr bricht das Lesen mit einer klaren Meldung ab, statt mit einer unvollständigen Liste weiterzuarbeiten. Labelyard liest in Schritten zu 1.000, jeder beginnt nach der letzten gesehenen Nummer; ein Dokument, das während des Lesens hinzukommt oder gelöscht wird, verschiebt nichts. Das Lesen ist kein Schnappschuss: Eine Nummer, die ein Dokument während des Lesens bekommt, kann übersehen werden. Das fangen die Aufzeichnungen von Labelyard über die gedruckten Nummern ab, und Paperless, das eine gescannte Seite mit einer vergebenen Nummer abweist.

## Die ASN-Einstellungen

Diese Einstellungen beschreiben die Paperless-Verbindung **default**. Weitere Verbindungen tragen ihren eigenen Namen, ihr eigenes Präfix und ihre eigene Tageszahl.

| Einstellung | Standard | Bedeutung |
|---|---|---|
| Name | `Paperless` | Der Name der Verbindung default in Listen, 1 bis 64 Zeichen, die Grenze für den Namen jeder anderen Verbindung. |
| ASN-Präfix | `ASN` | Der Text vor der Nummer im Barcode. Er muss zu `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX` von Paperless passen (oder zum Präfix, das im Paperless-Admin gesetzt ist). Ein bis 32 sichtbare Zeichen, kein Leerzeichen. |
| Tage, bis eine Nummer als nicht gescannt gilt | 30 | Eine gedruckte Nummer, die Paperless nach so vielen Tagen nicht gesehen hat, wird als nicht gescannt aufgelistet (1 bis 3650). |

Die Nullen vor der Nummer gehören zu einer Serie, nicht zu diesen Einstellungen.

## Dokumente im Papierkorb von Paperless

Ein Dokument im Papierkorb von Paperless behält seine Nummer, bis der Papierkorb geleert wird (standardmäßig nach 30 Tagen, `PAPERLESS_EMPTY_TRASH_DELAY`). Paperless meldet ein solches Dokument nicht, und Labelyard liest den Papierkorb nicht. Die Nummer zählt deshalb als frei, und Labelyard kann sie wieder anbieten. Paperless weist eine gescannte Seite mit dieser Nummer dann ab: Der Import schlägt fehl, und die Datei bleibt im Ordner für den Import liegen. Eine Nummer, die Labelyard selbst hält (gedruckt, gesehen oder verloren), bleibt belegt.

Leere den Papierkorb von Paperless, bevor du eine Serie druckst. Eine Nummer, die so scheitert, markierst du als **verloren**; dann wird sie nie wieder angeboten. Nimm dafür nicht *Freigeben*: Das würde sie wieder frei machen, weil Paperless das Dokument nicht meldet.

## Ein einzelnes Etikett über die API drucken

Für eigene Skripte. **Dieser Druck merkt sich keine Nummer:** Labelyard reserviert sie nicht, die ASN-Seiten können dieselbe Nummer also noch einmal drucken. Zum Nummerieren von Dokumenten nimm die [ASN-Seiten](/de/using/asn-labels/).

1. Leg in Labelyard dafür einen API-Schlüssel mit dem Bereich `print` an (siehe [API-Schlüssel](/de/admin/api-keys/)).
2. Text und QR-Inhalt schickst du selbst in `data`. Nimm eine Nummer, die keine Serie nutzt:

```bash
curl -X POST https://labelyard.example.com/api/v1/print \
  -H "X-Label-Hub-Key: lh_..." -H "Content-Type: application/json" \
  -d '{"content_type": "qr_one_line",
       "data": {"title": "ASN 000123", "primary_id": "ASN000123",
                "qr_payload": "ASN000123"}}'
```

Die Antwort enthält die Auftrags-ID; wie du ihr folgst, zeigt die [Druckwarteschlange](/de/using/queue/). Für viele ASN-Etiketten auf einmal auf einen Bogen nimm die [ASN-Seiten](/de/using/asn-labels/).
