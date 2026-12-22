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
| Zu langsam | Die App hat nicht rechtzeitig geantwortet. Treffer, die sie schon geliefert hatte, werden gezeigt. |
| Fehler | Die App hat etwas geantwortet, das der Hub nicht verwenden konnte. |

Eine App, die nicht eingerichtet ist, hat keine Gruppe. Eine fehlgeschlagene Gruppe lässt sich einzeln wiederholen.

## „N+“ und „Alle anzeigen“

Die meisten Apps melden, wie viele Einträge passen. Kept zählt nicht, deshalb zeigt seine Gruppe die Zahl mit einem Plus, zum Beispiel „6+“: Es sind mindestens so viele. Auch eine Suche, die Kept nicht rechtzeitig beenden konnte, zeigt das Plus.

„Alle anzeigen“ öffnet die eigene Liste der App mit demselben Text. Sie blättert durch alle Treffer, damit nichts stillschweigend abgeschnitten wird. Der Eintrag, der oben steht, ist dort ebenfalls aufgeführt; die Liste kann deshalb einen mehr enthalten als die Zahl in der Gruppe. Die Liste nimmt auch einen leeren Text und zeigt dann alle Einträge, die neuesten zuerst.

Der Text, nach dem du suchst, wird nie in die Protokolle des Hubs geschrieben.
