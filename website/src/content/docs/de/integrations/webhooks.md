---
title: Webhooks
description: Spoolman, Grocy und Kept ein Etikett drucken oder ablegen lassen, wenn sich etwas ändert. Spoolman und Grocy nutzen einen Webhook-Schlüssel; die Kept-Route ist durch ihre Signatur authentifiziert.
---

Zwei Endpunkte nehmen Ereignisse an und drucken daraufhin ein Etikett. Ein dritter nimmt [Grocys eigene Etiketten](#grocys-etikettendrucker-funktion) an, ein vierter [Kepts Etiketten](#kepts-etiketten-webhook); beide lassen die [Druckregeln](/de/using/print-inbox/#regeln-entscheiden-was-mit-einem-etikett-passiert) entscheiden, was damit geschieht. Jeder Aufruf dieser Endpunkte landet im [Webhook-Protokoll](#das-webhook-protokoll).

Die ersten beiden, `/webhook/spoolman` und `/webhook/grocy`, arbeiten wie vor 1.9.0: Sie drucken immer sofort, auf dem ersten eingeschalteten Banddrucker, und die Regeln gelten für sie nicht.

`POST /api/v1/webhook/spoolman` druckt das Etikett der Spule. `quantity` ist das restliche Filament in Gramm und optional:

```json
{ "spool_id": "17", "type": "updated", "quantity": 640 }
```

`POST /api/v1/webhook/grocy` druckt das Etikett des Produkts. `quantity` ist optional:

```json
{ "product_id": "42", "type": "stock_added", "quantity": 2 }
```

## Die Menge auf dem Etikett

Eine `quantity` im gültigen Bereich wird als dritte Zeile des Etiketts gedruckt, in der Sprache, die unter **Einstellungen > Allgemein** gewählt ist, nicht in der Sprache des Absenders. Ohne `quantity` oder mit einer außerhalb des Bereichs behält das Etikett seine zwei Zeilen. Sie ist nie eine Anzahl Kopien: Pro Ereignis wird ein Etikett gedruckt.

| Quelle | `quantity` | Englisch | Deutsch |
|---|---|---|---|
| Spoolman | 0 bis 1000000, kaufmännisch auf ganze Gramm gerundet | `851g remaining` | `851 g übrig` |
| Grocy | -1000000 bis 1000000, kaufmännisch auf zwei Nachkommastellen gerundet, mit Vorzeichen | `Stock change: +2` | `Bestandsänderung: +2` (mit Dezimalkomma: `-1,5`) |

Eine dritte Sprache fällt auf Englisch zurück.

Jeder Aufruf antwortet mit `202` und der ID des neuen Auftrags, der an den ersten eingeschalteten Banddrucker geht. Die Etikettendaten kommen vom Plugin für [Spoolman](/de/integrations/spoolman/) oder [Grocy](/de/integrations/grocy/), die Integration muss also verbunden sein.

## Der Webhook-Schlüssel

Webhooks nutzen keine API-Schlüssel. Sie teilen sich ein Geheimnis, das im Header `X-API-Key` mitkommt:

```bash
openssl rand -hex 32   # mindestens 32 Zeichen
```

Setz es als `LABELYARD_WEBHOOK_API_KEY` (oder unter Einstellungen > Zugang und Schlüssel) und trag denselben Wert in der sendenden App ein.

| Antwort | Bedeutung |
|---|---|
| `202` | Angenommen; der Auftrag ist eingereiht |
| `401` | Der Header `X-API-Key` fehlt oder ist falsch |
| `413` | Der Inhalt ist größer als 2 MiB (`body_too_large`) |
| `422` | Ein Pflichtfeld im Inhalt fehlt, oder eine ID oder ein Ereignistyp ist länger als 64 Zeichen |
| `502` | Das Plugin konnte den Eintrag in seiner App nicht nachschlagen |
| `503` | Kein Webhook-Schlüssel gesetzt, kein Banddrucker eingeschaltet oder der Hub wird angehalten (`hub_stopping`, mit `Retry-After`: Es wurde nichts gespeichert, sende das Ereignis nach dem Neustart noch einmal) |

## Grocys Etikettendrucker-Funktion

`POST /api/v1/webhook/grocy/label` ist die Adresse, die Grocys eigene Etikettendrucker-Funktion aufruft (`LABEL_PRINTER_WEBHOOK`); richte sie ein wie unter [Grocys eigene Etiketten drucken](/de/integrations/grocy/#grocys-eigene-etiketten-drucken) beschrieben. Anders als die beiden Endpunkte oben nutzt sie nicht den Webhook-Schlüssel. Grocy schickt keine Header, deshalb steht ein API-Schlüssel mit dem Bereich `print` im Parameter `token` der Adresse (siehe [Schlüssel in einer Adresse](/de/admin/api-keys/#schlüssel-in-einer-adresse)). Der Header `X-Label-Hub-Key` geht auch und gewinnt, wenn beides kommt.

Was mit dem Etikett geschieht, kommt aus den **Druckregeln** und dem Standard unter **Einstellungen > Integrationen > Grocy > Etiketten**: Es wird sofort gedruckt, wartet im [Druck-Eingang](/de/using/print-inbox/) oder wird nicht gedruckt. Der Hub antwortet vor dem Druck, innerhalb von zwei Sekunden. Grocy wartet nicht länger und zeigt seinem Nutzer die Adresse samt Schlüssel, wenn die Antwort ein Fehler ist oder zu spät kommt.

| Antwort | Bedeutung |
|---|---|
| `202` | Angenommen. Die Antwort sagt in `outcome`, was aus dem Etikett wurde: `printed`, `parked` (es wartet im Eingang), `mixed` (eine Regel hat mehrere Etiketten gemacht, und sie gingen verschiedene Wege), `skipped` (eine Regel sagt, es nicht zu drucken), `duplicate` (dasselbe Etikett kam innerhalb von 10 Sekunden noch einmal) oder `rejected`. `item_ids` und `job_ids` nennen die Zeilen im Eingang und die Aufträge, die entstanden sind, und `job_id` ist der erste Auftrag oder `null`, wenn nichts sofort gedruckt wurde. Ein Etikett, das der Hub nicht lesen kann (`grocy_label_invalid`) oder dessen Namensfeld nicht zu seiner Art passt (`grocy_label_mismatch`), antwortet ebenfalls mit `202`, mit einem fehlgeschlagenen Auftrag |
| `401` | `invalid_token`: Der Schlüssel fehlt, ist unbekannt, ausgeschaltet oder abgelaufen |
| `403` | `insufficient_scope` (ein `read`-Schlüssel), `token_scope_too_wide` (ein `admin`-Schlüssel) oder `printer_not_allowed` (der Schlüssel darf den Drucker des Etiketts nicht nutzen) |
| `413` | `body_too_large`: Der Inhalt ist größer als 1 MiB |
| `415` | `json_required`: Setz in Grocy `LABEL_PRINTER_HOOK_JSON` auf `true` |
| `429` | `rate_limit_exceeded`: das Limit des Schlüssels pro Minute, mit `Retry-After` |
| `503` | `grocy_label_disabled` (in den Einstellungen ausgeschaltet), `grocy_label_printer_unavailable` (der zugeordnete Drucker ist unbekannt oder ausgeschaltet), `grocy_label_sheet_type_unavailable` (ein Seitendrucker, dessen Bogentyp nicht gesetzt, unbekannt oder archiviert ist), kein Banddrucker eingeschaltet oder der Hub wird angehalten (`hub_stopping`, mit `Retry-After`: Es wurde nichts gespeichert, drucke das Etikett nach dem Neustart noch einmal) |

Scheitert der Drucker nach der Antwort (keine Verbindung, kein Band), wird der Auftrag mit demselben Code als fehlgeschlagen markiert, den `POST /api/v1/print` antworten würde. Keine Antwort nennt einen Drucker.

Ein Etikett, das eine Regel in den Eingang legt, erreicht den Drucker nie; Drucker, Band und Bogentyp werden erst geprüft, wenn jemand den Druck-Eingang druckt.

## Kepts Etiketten-Webhook

`POST /api/v1/webhook/kept/label` nimmt die Etiketten an, die Kept schickt, wenn jemand auf „Print“ drückt. Er nutzt weder den Webhook-Schlüssel noch einen API-Schlüssel: Kept signiert jede Anfrage mit einem Geheimnis, das du unter **Einstellungen > Integrationen > Kept > Etiketten-Webhook** festlegst, und die Signatur ist die einzige Authentifizierung. Einrichtung, Regeln und die Antworten, die Kept zeigt, stehen auf der [Kept-Seite](/de/integrations/kept/#etiketten-von-kept-empfangen).

| Header | Bedeutung |
|---|---|
| `Kept-Signature` | `t=<Unix-Sekunden>,v1=<HMAC-SHA256 von "<t>.<Inhalt>">`, über den rohen Inhalt gebildet; höchstens fünf Minuten alt |
| `Kept-Delivery` | Die Lieferungs-ID, 1 bis 128 druckbare ASCII-Zeichen; die Wiederholung desselben Drucks trägt dieselbe ID |
| `Kept-Event`, `Kept-Test` | Nur zur Information. Eine Lieferung ist nur dann ein Test, wenn der signierte Inhalt `"test": true` sagt |

Was mit dem Etikett geschieht, kommt aus den Druckregeln und dem Standard im Kept-Reiter. Antworten: `202` (`outcome`: `printed`, `parked`, `mixed` oder `skipped`, mit `item_ids` und `job_ids`), `200` (`outcome`: `test` oder `duplicate`), `400 delivery_id_invalid`, `401 invalid_signature` (eine Antwort für jede Ursache; der Grund steht im Protokoll), `409` (`kept_delivery_incomplete`, `kept_rules_changed`, `inbox_full`), `413 body_too_large` (über 64 KiB), `415 json_required`, `422` (`kept_label_invalid`, `kept_copies_too_many`, `web_address_required`), `429 rate_limit_exceeded` (über 120 angenommene Lieferungen pro Minute oder zu viele auf einmal: es wurde nichts getan, versuch es noch einmal), `500 kept_label_failed` und `503` (`kept_label_disabled`, `kept_label_printer_unavailable`, `kept_label_sheet_type_unavailable` oder `hub_stopping` mit `Retry-After`, während der Hub angehalten wird: Es wurde nichts gespeichert oder gedruckt, nimm nach dem Neustart in Kept „Try again“). Der Endpunkt ist bis zum Audit vor dem Release 1.9.0 öffentlich erreichbar.

## Das Webhook-Protokoll

**Einstellungen > Webhook-Protokoll** (nur Admins) listet jeden Aufruf auf, den der Hub auf `POST /api/v1/webhook/grocy/label`, `/webhook/kept/label`, `/webhook/grocy` und `/webhook/spoolman` bekommen hat, dazu jedes `POST /api/v1/inbox/items`, das mit einem API-Schlüssel gemacht wurde. Abgewiesene Aufrufe stehen auch darin: ein falscher Schlüssel, ein zu großer Inhalt, der falsche Medientyp, ein Limit. Ein Aufruf, den eine Browsersitzung durch einen Klick macht, nicht.

Jeder Eintrag hält fest, wann der Aufruf kam, die Route, die Adresse, von der er kam (so, wie der vertrauenswürdige Proxy sie dem Hub nennt), den User-Agent, welcher Schlüssel ihn signiert hat (sein Name, nie der Schlüssel), was der Hub geantwortet hat und warum, wie lange es dauerte, welche Regel entschieden hat und welche Zeilen im Eingang und Aufträge daraus entstanden sind. Der Endzustand einer Zeile oder eines Auftrags (gedruckt, entfernt, abgelaufen) kommt dazu, sobald sie abgeschlossen sind; du siehst also auch, was aus einem Etikett wurde, das es nicht mehr gibt. Du kannst nach Integration, Ergebnis oder Zeitraum filtern.

Vom Inhalt speichert das Protokoll absichtlich wenig:

- **Nur die Felder, die die Route kennt.** Alles andere im Inhalt wird verworfen und nur mitgezählt, nicht benannt. Ein Inhalt, den der Hub nicht lesen kann oder nicht annimmt, speichert gar keinen Inhalt, nur seine Größenklasse, den Inhaltstyp und den Fehlercode.
- **Nie Geheimnisse.** Ein Feld namens `token`, `key`, `secret`, `signature` oder `password`, oder eines, das darauf endet, wird als `[redacted]` gespeichert. Auch das `token` in der Adresse von Grocys Etikettenaufruf ist `[redacted]`, jeder andere Query-Parameter wird verworfen, und alles in der Form eines Hub-Schlüssels wird zu `lh_pat_***`. Header werden nicht gespeichert, außer dem Inhaltstyp und dem User-Agent.
- **Vom Inhaltstyp nur der Medientyp.** `application/json; charset=utf-8` wird als `application/json` gespeichert; Parameter fallen weg.
- **Die Antwort wird gekürzt und geschwärzt gespeichert.** Die Antwort des Hubs wird mit derselben Schwärzung gespeichert, höchstens 2 KiB davon; eine Antwort über 32 KiB wird gar nicht gespeichert, weil sie sich nach dem Kürzen nicht mehr nach Feldnamen schwärzen lässt.
- **Höchstens 32 KiB je Eintrag**, 2 KiB bei einem Aufruf eines unbekannten Absenders.

Das Protokoll behält die letzten 14 Tage oder 2000 Einträge, je nachdem, was zuerst erreicht ist. Aufrufe ohne gültigen Schlüssel haben ein eigenes Limit von 500 Einträgen, damit eine Flut unbekannter Absender den Verlauf deiner eigenen nicht verdrängt. Damit eine solche Flut das Drucken nicht ausbremst, hält der Hub von einem Absender (einer IPv4-Adresse oder einem IPv6-/64-Präfix) höchstens 30 Aufrufe pro Minute ohne gültigen Schlüssel fest, über alle Absender zusammen höchstens 300; weitere werden genau wie bisher beantwortet, aber nicht aufgezeichnet, und das Protokoll zeigt am Ende der Minute einen Sammeleintrag („N unauthenticated calls not recorded“) dafür.

Ein abgewiesenes `POST /api/v1/inbox/items`, das nur ein Sitzungs-Cookie, einen `Authorization`-Header oder den SSO-Header trägt, gilt als Verkehr des Browsers oder Proxys und wird nicht aufgezeichnet, weil der Hub diesen Headern nicht trauen kann, bevor die Anmeldung abgeschlossen ist. Wer keinen Schlüssel hat, kann also einen abgewiesenen Aufruf aus der Liste heraushalten, indem er so einen Header anhängt. Der Aufruf wird trotzdem im Sammeleintrag mitgezählt, die Menge bleibt also sichtbar; und einen Schlüssel kann man so nicht erraten, denn Hub-Schlüssel reisen nur im Header `X-Label-Hub-Key`, der immer aufgezeichnet wird.

Die Liste folgt dem Hub live: Ändert sich eine Zeile oder ein Auftrag, lädt die Seite das Protokoll von selbst neu.

**Diesen Aufruf wiederholen.** Wurde ein Grocy-Etikett abgewiesen, weil sein Drucker oder Bogentyp nicht verfügbar war, behebe das und nutze **Diesen Aufruf wiederholen**: Der gespeicherte Inhalt läuft mit den Regeln, wie sie jetzt gelten, noch einmal durch, als hätte Grocy ihn erneut geschickt, und eine Regel, die „jetzt drucken“ sagt, druckt. Das Ergebnis ist ein neuer Eintrag, der auf den alten zeigt. Es läuft mit deinen Admin-Rechten; der alte Schlüssel wird nie wieder gesendet. Ein Aufruf lässt sich wiederholen, bis eine Wiederholung durchgegangen ist, und nur, wenn sein Inhalt ganz gespeichert wurde. Ein Aufruf mit einem Schlüssel, der auf einzelne Drucker beschränkt ist, lässt sich nicht wiederholen. Auch ein Kept-Aufruf lässt sich nicht wiederholen (`replay_not_allowed`): Drück in Kept noch einmal auf Print.

Dieselben Einträge gibt es in der API: `GET /api/v1/admin/webhook-calls`, `GET /api/v1/admin/webhook-calls/{id}` und `POST /api/v1/admin/webhook-calls/{id}/replay`, alle mit einem `admin`-Schlüssel.

## Hinter einem Proxy mit SSO

Die Apps, die Webhooks schicken, können sich nicht an einem SSO-Proxy anmelden. Leite `/api/v1/webhook/` daran vorbei: Das Traefik-Beispiel hat für den Pfad einen eigenen Router, das Pangolin-Beispiel eine zweite Ressource ohne Anmeldung (siehe [Reverse Proxy](/de/install/reverse-proxy/)). Der Webhook-Schlüssel schützt die Endpunkte weiterhin. Kepts Route hat keinen Schlüssel: Ihre Signatur ist die Authentifizierung, der Pfad `/api/v1/webhook/kept/label` muss deshalb ebenfalls am SSO vorbei.
