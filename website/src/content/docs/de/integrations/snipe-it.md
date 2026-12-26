---
title: Snipe-IT
description: Etiketten für Assets und Standorte aus Snipe-IT drucken.
---

Das Snipe-IT-Plugin schlägt Assets und Standorte in deinem Snipe-IT nach und druckt ihre Etiketten, mit einem QR-Code, der zurück zum Eintrag führt.

## Einrichtung

1. Leg in Snipe-IT ein persönliches API-Token für einen Benutzer an, der Assets und Standorte lesen darf.
2. Öffne in Labelyard **Einstellungen > Integrationen > Snipe-IT**, trag die Adresse von Snipe-IT und das Token ein und teste die Verbindung. Oder setz `LABELYARD_SNIPEIT_URL` und `LABELYARD_SNIPEIT_API_KEY`.
3. Optional: Trag die **Öffentliche Webadresse** von Snipe-IT ein, die Adresse, die Leute öffnen, damit die Eintragsseite einen Link „In Snipe-IT öffnen“ zeigt und gedruckte Codes dorthin führen. Siehe [Öffentliche Webadresse](/de/integrations/#öffentliche-webadresse).

## Drucken

Scanne oder tippe auf der Suchseite eines davon:

- eine Inventarnummer, zum Beispiel `AT-0042`,
- eine numerische Asset-ID, zum Beispiel `42`. Hat ein anderes Asset die Inventarnummer `42`, gewinnt die Inventarnummer; schreib `id:42` für das Asset mit dieser ID,
- einen Standort mit dem Präfix `loc:`: eine numerische ID (`loc:17`) oder einen Standortcode (`loc:SH-A01-D03`). Den Code sucht der Hub im Namen, ohne auf Groß- und Kleinschreibung zu achten: Der Standort heißt wie der Code oder wie der Code, gefolgt von einem Bindestrich (`-`, `–` oder `—`) **mit Leerzeichen auf beiden Seiten** und einem Titel. Für den Code `SH` passen die Namen `SH` und `SH - Regal`; `SH-A01 - D03` passt nicht, weil ein Bindestrich ohne Leerzeichen zu einem längeren Code gehört. Passen zwei Standorte zum selben Code, lehnt der Hub den Scan ab (HTTP 409, `app-lookup-ambiguous`), statt einen auszuwählen. Die Antwort nennt bis zu zehn davon als `candidates` (`id` und `name`) und die Zahl der Treffer als `total`; die Scan-Seite zeigt sie an. Ein Code, der auf mehr Standortnamen passt, als der Hub liest (höchstens 20 Seiten in der Seitengröße, die Snipe-IT erlaubt: 2.000 Namen bei der Standardgröße 100; zum Beispiel ein sehr kurzer Code), wird mit HTTP 422 `app-lookup-too-broad` abgelehnt; nimm dann einen längeren Code. Begrenzt dein Snipe-IT die Seitengröße (`MAX_RESULTS`), liest der Hub die Codesuche in Seiten dieser Größe; die Grenze bleibt bei 20 Seiten, eine kleinere Seitengröße heißt also weniger Namen. Eine abgeschnittene Antwort oder eine Zeile ohne Namen gilt als Fehler von Snipe-IT, nie als „kein Treffer“,
- oder einen Etikettenlink, den der Hub früher gedruckt hat (`/asset/…`, `/loc/…`).

Aus einem Skript dieselbe Abfrage in einem Schritt:

```bash
curl -X POST https://labelyard.example.com/api/v1/print \
  -H "X-Label-Hub-Key: lh_..." -H "Content-Type: application/json" \
  -d '{"content_type": "qr_two_lines", "lookup": {"app": "snipeit", "identifier": "42"}}'
```

## Suchen und auflisten

Öffne in Labelyard die Snipe-IT-Liste und tippe in das Suchfeld. Der Hub fragt Snipe-IT nach den passenden **Standorten zuerst, dann den passenden Assets** (zuletzt geänderte zuerst) und zeigt sie als eine Liste mit einer Gesamtzahl. Ein Wort sucht Snipe-IT mit seiner eigenen Suche: Name, Inventarnummer, Seriennummer oder Modell eines Assets, Name eines Standorts. Eine leere Suche listet alles.

Jede Zeile zeigt die Art (Asset oder Standort), den Namen und die Angaben, an denen man Einträge unterscheidet: bei einem Asset Inventarnummer, Modell, Seriennummer, Status und Standort, bei einem Standort Code, übergeordneter Standort und Zahl der Assets, dazu das Bild, wenn Snipe-IT eines hat. Keine Person (an wen ein Asset ausgegeben ist) gehört zu einer Zeile.

Die Bilder holt der Hub mit demselben Token. Snipe-IT schreibt die Adresse eines Bildes aus seiner eigenen öffentlichen Adresse, deshalb nimmt der Hub eine Adresse unter der eingetragenen Snipe-IT-Adresse oder unter der **Öffentlichen Webadresse** an und sonst keine; ein Bild auf einem anderen Host wird nicht gezeigt.

Das Token braucht nur Lesezugriff: Der Hub schickt nur `GET`-Anfragen an Snipe-IT.

Aus einem Skript listet und sucht `GET /api/v1/lookup/snipeit?q=…`. Siehe die [API-Referenz](/de/developers/api/).

## Assets an einem Standort

Scanne ein Standort-Etikett (einen Code wie `SH-A01` oder `loc:<id>`), und die Seite listet die **Assets an diesem Standort**, mit den **Unterstandorten** als Links. Die Unterstandorte von `SH-A01` sind die Standorte, deren Name mit `SH-A01-` beginnt (`SH-A01-D03` ist einer, `SH-A010` nicht); der Hub findet höchstens 200 davon. Mit **Unterstandorte einbeziehen** kommen deren Assets in die Liste, jedes mit dem Code des Unterstandorts als Standort. Die Liste zeigt höchstens 1000 Assets je Anfrage; schneidet eine Grenze die Antwort ab, sagt sie es (`truncated`). Der Hub fordert 200 Assets je Seite an; kürzt dein Snipe-IT die Seite, wird die Grenze von 1000 später erreicht und die Antwort sagt `truncated`, übersprungen wird nichts. Eine Anfrage macht insgesamt höchstens 24 Asset-Abfragen, und ein Unterstandort ohne Assets wird gelistet, aber nicht gelesen; reichen die Abfragen für die übrigen Unterstandorte nicht, sagt die Antwort `truncated`. Ein Text, der kein Standortcode sein kann (Leerzeichen, `%`, `/`), antwortet **422 `location_code_invalid`**, ohne Snipe-IT zu fragen; „nicht gefunden“ kommt nur von einer Suche, die gemacht wurde. Die gewählten Assets druckst du aus der Liste wie jede andere Liste: Der Sammeldruck nimmt dieselben Ids.

### Die Standortseite

Die Seite zeigt den Code des Standorts, seinen übergeordneten Standort und wie viele Assets er enthält, einen Link nach Snipe-IT, die Assets mit Tag, Modell und Status und die Unterstandorte als Links. Eine Leiste über der Liste trägt die Auswahl: ein Kästchen für **Alle auswählen** (es wählt die Assets der Seite, die du siehst, und zeigt einen Strich, solange nur einige gewählt sind), die Anzahl („3 von 6 ausgewählt“), **In den Druck-Eingang** und **3 Etiketten drucken**. **Etikett für diesen Standort drucken** druckt das Etikett des Standorts selbst. In einer Zeile steht keine Person.

- **Drucken:** Eine Zeile über den Knöpfen sagt, wo die Etiketten drucken: den Drucker, das eingelegte Band oder die Rolle und das Layout. **Ändern** öffnet dieselben Drucker- und Layout-Einstellungen wie eine Eintragsseite. Das ist eine Einstellung für **3 Etiketten drucken** und **Etikett für diesen Standort drucken**; sie beginnt mit dem Drucker, den du zuletzt auf einer Eintragsseite gewählt hast (sonst dem ersten aktiven), und bleibt, wenn du die Seite oder den Schalter für Unterstandorte wechselst. Ist Drucken nicht möglich, sind die Knöpfe aus, und die Zeile sagt, warum und was trotzdem geht: Ein Seitendrucker druckt aus dem Druck-Eingang auf Bögen, nimm dann **In den Druck-Eingang**; eine Rolle, auf die der Hub nicht drucken kann, kein Drucker oder ein Lese-Schlüssel werden genauso genannt. Die Zeile folgt dem Drucker: Kommst du ins Fenster zurück oder drückst **Ändern**, wird das Band neu gelesen, und ein Drucker, der bei der letzten Prüfung nicht erreichbar war, bekommt eine Warnung hinter der Zeile, die Drucker, Band und Layout behält (der Hub lehnt einen Druck, den er nicht ausführen kann, trotzdem ab).
- **Was ein Druck auf den Knopf getan hat:** Das Ergebnis (hinzugefügt, gesendet oder warum nicht) steht in der Leiste, du siehst es also, wohin du die Liste auch gescrollt hast. Ein Druck auf den Knopf, während ein anderer noch sendet, tut nichts. Wer nach einem Fehler noch einmal **In den Druck-Eingang** drückt, wiederholt denselben Vorgang: Eine Zeile, die der Hub schon gespeichert hat, wird nicht doppelt gespeichert. Kommt ein Ergebnis an, nachdem du die Seite oder den Schalter gewechselt hast, sagt es, dass es zur verlassenen Liste gehört, und deine seither gesetzten Häkchen bleiben, wie sie sind.
- **Lange Listen:** Eine Liste mit mehr als 50 Assets wird in Seiten zu 50 gezeigt und sagt das, mit **Vorherige Seite** und **Nächste Seite**. Eine Auswahl umfasst die Assets der Seite, die du siehst, bis zu 50: Lege sie in den Druck-Eingang oder drucke sie, dann geh zur nächsten Seite. Wechselst du die Seite oder schaltest **Unterstandorte einbeziehen** um, werden die Häkchen entfernt und die Seite sagt das; so wird nichts hinzugefügt oder gedruckt, was du nicht mehr siehst. **Alle N Assets auswählen** erscheint, sobald die ganze Seite gewählt ist und die Liste höchstens 100 Assets (zwei Seiten) hat: Es wählt alle Assets der Liste in einem Schritt. Die Assets der anderen Seite sind dann gewählt, ohne auf dem Bildschirm zu stehen, und die Anzahl sagt das („80 von 80 ausgewählt, davon 30 auf der anderen Seite“). Nimmst du das Häkchen bei **Alle auswählen** weg, wird die ganze Auswahl geleert, auch diese Assets (derselbe eine Klick, wenn nur noch Assets der anderen Seite übrig sind); nimmst du ein Häkchen einer Zeile weg, entfällt nur diese Zeile, und das Kästchen zeigt einen Strich, solange etwas gewählt ist, aber nicht alles. **Drucken** und **In den Druck-Eingang** senden kein Asset, das weder ein Häkchen noch dieser Text zeigt. Eine längere Liste oder eine, die der Hub nur teilweise lesen konnte, bietet kein **Alle N Assets auswählen** an; eine gekürzte Liste nennt die Grenzen (Assets, Unterstandorte und Abfragen bei Snipe-IT je Anfrage).
- **Eine Seite je Antwort:** die Assets; **Welcher Standort?**, wenn mehrere Standorte den Code tragen (bis zu 10, jeder mit einem Link **Öffnen**); **Kein Standort mit diesem Code oder dieser ID**, nur nachdem Snipe-IT gefragt wurde und nichts fand; **Snipe-IT ist nicht erreichbar**, was sagt, dass über den Code nichts bekannt ist; der ruhige Hinweis, dass der Code zu kurz ist; **Das ist kein Standortcode** für einen Text, der keiner sein kann (er wird nicht an Snipe-IT geschickt, und die Seite sagt das); und **Snipe-IT ist nicht eingerichtet**, mit dem Weg zu den Einstellungen.
- **Scannen:** Der Link auf einem Standort-Etikett oder der Text `loc:<Code>` öffnet diese Seite.

Der Code wird je Anfrage einmal gesucht. Die Ausgänge sind feste Texte, die den gesendeten Code nie wiederholen:

- **404 `location_not_found`**: Kein Standort hat diesen Code.
- **409 `app-lookup-ambiguous`**: Mehrere Standorte tragen den Code; die Antwort nennt bis zu 10 davon (`id`, `name`) und wie viele es insgesamt sind, damit du den richtigen über sein `loc:<id>` scannen kannst.
- **422 `app-lookup-too-broad`**: Der Code trifft zu viele Standorte, um sie zu lesen; nimm einen längeren Code.
- **503**: Snipe-IT ist nicht eingerichtet; **502**: Snipe-IT ist ausgefallen oder hat nicht rechtzeitig geantwortet.

Die Zeilen tragen keine Person: Der Schalter **Personennamen anzeigen** ändert hier nichts, weil die Person, an die ein Asset ausgegeben ist, nie Teil einer Zeile ist. Aus einem Skript: `GET /api/v1/lookup/snipeit/loc/{Code oder Id}/assets?page=&page_size=&include_sublocations=` (Lesezugriff). Siehe die [API-Referenz](/de/developers/api/).

## Details zum Eintrag

Die Seite eines Eintrags zeigt unter den Druckknöpfen **Details aus Snipe-IT**. Bei einem Asset: Inventarnummer, Name, Modell, Hersteller, Seriennummer, Kategorie, Status, ausgegeben an (mit dem Tag der Ausgabe, nur bei eingeschalteten Personennamen), Standort, Standard-Standort, Firma, Lieferant, Kaufdatum, Kaufpreis, letzte und nächste Prüfung. Bei einem Standort: Name, Code, übergeordneter Standort, Adresse und Zahl der Assets. Felder, die in Snipe-IT leer sind, werden nicht gezeigt. Datumsangaben erscheinen im Format deiner Sprache; der Preis ist ein reiner Betrag, weil Snipe-IT die Kosten eines Assets ohne Währung schickt. Der Tag der Ausgabe ist der eigene Wert von Snipe-IT in der Zeitzone des Snipe-IT-Servers und wird unverschoben gezeigt: Es ist der Tag, den die Seite von Snipe-IT selbst zeigt, und der kann nahe Mitternacht vom Tag in deiner Zeitzone abweichen.

**„Ausgegeben an“ ist standardmäßig verborgen.** Das Feld nennt eine Person; die Zeile sagt deshalb nur, dass das Asset ausgegeben ist, nicht an wen, bis ein Admin **Personennamen anzeigen** im Bereich **Details zum Eintrag** unter **Einstellungen > Integrationen > Snipe-IT** einschaltet (die Einstellung `integrations.snipeit.show_person_names`, standardmäßig aus). Solange sie aus ist, liest der Hub den Namen gar nicht erst aus Snipe-IT: Er steht in keiner Antwort, keinem Suchergebnis, keiner Logzeile und keiner Fehlermeldung, und die Suche schaut nicht darauf, wer ein Asset hat (ein getippter Name findet ein Asset nur, wenn er auch in einem der gleich genannten Felder steht): Solange der Schalter aus ist, sucht der Hub Assets nur nach Inventarnummer, Name, Seriennummer, Modell, Modellnummer, Hersteller, Kategorie, Status, Standort, Standard-Standort, Firma und Lieferant und Standorte nach Name und Adresse, weil die eigene Suche von Snipe-IT auch die Person fände, an die ein Asset ausgegeben ist. Notizen, benutzerdefinierte Felder und die Bestellnummer werden nicht durchsucht. Der Text gilt als eine Wortfolge in einem Feld, bei Assets und Standorten gleich („rotes Laptop“ findet „Rotes Laptop Raum“, nicht „Laptop Raum rot“). Ein führendes `!`, `not:`, `is:` oder `is_not:` wird nicht als Operator an Snipe-IT weitergegeben, und `%` und `_` sind gewöhnliche Zeichen. Die Suche liest höchstens 200 Standorte und 200 Assets (die Liste sagt dann, dass es mehr gibt), und ihre Seiten teilen sich 30 Sekunden lang eine Abfrage. Diese Suche stützt sich auf den Feldfilter (`filter` mit `filter_operator=or`), der auf **Snipe-IT 8.8.7 geprüft** wurde; andere Versionen sind ungetestet. Ein älteres Snipe-IT, das den Filter ignoriert, zeigt weniger Zeilen, nie eine Person. Für die volle Suche von Snipe-IT den Schalter einschalten. Der Status, etwa „Deployed“, ist nicht personenbezogen und wird immer gezeigt. Wer den Schalter einschaltet, sieht die Namen ab dann; solange er aus war, wurde nichts gespeichert. Eine Seite, die schon in einem anderen Browser-Tab oder auf einem anderen Gerät offen ist, zeigt weiter, was sie zeigt, bis sie neu lädt; die Seite, auf der du den Schalter gespeichert hast, verwirft die Namen sofort.

Aus einem Skript: `GET /api/v1/lookup/snipeit/{tag}/details` (Lesezugriff). Ein verborgenes Feld hat `value: null`, sein Schlüssel steht in `restricted`. Siehe die [API-Referenz](/de/developers/api/).
