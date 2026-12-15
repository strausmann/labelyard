---
title: Kept
description: Labelyard mit der Hausinventur Kept verbinden, um Kisten, Orte und Dinge zu finden und ihre Etiketten zu drucken, nur lesend.
---

[Kept](https://keptinventory.info) ist eine selbst gehostete Inventur für dein Zuhause. Labelyard verbindet sich als Integration damit: Es liest Kept, um eine Kiste, einen Ort oder ein Ding zu finden und zu zeigen, woran man es erkennt, und druckt das Etikett. Labelyard liest Kept nur. Es schreibt nie hinein: Kein Etikett wird als gedruckt markiert, keine Notiz angelegt, nichts verschoben.

## Kept verbinden

1. Leg in Kept ein persönliches Token mit dem Bereich **read** an.
2. Öffne in Labelyard **Einstellungen > Integrationen > Kept**, trag die Adresse von Kept ein, so wie du sie im Browser öffnest (zum Beispiel `https://kept.example.invalid`), dazu das Token, und teste die Verbindung. Oder setz `LABELYARD_KEPT_URL` und `LABELYARD_KEPT_TOKEN`.
3. Trag die **Öffentliche Webadresse** von Kept ein, die Adresse, die Leute öffnen und scannen. Der QR-Code eines Kept-Etiketts ist `<öffentliche Webadresse>/l/<Code>`, ein Telefon, das ihn scannt, öffnet also den Eintrag in Kept. Ohne sie wird kein Kept-Etikett gedruckt: Der Hub druckt nie die Basisadresse, die oft intern ist und auf dem Telefon nicht aufgeht. Siehe [Öffentliche Webadresse](/de/integrations/#öffentliche-webadresse).

Das Token gehört zu der Adresse, mit der es gespeichert wurde: Ändert sich die Adresse, gib das Token neu ein. Es wird nie angezeigt, protokolliert oder in einen Fehler geschrieben.

## Was ein Kept-Eintrag ist

Kept gibt jedem Ding und jedem Ort eine dauerhafte Kurz-ID aus sechs Zeichen, in zwei Dreiergruppen gedruckt (`7KQ-4MZ`). Labelyard kennt drei Arten:

| Art | Was es ist |
|---|---|
| **Ort** | Ein Raum, ein Regal, eine Schublade. |
| **Behälter** | Ein Ding, das andere Dinge enthält, etwa eine Kiste. |
| **Ding** | Alles andere. |

Um einen Eintrag zu finden, tipp oder scanne eines davon:

- die Kurz-ID, in beliebiger Schreibweise und mit oder ohne Bindestrich (`7KQ-4MZ`, `7kq4mz`);
- einen Etikettenlink, `/l/<Code>` auf einem beliebigen Host (der Host spielt keine Rolle);
- die Adresse eines Dings (`/t/<ID>`) oder eines Orts (`/p/<ID>`) in Kept.

Einträge findest du auch über Name, Marke, Seriennummer, Ort oder Alias; die Suche macht Kept, und jedes Wort muss passen. Orte kommen zuerst, dann die Dinge.

## Was eine Abfrage zeigt

Eine Abfrage und die Eintragsseite zeigen Namen, Kurz-ID, wo der Eintrag liegt (sein Ortspfad) und bei einem Ding Marke, Modell, Schlagwörter und Zustand. Ein Behälter zeigt auch, wie viele Dinge er enthält. Ein Ort zeigt, wie viele Dinge und Orte er enthält. Das Bild des Eintrags erscheint, wenn Kept eines hat und es unter der eigenen Adresse von Kept liegt; ein Bild auf einem anderen Host (einem Objektspeicher) wird nicht gezeigt.

Eine Trefferzeile zeigt Art, Name, Ortspfad, Schlagwörter und Zustand. Marke und Modell stehen auf der Eintragsseite.

Kept zeigt, wem ein Ding gehört oder wer es geliehen hat. Labelyard liest das nicht: Kein Personenname erreicht den Hub.

Aus einem Skript löst `GET /api/v1/lookup/kept/{id}` einen Eintrag auf und `GET /api/v1/lookup/kept?q=…` listet oder sucht. Siehe die [API-Referenz](/de/developers/api/).

## Die Etiketten

Alle drei Arten drucken auf der QL-Endlosrolle mit 62 mm, im Layout `compact` und mit dem Inhaltstyp **QR-Code mit drei Zeilen**, etwa 62 × 17 mm.

| Art | Zeile 1 (groß) | Zeile 2 (mittel) | Zeile 3 (klein) | Kopien |
|---|---|---|---|---|
| **Behälter** | Der Name | Marke und Modell. Ein führendes „Box " und eine Größe in Klammern wie „(14 × 18 × 10 cm)" entfallen. | `Kept 7KQ-4MZ` | 2 |
| **Ort** | Der Name | Der Pfad des Orts | `Kept 3PD-8RX` | 1 |
| **Ding** | Der Name | `In <Behälter oder Ort>` | `Kept 9AB-CDE` | 1 |

Eine Kiste bekommt zwei Kopien, eine für jede Seite. Der Ort fehlt auf dem Behälteretikett mit Absicht: Kisten wandern, und der QR-Code öffnet immer den aktuellen Ort in Kept. Ein Ding zeigt seinen Ort, weil man danach sucht; Marke und Modell druckt es nicht. Fehlt einer Zeile der Inhalt (eine Kiste ohne Marke und Modell, ein Ding ohne Ort, ein Eintrag ohne Code), rückt die nächste auf, und das Etikett hat zwei oder eine Zeile.

Ohne Öffentliche Webadresse druckt Labelyard kein Kept-Etikett und antwortet mit `web_address_required` (422), das Etikett nennt die Einstellung.

Format und Kopien je Art sind Einstellungen (`integrations.kept.label.<Art>.content_type`, `.layout_preset`, `.orientation`, `.copies`); der Druckdialog startet damit: Layout, Anordnung und Anzahl der Kopien sind für die Art des Eintrags vorgewählt (zwei Kopien für eine Kiste, eine für einen Ort oder ein Ding), und du kannst jeden Wert für diesen Druck ändern. Unter der Vorschau zeigt der Dialog, woher jede Zeile des Etiketts kommt, sodass du ein Etikett prüfen kannst, ohne Kept zu öffnen. Fehlt die öffentliche Webadresse, sagt der Dialog das, bevor du Drucken drückst: Er nennt die Einstellung, verlinkt sie und bietet keinen Druck an, bis die Adresse gesetzt ist.

Labelyard markiert in Kept nie ein Etikett als gedruckt, Kept bietet den Eintrag also weiter unter „Ungedruckte drucken" an.

Ein API-Schlüssel von Labelyard erlaubt standardmäßig 60 Anfragen pro Minute, und ein Druckaufruf ist eine Anfrage. Ein Massendruck von Kept-Etiketten aus einem Skript bleibt unter diesem Limit oder nimmt einen Schlüssel mit höherem (siehe [API-Schlüssel](/de/admin/api-keys/)).

## Drucken aus Kept über die API

Kept kann auch die API von Labelyard aufrufen und seine Etiketten dort drucken; das ist die Gegenrichtung und braucht kein Plugin.

1. Leg in Labelyard für Kept einen API-Schlüssel mit dem Bereich `print` an. Beschränk ihn auf die Drucker, die Kept nutzen soll (siehe [API-Schlüssel](/de/admin/api-keys/)).
2. Trag in Kept die Adresse des Hubs und diesen Schlüssel ein. Wo, zeigt die Dokumentation von Kept.

Laufen beide im selben Docker-Stack, erreicht Kept den Hub unter `http://labelyard:8000`, ohne über den Reverse Proxy zu gehen; der Schlüssel ist alles, was es braucht. Der Schlüssel braucht den Bereich `print`; mit `read` werden die Druckaufrufe abgelehnt. Ein Auftrag aus Kept erscheint auf der Seite **Aufträge** wie jeder andere, mit seiner Herkunft.

## Was du prüfen solltest

- Der Verbindungstest meldet **Zugriff verweigert**, wenn das Token falsch ist oder den Bereich `read` nicht hat, und **Nicht erreichbar**, wenn Kept nicht antwortet.
- Kept begrenzt ein Token auf 120 Lesezugriffe pro Minute. Eine lange Liste oder eine große Suche braucht mehrere davon.
