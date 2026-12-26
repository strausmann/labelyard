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

Ein Kept-Etikett wird aus den Fakten des Eintrags gezeichnet (Art, Kurzcode, Name, Ortspfad, Marke und Modell), nicht aus drei festen Zeilen. Welches Etikett druckt, hängt vom gewählten **Stil**, von der **Richtung** und vom eingelegten Medium ab; die Größe ergibt sich aus dem Medium, es gibt keine Größe zu wählen. Der QR-Code ist `<öffentliche Webadresse>/l/<Code>`.

### Die sechs Stile

| Stil | So sieht es aus |
|---|---|
| **Kept-Stil** | Der Standard einer neuen Installation. QR-Code, Kurzcode fett, Name und Ortspfad. |
| **Name zuerst** | Der Name steht vorn und groß, QR-Code und Code in der unteren Zeile. |
| **Überschrift** | Ein breiter Name oben, darunter QR-Code mit Code und Pfad. Auf einem schmalen Medium wird sie als Name zuerst gezeichnet. |
| **Art-Balken** | Ein schwarzer Balken mit dem Symbol der Art und dem Code in Weiß, darunter QR-Code, Name und Pfad. |
| **Turm** | Immer gestapelt: oben der QR-Code, darunter Name, Pfad und Code, zentriert. |
| **Klassisch** | Das Etikett der Version 1.9.0-rc.2, unverändert: der Inhaltstyp und das Layout, die du gespeichert hast. |

Der Pfad ist der volle Ortspfad ohne den Standort selbst, zum Beispiel `UG › Büro`; ein zu langer Pfad wird vorn gekürzt, weil die letzten Schritte am meisten zählen. Ein Ding ohne Ort druckt nur Name und Code. Ein Behälter druckt Marke und Modell in der dritten Zeile und lässt den Ort mit Absicht weg: Kisten wandern, und der QR-Code öffnet immer den aktuellen Ort in Kept. Die neuen Stile zeigen den ganzen Pfad; nur Klassisch behält „In <Ort>“.

Der Kurzcode wird in zwei Dreiergruppen mit einem gewöhnlichen Bindestrich gedruckt (`7KQ-4MZ`).

### Richtung: nebeneinander oder gestapelt

Die Richtung bestimmt, wo der QR-Code sitzt. **Längs** setzt ihn links neben den Text (nebeneinander), **Quer** über den Text (gestapelt). **Automatisch** ist der Standard und heißt „so, wie es das Medium selbst vorsieht“: auf einer QL-62-Rolle das kompakte Etikett aus rc.2 (nebeneinander), auf jedem anderen Medium längs. Nur ein ausdrückliches **Quer** zeichnet auf der QL-62-Rolle die gestapelten Formen. Der Turm ist von Natur aus gestapelt: Auf Rolle und auf Band ab 18 mm druckt er quer, egal welche Richtung gespeichert ist (ein gespeichertes **Längs** bleibt erhalten, und der Hub sagt, warum es nicht gilt); auf Band von 12 mm und schmaler hat er keine Form, dort wird der Kept-Stil gezeichnet.

| Medium | Was die Richtung bewirkt |
|---|---|
| **QL-62-Rolle** | Ein Kept-Etikett druckt hier nur quer, in jedem Stil. Automatisch: das kompakte Etikett, nebeneinander, wie in rc.2. Quer: gestapelt, 62 mm breit, so lang, wie der Inhalt braucht. Längs ist gesperrt: „Die 62-mm-Rolle druckt Kept-Etiketten nur quer.“ Ein gespeichertes Längs druckt wie Automatisch. |
| **QL-29-Rolle** | Jeder Stil außer dem Turm druckt nur längs; der Turm druckt nur quer. |
| **QL-102-Rolle** | Keine Kept-Varianten: Klassisch druckt sein gespeichertes rc.2-Etikett (Inhaltstyp, Voreinstellung und Richtung); jeder andere Stil druckt das schlichte Etikett mit drei Zeilen, und die Richtung ändert es nicht. Die Rollen QL 38, 50 und 54 mm lehnen ein Kept-Etikett wie bisher ab. |
| **P-touch 24 und 18 mm** | Längs: ein Streifen. Quer: gestapelt, der QR-Code über die Bandbreite, darunter der Text. |
| **P-touch 12 mm und schmaler** | Nur längs. Quer ist gesperrt: „Dieses Band ist zu schmal für ein quer gedrucktes Etikett.“ |
| **Bogenzelle** | Automatisch und längs zeichnen das Etikett für die Zelle, wie sie ist. Nur ein ausdrückliches Quer dreht das Etikett in der Zelle um 90 Grad. |

Wo die gewünschte Richtung nicht druckbar ist, druckt der Hub die andere und sagt es; eine gespeicherte Richtung lässt einen Druck nie scheitern. Druckdialog, Eingang und Regeltester zeigen **Gezeichnet als** mit Stil, Anordnung und Größe und den Grund, wenn ein Stil als ein anderer gezeichnet wird, etwa „Turm ist auf diesem Band nicht verfügbar. Gezeichnet als Kept-Stil.“

### Klassisch

Klassisch ist das Etikett von rc.2 und druckt auf QL 62 (anders als in rc.2 nur quer), QL 102, P-touch 12, 18 und 24 mm und in Bogenzellen. Der QR-Code trägt dort, wo er gezeichnet wird, die Adresse. Auf einer QL-29-Rolle und auf 9, 6 und 3,5 mm Band lässt sich Klassisch nicht zeichnen (rc.2 lehnte die Rolle ab, und sein Adress-Code passt nicht auf diese Bänder): Dort zeichnet der Hub den Kept-Stil, und der Dialog sagt „Klassisch ist auf diesem Band nicht verfügbar“. Quer auf P-touch-Band oder in einer Zelle gibt es für Klassisch ebenfalls nicht; es zeichnet längs bzw. ungedreht.

### Schmale Bänder

Auf 9 und 6 mm Band passt die volle Adresse nicht als QR-Code; der QR-Code trägt dort den **nackten Kurzcode** (`7KQ4MZ`). Kepts eigener Scanner liest ihn, eine Handykamera zeigt ihn als einfachen Text, statt Kept zu öffnen. Ein solches Etikett druckt ohne öffentliche Webadresse. Name zuerst auf 9 mm Band ist die Ausnahme: Es wird nur als Text gezeichnet, ohne QR-Code. Auf 3,5 mm Band gibt es ebenfalls keinen QR-Code, nur Text. Ab 12 mm Band trägt der Code die Adresse und öffnet auf dem Handy Kept.

### Bogenzellen

In einer Bogenzelle zeichnet der Kept-Stil drei Zeilen ab 25 mm Zellenhöhe (und mindestens 38 mm Breite), zwei Zeilen ab 21 mm (ebenfalls mindestens 38 mm breit) und darunter nur QR-Code und Code; eine Zelle unter 10 mm wird abgelehnt. Überschrift und Art-Balken brauchen eine Zelle von mindestens 70 × 36 mm, der Turm eine Hochformat-Zelle von mindestens 60 × 80 mm; in einer kleineren Zelle werden sie als Kept-Stil gezeichnet. Name zuerst hat in einer Zelle keine eigene Form: Es wird als Überschrift gezeichnet, braucht also ebenfalls 70 × 36 mm, sonst wird es als Kept-Stil gezeichnet. Klassisch zeichnet in jeder Zelle, die der Bogen annimmt. Auf einem Bogentyp ohne QR-Code wird das Etikett ohne ihn gezeichnet.

### Was ein Update ändert

Eine Installation, die die Kept-Integration eingerichtet hatte, druckt weiter das Etikett von rc.2. Das Update hat ihre Einstellungen, Regeln und Standards auf den Stil **Klassisch** umgestellt, mit dem Inhaltstyp, Layout und der Richtung, die jeweils gespeichert waren; ein Nachdruck sieht aus wie das Etikett, das schon auf dem Behälter klebt. Eine neue Installation startet mit dem Kept-Stil. Die neuen Stile sind eine Auswahl entfernt. Zeilen, die schon im Eingang liegen, behalten ihr Layout und drucken wie gespeichert; die Auswahl zeigt es als „Früheres Layout“, bis du einen Stil wählst.

### Wo du wählst

- **Einstellungen > Integrationen > Kept > Etikettenformat.** Wähle eine Art (Behälter, Ort, Ding), einen Stil aus den sechs Karten, die Richtung und die Anzahl der Kopien. Eine Vorschau zeigt das Etikett für das Band deines Druckers, **Speichern** legt es ab. Klassisch zeigt seine zwei zusätzlichen Einstellungen, Inhaltstyp und Layout.
- **Der Druck-Eingang.** Eine Kept-Zeile hat eine Stil-Auswahl und eine Richtungs-Steuerung. Die Wahl eines Stils wird mit der Zeile gespeichert; die Größe wird nie gespeichert, sodass dieselbe Zeile auf Rolle, Band und Bogen richtig druckt. **Ändert sich der Stil einer Zeile, wird eine wiederholte Lieferung von Kept zu einer neuen Eingangszeile, statt in die alte einzufließen.**
- **Der Druckdialog.** Stil, Richtung und Kopien sind aus den Einstellungen für die Art des Eintrags vorgewählt und lassen sich für diesen Druck ändern. Ein Bogendrucker hat dort keine Stil- oder Richtungswahl: Er folgt der Einstellung der Art.
- **Eine Druckregel.** Eine Entscheidung für Kept-Etiketten wählt Stil und Richtung. Eine neue Entscheidung beginnt ohne Layout und erbt: Ihr erster Eintrag heißt „Wie die Vorgabe der Integration“, danach in Klammern der Stil der tatsächlichen Vorgabe, wenn die Vorgabe ein Layout hat, sonst „Das Format der Art“. Eine Regel ohne Richtung zeichnet „wie die Art“.

Die Einstellungen sind `integrations.kept.label.<Art>.style` (`kept`, `name_first`, `headline`, `kind_bar`, `tower` oder `classic`), `.orientation` (`auto`, `across` oder `along`) und `.copies`. Klassisch zeichnet mit `.classic_content_type` und `.classic_layout_preset` (früher `.content_type` und `.layout_preset`), die kein anderer Stil liest.

### Kopien und die Webadresse

Ein Behälter bekommt zwei Kopien, eine für jede Seite; ein Ort und ein Ding bekommen eine. Ohne öffentliche Webadresse druckt Labelyard kein Kept-Etikett, das die Adresse braucht, und antwortet mit `web_address_required` (422), das die Einstellung nennt; Drucken, Druckprüfung und Vorschau werden abgelehnt. Einen Kept-Eintrag in den Druck-Eingang zu legen funktioniert weiterhin: Die Zeile wartet, und die Abfrage des Eintrags meldet `label_blocked: web_address_required`. Der Druckdialog sagt das, bevor du Drucken drückst, und bietet keinen Druck an, bis die Adresse gesetzt ist. Etiketten mit nacktem Kurzcode auf 9 und 6 mm Band und reine Textetiketten brauchen sie nicht.

Labelyard markiert in Kept nie ein Etikett als gedruckt, Kept bietet den Eintrag also weiter unter „Ungedruckte drucken“ an.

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
- Das Etikett wird aus denselben Fakten und Stilen gezeichnet wie bei Etiketten, die du aus Labelyard druckst (siehe [Die Etiketten](#die-etiketten)). Die Lieferung enthält nur Name, Marke, Modell und Ortspfad; das Etikett wird allein daraus gedruckt, und Labelyard fragt Kept nach nichts. Stil und Richtung kommen aus der Entscheidung der Regel, die gewinnt, sonst aus der Vorgabe der Integration, sonst aus den Einstellungen für ihre Art (Etikettenformat).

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
| `503` | `kept_label_disabled` (der Schalter ist aus), `kept_label_printer_unavailable` oder `kept_label_sheet_type_unavailable` (eine Regel nennt einen unbekannten oder ausgeschalteten Drucker oder einen nicht nutzbaren Bogentyp), oder `hub_stopping`, während der Hub anhält: Es wurde nichts gespeichert oder gedruckt, wiederhole es nach dem Neustart in Kept |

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
