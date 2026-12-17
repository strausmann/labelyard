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

Alle drei Arten drucken auf der QL-Endlosrolle mit 62 mm, im Layout `compact` und mit dem Inhaltstyp **QR-Code mit drei Zeilen**, etwa 62 × 17 mm (der Stil Classic; eine Installation ohne frühere Kept-Einstellungen startet mit dem Stil `kept`).

| Art | Zeile 1 (groß) | Zeile 2 (mittel) | Zeile 3 (klein) | Kopien |
|---|---|---|---|---|
| **Behälter** | Der Name | Marke und Modell. Ein führendes „Box " und eine Größe in Klammern wie „(14 × 18 × 10 cm)" entfallen. | `Kept 7KQ-4MZ` | 2 |
| **Ort** | Der Name | Der Pfad des Orts | `Kept 3PD-8RX` | 1 |
| **Ding** | Der Name | Der volle Ortspfad, z. B. `UG › Büro`; zwei Zeilen, wenn das Ding keinen Ort hat | `Kept 9AB-CDE` | 1 |

Eine Kiste bekommt zwei Kopien, eine für jede Seite. Der Ort fehlt auf dem Behälteretikett mit Absicht: Kisten wandern, und der QR-Code öffnet immer den aktuellen Ort in Kept. Ein Ding zeigt seinen Ort, weil man danach sucht; Marke und Modell druckt es nicht. Fehlt einer Zeile der Inhalt (eine Kiste ohne Marke und Modell, ein Ding ohne Ort, ein Eintrag ohne Code), rückt die nächste auf, und das Etikett hat zwei oder eine Zeile.

Ohne Öffentliche Webadresse druckt Labelyard kein Kept-Etikett und antwortet mit `web_address_required` (422), das Etikett nennt die Einstellung.

Stil, Richtung und Kopien je Art sind Einstellungen (`integrations.kept.label.<Art>.style`, `.orientation` (`auto`, `across` oder `along`) und `.copies`). Der Stil **Classic** ist das Etikett der Version 1.9.0-rc.2: Er zeichnet mit den beiden Werten `.classic_content_type` und `.classic_layout_preset` (früher `.content_type` und `.layout_preset`), die kein anderer Stil liest. Eine Installation, die Kept schon benutzte, stellt das Update auf Classic um, mit dem gespeicherten Inhaltstyp, Layout und der gespeicherten Richtung, sodass sich kein gedrucktes Etikett ändert; eine neue Installation startet mit dem Stil `kept`. Druckregeln und der Standard der Kept-Quelle werden im selben Schritt auf Classic umgestellt. Der Druckdialog startet mit den Einstellungen: Stil, Richtung und Anzahl der Kopien sind für die Art des Eintrags vorgewählt (zwei Kopien für eine Kiste, eine für einen Ort oder ein Ding), und du kannst jeden Wert für diesen Druck ändern. Unter der Vorschau zeigt der Dialog, woher jede Zeile des Etiketts kommt, sodass du ein Etikett prüfen kannst, ohne Kept zu öffnen. Fehlt die öffentliche Webadresse, sagt der Dialog das, bevor du Drucken drückst: Er nennt die Einstellung, verlinkt sie und bietet keinen Druck an, bis die Adresse gesetzt ist.

Labelyard markiert in Kept nie ein Etikett als gedruckt, Kept bietet den Eintrag also weiter unter „Ungedruckte drucken" an.

Ein API-Schlüssel von Labelyard erlaubt standardmäßig 60 Anfragen pro Minute, und ein Druckaufruf ist eine Anfrage. Ein Massendruck von Kept-Etiketten aus einem Skript bleibt unter diesem Limit oder nimmt einen Schlüssel mit höherem (siehe [API-Schlüssel](/de/admin/api-keys/)).

## Etiketten von Kept empfangen

Kept kann ein Etikett an Labelyard schicken, sobald jemand in Kept bei einem Ding, einer Kiste oder einem Ort auf **Print** drückt. Labelyard prüft die Signatur, wendet deine [Druckregeln](/de/using/print-inbox/#regeln-entscheiden-was-mit-einem-etikett-passiert) an und druckt das Etikett entweder oder legt es in den Druck-Eingang. Dafür brauchst du weder einen API-Schlüssel noch eine Kept-Verbindung in Labelyard. Labelyard schreibt weiterhin nie in Kept.

:::caution[Der Endpunkt ist öffentlich]
Der Endpunkt ist bis zum Audit vor dem Release 1.9.0 öffentlich erreichbar. Ihn schützt allein die Signatur, lass den Webhook deshalb ausgeschaltet, bis du ihn nutzen willst.
:::

### Einrichten

1. Öffne in Labelyard **Einstellungen > Integrationen > Kept** und den Reiter **Etiketten-Webhook**. Kopier die **Adresse**; sie besteht aus deiner öffentlichen URL und `/api/v1/webhook/kept/label`, zum Beispiel `https://labelyard.example.invalid/api/v1/webhook/kept/label`.
2. Drück **Geheimnis erzeugen und festlegen**. Labelyard erzeugt das Geheimnis in deinem Browser und zeigt es einmal; es wird verschlüsselt gespeichert und nie wieder angezeigt. Kopier es und setz den Haken bei **Ich habe das Geheimnis kopiert**, bevor du den Dialog schließt.
3. Schalte den Webhook **An**. Ohne Geheimnis lässt er sich nicht einschalten. Lass **Sonst** beim ersten Durchlauf auf dem Standard: Etiketten, die keine Regel trifft, warten im Druck-Eingang.
4. Öffne in Kept `Location settings > Label webhook > Set up a webhook` (die Namen so, wie Kept sie zeigt). Trag die Adresse und das Geheimnis ein. Lass **Header name** leer: Labelyard ignoriert diesen Header und prüft nur die Signatur, das Geheimnis wird dadurch nie über das Netz übertragen. Kept signiert jede Anfrage von selbst.
5. Läuft Labelyard in deinem Heimnetz oder Tailnet und Kept lehnt die Adresse als privat ab, schalte in Kept **Admin > Sign-up > Allow private addresses** ein. Dieser Schalter gilt für die ganze Kept-Instanz und für jede ausgehende Adresse, lies also zuerst seinen Hinweis.
6. Drück in Kept **Test webhook**. Die Antwort muss `200` sein. Der Reiter zeigt den Aufruf unter **Letzter Test**, und im [Webhook-Protokoll](/de/integrations/webhooks/#das-webhook-protokoll) steht ein Eintrag `kept/label` mit dem Ergebnis `test`. Ein Test druckt nichts und legt nichts ab.
7. Drück in Kept bei einem echten Behälter auf **Print**, mit einer Kopie. Die Antwort ist `202`, und das Etikett wartet im Druck-Eingang.

Liest CrowdSec das Zugriffsprotokoll, setz die Adresse, von der Kept aus anruft, vor dem Test auf die Ausnahmeliste: Eine abgewiesene Signatur antwortet mit `401`, und wenige davon in Sekunden bringen Kept auf die Sperrliste. Siehe [Mit CrowdSec lesen](/de/admin/security/#mit-crowdsec-lesen).

Beide Server brauchen die richtige Uhrzeit. Labelyard lehnt eine Signatur ab, die mehr als fünf Minuten abweicht.

### Was Kept schickt

Kept schickt für jedes Etikett eine Anfrage, signiert mit `Kept-Signature`. Der QR-Code des Etiketts kommt immer aus der **Öffentlichen Webadresse** von Kept, die du unter **Einstellungen > Integrationen > Kept** einträgst: Labelyard liest die `label_url` der Lieferung nie, ein Absender kann also nicht bestimmen, was ein gedruckter Code öffnet.

- **Mit Webadresse** hat jedes Etikett seinen QR-Code.
- **Ohne sie** wird ein Etikett auf einem Rollen- oder Banddrucker mit QR-Layout mit `422 web_address_required` abgelehnt. Ein Etikett auf einem Bogentyp ohne QR-Code druckt als Text. Ein Etikett, das im Eingang wartet, behält keinen Code, bis es gedruckt wird; Labelyard baut ihn dann aus der Adresse, wie sie in diesem Moment gilt.
- **Kopien** sind die Zahl, die du in Kept gewählt hast. Eine Regel kann sie nicht ändern. Mehr als 10 Kopien werden abgelehnt (`422 kept_copies_too_many`).
- Die Zeilen entstehen nach denselben Regeln wie bei Etiketten, die du aus Labelyard druckst (siehe [Die Etiketten](#die-etiketten)). Die Lieferung enthält nur Name, Marke, Modell und Ortspfad; das Etikett wird allein daraus gedruckt, und Labelyard fragt Kept nach nichts.

### Regeln und Standard

Unter **Regeln für Kept** legst du fest, wohin welches Etikett kommt. Eine Regel kann auf `kind` (Ding, Behälter, Ort), `type`, `place_kind`, `location`, `tags`, `copies` und `params` schauen, die Kept mitschickt. **Sonst** ist, was mit einem Etikett passiert, das keine Regel trifft; in einer neuen Einrichtung ist das der Druck-Eingang.

Drei Regeln, die den üblichen Fall abdecken:

| Regel | Entscheidung |
|---|---|
| `kind` ist `thing` | Sofort auf dem QL-Rollendrucker drucken |
| `kind` ist `place` und `place_kind` ist nicht `shelf` | Sofort auf dem P-touch-Banddrucker drucken |
| `kind` ist `container` | Im Druck-Eingang ablegen, damit mehrere Kisten einen Bogen füllen; oder sofort auf einem Seitendrucker mit seinem Bogentyp drucken |

**Regeln testen** unter **Einstellungen > Druckregeln** hat für jede Art eine Kept-Vorlage und zeigt **das Etikett, das diese Entscheidung drucken würde**. Es druckt und legt nichts ab. Der Test nimmt auch die letzte Test-Lieferung aus dem Webhook-Protokoll.

### Antworten, die Kept zeigt

Kept zeigt nur den Status neben „The printer didn't take the label“. Den Grund siehst du im [Webhook-Protokoll](/de/integrations/webhooks/#das-webhook-protokoll) unter **Einstellungen**.

| Status | Bedeutung |
|---|---|
| `200` | Ein Test oder die Wiederholung einer Lieferung, die Labelyard schon angenommen hat. Es wird nichts noch einmal getan |
| `202` | Angenommen: gedruckt, abgelegt, gemischt oder übersprungen |
| `400` | `delivery_id_invalid`: Kept hat keinen brauchbaren Header `Kept-Delivery` geschickt |
| `401` | `invalid_signature`: eine Antwort für jede Ursache. Das Protokoll nennt sie: Geheimnis nicht gesetzt, Signatur fehlt oder ist fehlerhaft, Geheimnis falsch, Uhren zu weit auseinander |
| `409` | `kept_delivery_incomplete`, `kept_rules_changed` oder `inbox_full`; siehe unten |
| `413`, `415`, `422` | Der Inhalt ist zu groß (über 64 KiB), kein JSON oder passt nicht (`kept_label_invalid`, `kept_copies_too_many`, `web_address_required`) |
| `429` | `rate_limit_exceeded` mit `Retry-After`: mehr als 120 angenommene Lieferungen pro Minute oder zu viele auf einmal (Labelyard bearbeitet eine nach der anderen, und eine Lieferung wartet höchstens 1,5 Sekunden auf ihren Platz). Es wurde nichts gedruckt und nichts gespeichert: Nimm in Kept **Try again** |
| `500` | `kept_label_failed`: Labelyard konnte die Lieferung nicht speichern, bevor etwas gedruckt oder abgelegt war; es ist also nichts passiert; drück in Kept noch einmal auf Print |
| `503` | `kept_label_disabled` (der Schalter ist aus), `kept_label_printer_unavailable` oder `kept_label_sheet_type_unavailable` (eine Regel nennt einen unbekannten oder ausgeschalteten Drucker oder einen nicht nutzbaren Bogentyp) |

- **Ein Druck wird einmal angenommen.** Schickt Kept denselben Druck noch einmal, etwa weil du in Kepts Druck-API denselben `Idempotency-Key` wiederholst, antwortet Labelyard mit `200` und druckt nichts ein zweites Mal. Die Wiederholung gilt nur für denselben Standort und dasselbe Ziel.
- **`kept_delivery_incomplete`** heißt: Ein Etikett dieses Drucks fehlt womöglich. Die Antwort kommt auch, wenn ein Fehler eintritt, nachdem ein Teil des Etiketts gedruckt oder abgelegt war, zum Beispiel ein Speicherfehler zwischen zwei Kopien. Nach einer Zeitüberschreitung oder einem Absturz kann **Try again** weiter diese Antwort liefern, **obwohl das Etikett gedruckt wurde**. Sieh erst in den Ausgabeschacht des Druckers. **Try again** in Kept schickt das Etikett als neuen Druck noch einmal, setz die Kopien also auf das, was fehlt (oder brich ab). Nur eine Wiederholung mit demselben `Idempotency-Key` über Kepts Druck-API wird erkannt und druckt nichts doppelt.
- **`kept_rules_changed`**: Du hast die Regeln geändert, während eine Lieferung halb fertig war. Drück in Kept noch einmal auf Print.
- Ein fehlgeschlagener Kept-**Bogen**-Auftrag lässt sich auf der Seite **Aufträge** nicht wiederholen: Druck das Etikett noch einmal aus Kept. Ein fehlgeschlagener Band- oder Rollenauftrag lässt sich wie üblich wiederholen.

### Geheimnis ändern oder erneuern

Drück **Geheimnis erneuern**. Labelyard erzeugt ein neues Geheimnis und zeigt es einmal. Das alte gilt noch **60 Minuten**: Ändere es in Kept, drück dort **Test webhook** und dann **Vorheriges jetzt entfernen**. **Geheimnis entfernen** schaltet den Webhook aus, und auch das vorherige Geheimnis gilt nicht mehr. Der Fingerabdruck neben dem Schalter ist nicht das Geheimnis; er zeigt nur, dass eine Erneuerung stattgefunden hat.

### Hinter einem Proxy mit SSO

Kept kann sich an einem SSO-Proxy nicht anmelden. Leite den Pfad `/api/v1/webhook/kept/label` am SSO vorbei: bei Pangolin über eine zweite Ressource ohne Anmeldung, bei Traefik über einen eigenen Router (siehe [Reverse Proxy](/de/install/reverse-proxy/)). Die Signatur ist die Authentifizierung, diesen Pfad schützt sonst nichts.

## Drucken aus Kept über die API

Kept kann auch die API von Labelyard aufrufen und seine Etiketten dort drucken; das ist die Gegenrichtung und braucht kein Plugin.

1. Leg in Labelyard für Kept einen API-Schlüssel mit dem Bereich `print` an. Beschränk ihn auf die Drucker, die Kept nutzen soll (siehe [API-Schlüssel](/de/admin/api-keys/)).
2. Trag in Kept die Adresse des Hubs und diesen Schlüssel ein. Wo, zeigt die Dokumentation von Kept.

Laufen beide im selben Docker-Stack, erreicht Kept den Hub unter `http://labelyard:8000`, ohne über den Reverse Proxy zu gehen; der Schlüssel ist alles, was es braucht. Der Schlüssel braucht den Bereich `print`; mit `read` werden die Druckaufrufe abgelehnt. Ein Auftrag aus Kept erscheint auf der Seite **Aufträge** wie jeder andere, mit seiner Herkunft.

## Was du prüfen solltest

- Der Verbindungstest meldet **Zugriff verweigert**, wenn das Token falsch ist oder den Bereich `read` nicht hat, und **Nicht erreichbar**, wenn Kept nicht antwortet.
- Kept begrenzt ein Token auf 120 Lesezugriffe pro Minute. Eine lange Liste oder eine große Suche braucht mehrere davon.
