---
title: Paperless-ngx
description: Paperless-ngx verbinden, damit Labelyard weiß, welche Archivseriennummern vergeben sind, und Etiketten für Dokumente über die API drucken.
---

Labelyard liest Paperless-ngx für genau eines: die Archivseriennummern (ASN), die Dokumente schon tragen. So bekommt ein neues ASN-Etikett nie eine Nummer, die in Gebrauch ist. Labelyard liest nur. Es schreibt nie nach Paperless und liest weder Inhalt, Titel, Korrespondent noch Schlagwörter eines Dokuments.

Für Paperless-ngx hat Labelyard kein Such-Plugin: Es gibt keine Suche und keine Eintragsseite für Dokumente. Etiketten für Dokumente druckst du über die API des Hubs.

## Paperless verbinden

1. Leg in Paperless ein API-Token für einen Benutzer an, der **jedes Dokument sieht**. Paperless kennt keine Tokens nur zum Lesen: Ein Token trägt alle Rechte seines Benutzers, und die Dokumentenliste zeigt nur die Dokumente, die dieser Benutzer sehen darf. In der Praxis heißt das: ein Superuser. Ein Benutzer, der nicht jedes Dokument sieht, lässt Nummern frei aussehen, die in Gebrauch sind. Labelyard schickt nur lesende Anfragen (`GET`).
2. Öffne **Einstellungen > Integrationen > Paperless**, trag die Adresse von Paperless ein, so wie du sie im Browser öffnest (ein angehängtes `/api` wird entfernt), dazu das Token, und teste die Verbindung. Oder setz `LABELYARD_PAPERLESS_URL` und `LABELYARD_PAPERLESS_TOKEN`.

Das Token gehört zu der Adresse, mit der es gespeichert wurde: Ändert sich die Adresse, gib das Token neu ein. Es wird nie angezeigt, protokolliert oder in einen Fehler geschrieben. Kann Labelyard beweisen, dass der Benutzer nicht jedes Dokument sieht, warnt es.

## Was Labelyard liest

| Was | Wozu |
|---|---|
| Die Archivseriennummer jedes Dokuments, das eine hat | Um zu wissen, welche Nummern vergeben sind |
| Die höchste Nummer, auch innerhalb des Bereichs einer Serie | Um nach der höchsten Nummer weiterzuzählen |
| Die Nummer, die Paperless als Nächste vergeben würde | Als Gegenprobe der höchsten Nummer |
| Das Barcode-Präfix, wenn das Token die Konfiguration von Paperless ansehen darf | Um zu prüfen, ob das Präfix des Etiketts passt |
| Ob der Benutzer jedes Dokument sieht | Um vor einem Token zu warnen, bei dem das nicht so ist |

Mehr wird nicht gelesen. Die Nummern werden jedes Mal live gelesen, wenn freie Nummern bestimmt werden. Labelyard verwendet sie 30 Sekunden lang weiter, vom Beginn des Lesens an gezählt; bei der Wiederverwendung sind sie also nie älter. Labelyard speichert keine Dokumentdaten. Das Lesen von 100.000 Nummern dauert über eine Minute und läuft weiter, auch wenn die Anfrage, die es gestartet hat, aufgibt.

Labelyard liest höchstens 100.000 Dokumente mit Nummer. Bei mehr bricht das Lesen mit einer klaren Meldung ab, statt mit einer unvollständigen Liste weiterzuarbeiten. Labelyard liest in Schritten zu 1.000, jeder beginnt nach der letzten gesehenen Nummer; ein Dokument, das während des Lesens hinzukommt oder gelöscht wird, verschiebt nichts. Das Lesen ist kein Schnappschuss: Eine Nummer, die ein Dokument während des Lesens bekommt, kann übersehen werden. Das fangen die Aufzeichnungen von Labelyard über die gedruckten Nummern ab, und Paperless, das eine gescannte Seite mit einer vergebenen Nummer abweist.

## Die ASN-Einstellungen

Diese Einstellungen beschreiben die Paperless-Verbindung **default**. Weitere Verbindungen tragen ihr eigenes Präfix und ihre eigene Tageszahl.

| Einstellung | Standard | Bedeutung |
|---|---|---|
| ASN-Präfix | `ASN` | Der Text vor der Nummer im Barcode. Er muss zu `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX` von Paperless passen (oder zum Präfix, das im Paperless-Admin gesetzt ist). Ein bis 32 sichtbare Zeichen, kein Leerzeichen. |
| Tage, bis eine Nummer als nicht gescannt gilt | 30 | Eine gedruckte Nummer, die Paperless nach so vielen Tagen nicht gesehen hat, wird als nicht gescannt aufgelistet (1 bis 3650). |

Die Nullen vor der Nummer gehören zu einer Serie, nicht zu diesen Einstellungen.

## Dokumente im Papierkorb von Paperless

Ein Dokument im Papierkorb von Paperless behält seine Nummer, bis der Papierkorb geleert wird (standardmäßig nach 30 Tagen, `PAPERLESS_EMPTY_TRASH_DELAY`). Labelyard liest den Papierkorb nicht und kann eine solche Nummer deshalb wieder anbieten. Paperless weist eine gescannte Seite mit dieser Nummer dann ab: Der Import schlägt fehl, und die Datei bleibt im Ordner für den Import liegen.

Leere den Papierkorb von Paperless, bevor du eine Serie druckst. Eine Nummer, die so scheitert, markierst du als verloren; dann wird sie nie wieder angeboten.

## Ein Etikett drucken

1. Leg in Labelyard dafür einen API-Schlüssel mit dem Bereich `print` an (siehe [API-Schlüssel](/de/admin/api-keys/)).
2. Text und QR-Inhalt schickst du selbst in `data`:

```bash
curl -X POST https://labelyard.example.com/api/v1/print \
  -H "X-Label-Hub-Key: lh_..." -H "Content-Type: application/json" \
  -d '{"content_type": "qr_one_line",
       "data": {"title": "ASN 000123", "primary_id": "ASN000123",
                "qr_payload": "ASN000123"}}'
```

Die Antwort enthält die Auftrags-ID; wie du ihr folgst, zeigt die [Druckwarteschlange](/de/using/queue/). Für viele Etiketten auf einmal auf einen Bogen siehe die Bogen-Endpunkte in der [API-Referenz](/de/developers/api/).
