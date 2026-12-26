---
title: Suche
description: Eine Suche über Snipe-IT, Grocy, Spoolman und Kept, was Teilergebnisse bedeuten und was „Alle anzeigen“ tut.
---

Das Suchfeld fragt alle verbundenen Apps gleichzeitig: Snipe-IT, Grocy, Spoolman und Kept. Die Antwort hat je App eine Gruppe mit den ersten Treffern und der Zahl der Treffer, die die App meldet. Gib mindestens zwei Zeichen ein.

## Genaue IDs zuerst

Ist dein Text die ID eines Eintrags, steht dieser Eintrag oben und fehlt in seiner Gruppe. IDs sind eine Inventarnummer, eine Zahl (`12` oder `#12`), ein Etikettenlink und ein Standort wie `loc:12`. Erkennen zwei Apps denselben Text, erscheinen beide Einträge. Gibt es den Eintrag nicht, steht oben nichts, und die Gruppe zeigt ihre gewöhnlichen Treffer.

Ein gewöhnliches Wort ist keine ID. Ein Wort wie `garage` ist nach seinen Buchstaben eine gültige Kept-Kurz-ID, und ein Wort wie `laptop` nach seinen Zeichen eine gültige Snipe-IT-Inventarnummer. Der Hub behandelt sie nur als ID, wenn es den Eintrag gibt. Auch ein Kept-Code mit Bindestrich (`7KQ-4MZ`) gehört dazu; Wörter wie `hot-dog` sind keine ID.

## Teilergebnisse

Eine App, die langsam, nicht erreichbar oder defekt ist, hält die Suche nicht auf. Ihre Gruppe sagt, was passiert ist, und die anderen Gruppen antworten trotzdem:

| Status | Bedeutung |
|---|---|
| Nicht erreichbar | Der Hub konnte die App nicht erreichen. |
| Zu langsam | Die App hat nicht rechtzeitig geantwortet. Treffer, die sie schon geliefert hatte, werden gezeigt und als teilweise gekennzeichnet. |
| Fehler | Die App hat etwas geantwortet, das der Hub nicht verwenden konnte. |

Eine App, die nicht eingerichtet ist, hat keine Gruppe. Eine fehlgeschlagene Gruppe lässt sich einzeln wiederholen: **\<App\> erneut durchsuchen** fragt nur diese App und setzt ihre Antwort in die Liste, die anderen Gruppen bleiben, wie sie sind.

## „N+“ und „Alle anzeigen“

Die meisten Apps melden, wie viele Einträge passen. Kept zählt nicht, deshalb zeigt seine Gruppe die Zahl mit einem Plus, zum Beispiel „6+“: Es sind mindestens so viele. Auch eine Suche, die Kept nicht rechtzeitig beenden konnte, zeigt das Plus.

„Alle anzeigen“ öffnet die Seite der App mit deinem Text in **Diese Liste filtern**. Die Liste lädt 50 Treffer auf einmal, **Mehr anzeigen** holt die nächsten, bis zum letzten. Der Eintrag, der oben steht, ist dort ebenfalls aufgeführt; die Liste kann deshalb einen mehr enthalten als die Zahl in der Gruppe, und die Seite sagt das. Bei Kept behält die Zahl ihr Plus, solange es noch etwas zu laden gibt. Die Liste nimmt auch einen leeren Text und zeigt dann, was die App hat: Grocy nach Namen, Snipe-IT zuerst die Standorte und dann die neuesten Assets, Spoolman die neuesten Spulen, Kept die neuesten Gegenstände.

Der Text, nach dem du suchst, wird nie in die Protokolle des Hubs geschrieben.

## In der Kopfleiste und auf dem Telefon

Die Suche über alle Integrationen steht in einem Dialog mit eigenem Feld und einem **Schließen**-Knopf. Auf dem Desktop tippst du ins Feld der Kopfleiste: Sein erster Vorschlag ist **Alle Integrationen nach … durchsuchen**, und **Enter** (oder ein Klick) öffnet den Dialog mit deinem Text. Drucker, Aufträge und der direkte Abruf einer ID stehen wie bisher in der Kopfleiste. Auf dem Telefon öffnet die Lupe den Dialog; er füllt die Bildschirmhöhe, und Feld, erste Treffer und **Schließen** bleiben bei geöffneter Tastatur im Blick. Der Rest scrollt im Dialog.

- **Tastatur:** Bei einem Namen ist der erste Treffer aktiv, vor Druckern oder Aufträgen, die die Kopfleiste auch fand; bei einer ID steht ihr direkter Abruf zuerst. **Pfeil hoch** und **runter** bewegen über die Treffer, **Enter** öffnet den aktiven, **Escape** schließt den Dialog. **Enter** bei einem gewöhnlichen Namen öffnet den ersten Treffer; ist die Antwort noch nicht da, öffnet er ihn, sobald sie ankommt.
- **Zahlen:** Die Zeile unter dem Feld sagt, was gefunden wurde, zum Beispiel „7 Ergebnisse in 5 Integrationen“ oder „1 genauer Treffer · 3 weitere Ergebnisse“. Eine App, die nicht geantwortet hat, zählt nicht als beantwortet: „5 Ergebnisse in 4 von 5 Integrationen“. Die Teiltreffer einer langsamen App werden mitgezählt, als Untergrenze mit Plus. Eine Zahl mit Plus ist eine Untergrenze.
- **Genauer Treffer:** Ein Eintrag, den eine ID benennt, steht zuerst, mit der App, aus der er stammt, und nicht noch einmal in seiner Gruppe. Zwei genaue Treffer werden beide gezeigt.
- **Eine App, die nicht geantwortet hat,** bekommt einen ruhigen Hinweis mit **\<App\> erneut durchsuchen** (scheitert auch der zweite Versuch, steht dort „antwortet weiterhin nicht“; der Knopf und **Alle N anzeigen** warten, solange die Liste auf dem Bildschirm zu einem älteren Text gehört), und ihre Gruppe sagt, dass diesmal nicht gesucht wurde und dass das nicht „keine Ergebnisse“ heißt. Hat keine App geantwortet, sagt der Kasten das und bietet **Einstellungen › Integrationen öffnen** an.
- **Alle N anzeigen** öffnet die Seite dieser App mit deinem Text in **Diese Liste filtern** und springt zur Liste. Am Rechner steht der Cursor im Filter; auf dem Telefon öffnet sich keine Tastatur von selbst. Kept zeigt „Alle 6+ anzeigen“. Der Filter steht in der Adresse der Seite; wer von einem Eintrag zurückkommt, sieht dieselbe Liste.
- **Sammeln:** Jeder Treffer hat **In den Druck-Eingang**, wie auf der App-Seite.
- Namen werden in jeder App gesucht, die ihre Einträge auflisten kann. Für eine ID und für Apps, die keine Einträge auflisten können, bietet der Kasten zusätzlich einen direkten Abruf an; ein Text ohne Leerzeichen, der eine Ziffer enthält, gilt als mögliche ID.

## Suche in einer App

Jede App-Seite (Snipe-IT, Grocy, Spoolman, Kept) hat ein Feld, **Suchen oder ID eingeben**. Tippe einen Namen, und die Treffer erscheinen beim Tippen, etwa 0,3 Sekunden nach der letzten Taste und ab zwei Zeichen. Tippe eine ID, und **Enter** öffnet diesen Eintrag direkt, ohne Liste.

Als ID nimmt das Feld: einen gedruckten Etikettenlink, einen Standort wie `loc:12`, eine Zahl (`12` oder `#12`), eine Inventarnummer wie `AT-0042` oder `ASN00107` und eine Kept-Kurz-ID wie `7KQ-4MZ`. Alles andere wird gesucht. Sieht ein Name zufällig wie eine ID aus, suche ihn im globalen Feld oben, das auch die Treffer auflistet.

Jeder Treffer zeigt sein Bild, seinen Namen, die Art des Eintrags und das, woran du ihn erkennst: Nummer, Modell und Seriennummer, dann Zustand und Ort. Ein Treffer ohne Bild zeigt einen ruhigen Platzhalter. Was die App nicht sendet, wird nicht gezeigt. Ein Treffer nennt nie eine Person. Der Schalter für Personennamen in den Einstellungen der App ändert nur die Eintragsseite und ob die Snipe-IT-Suche darauf schaut, wer ein Asset hat.

- **Viele Treffer:** Das Feld zeigt die ersten 50. Es sagt das, und **Alle … unten in der Liste anzeigen** setzt deinen Text in **Diese Liste filtern**, die durch alle Treffer blättert.
- **Tastatur:** Der erste Treffer ist aktiv. **Pfeil hoch** und **runter** wechseln, **Enter** öffnet den aktiven Treffer, **Escape** schließt die Liste und ein zweites **Escape** leert das Feld.
- **Öffnen oder sammeln:** Ein Klick auf die Zeile öffnet den Eintrag. **In den Druck-Eingang** rechts legt ihn in den [Druck-Eingang](/de/using/print-inbox/), ohne ihn zu öffnen.
- **Schließen:** Die Liste schließt sich, wenn du das Feld verlässt, und kommt wieder, wenn du zurückkehrst. Die Schaltfläche **×** im Feld leert es und lässt den Cursor dort.
- **Keine Ergebnisse für „…“** ist eine normale Antwort und wird auch so gesagt. Ist die App nicht erreichbar, sagt die Seite das, ohne deinen Text zu wiederholen, und **Erneut suchen** fragt noch einmal. Konnte die App nicht jeden Eintrag einer sehr großen Sammlung lesen, sagt die Seite das; gib die ID ein, um den zu öffnen, der dir fehlt.
- **Auf dem Telefon** bleiben das Feld und die ersten Treffer bei geöffneter Bildschirmtastatur sichtbar.
