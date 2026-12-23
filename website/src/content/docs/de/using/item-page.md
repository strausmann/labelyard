---
title: Die Eintragsseite
description: "Was die Eintragsseite für einen Eintrag aus Snipe-IT, Grocy, Spoolman oder Kept zeigt: das Bild, die Etikettenvorschau, die Druckeinstellungen und die Details aus der App."
---

Wer ein Etikett scannt oder ein Suchergebnis öffnet, sieht die Eintragsseite. Auf dem Handy von oben nach unten:

1. **Titel und Bild.** Das Bild kommt über den Hub aus der App: Der Hub holt es mit der Adresse und dem Token der App und gibt deinem Browser eine kleine Kopie, der Browser spricht also nie mit der App. Ein Eintrag ohne Bild, oder dessen Bild nicht lädt, zeigt einen gestrichelten Platzhalter in derselben Größe. Fehlt ein erwartetes Bild, sagt eine Zeile das; alles andere funktioniert weiter.
2. **Vorschau** des Etiketts.
3. **Drucken**: Drucker, Layout, Anzahl, **Jetzt drucken** und **In den Druck-Eingang**.
4. **Details aus der App.** Die festen Angaben, die die Integration zu diesem Eintrag meldet, bei einem Snipe-IT-Asset zum Beispiel Inventarnummer, Modell, Hersteller, Seriennummer, Kategorie, Status, Standort, Firma, Lieferant, Kaufdatum und -preis sowie die Prüfdaten. Die Zeile neben der Überschrift sagt, wie frisch sie sind.

Auf einem breiten Bildschirm stehen Vorschau und Details links und die Druckeinstellungen rechts. Auf dem Handy stehen die Details immer unter den Druckeinstellungen, sie schieben die Knöpfe also nie aus der Reichweite, auch nicht, wenn die Bildschirmtastatur den größten Teil des Bildschirms belegt.

## Was die Details zeigen

- **Angaben, zu denen die App keinen Wert hat, fehlen.** Es gibt keine Zeile mit „Keine“.
- **Bezeichnungen, Datum, Beträge und Zahlen folgen deiner Sprache.** Die Namen der Zeilen („Seriennummer“, „Kaufpreis“, …) übersetzt die Weboberfläche des Hubs.
- **Zusammengehörige Angaben teilen sich eine Zeile.** Standort und Standard-Standort lesen sich „Büro · Platz 4 (Standard: Büro)“, Kaufdatum und -preis „14.03.2025 · 1.249,00 EUR“ unter **Gekauft**, ein Empfänger „Sam Beispiel (ausgegeben am 03.11.2026)“. Gibt es nur eine Angabe eines Paars, steht sie mit ihrer eigenen Bezeichnung da.
- **Datum, Beträge und Zahlen folgen deiner Sprache.** `2025-03-14` steht auf Englisch als „14 Mar 2025“, auf Deutsch als „14.03.2025“; ein Betrag mit Währung als „EUR 1,249.00“ oder „1.249,00 EUR“. Ein Betrag ohne Währung erscheint als einfache Zahl.
- **Eine Person bleibt verborgen, solange ein Admin es nicht erlaubt.** Eine Zeile, die eine Person nennt, etwa „Ausgegeben an“ in Snipe-IT, zeigt Punkte und die Marke **Verborgen** mit einem Satz dazu, wo ein Admin das ändert. Die Einstellung heißt **Personennamen anzeigen** unter **Einstellungen › Integrationen** der jeweiligen App. Der Tag der Ausgabe gehört zur Person und wird mit dem Namen verborgen. Der Status, etwa „Deployed“, ist nicht personenbezogen und erscheint immer. Siehe [Snipe-IT](/de/integrations/snipe-it/).

## Wenn die Details nicht laden

Antwortet die App nicht, sagt das Feld, dass die Details nicht geladen werden konnten, und bietet **Erneut versuchen** an. Das Drucken hängt nicht von den Details ab und funktioniert weiter. Eine App ohne Details zu ihren Einträgen zeigt kein Feld.
