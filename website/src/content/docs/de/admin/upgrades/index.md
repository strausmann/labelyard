---
title: Aktualisieren
description: Image-Tags, wie du aktualisierst und was du vor einem größeren Schritt lesen solltest.
sidebar:
  order: 1
  label: Tags und Aktualisieren
---

## Image-Tags

Jede stabile Version erscheint in der GitHub Container Registry und auf Docker Hub, für `linux/amd64` und `linux/arm64`, mit diesen Tags:

| Tag | Beispiel für 1.6.0 | Nimm ihn, wenn |
|---|---|---|
| `1.6.0` | genau diese Version | du alles reproduzierbar haben willst |
| `1.6` | neuester Patch von 1.6 | du Fehlerbehebungen automatisch willst |
| `1` | neueste Version von 1.x | du bei der Hauptversion bleibst und neue Funktionen willst |
| `latest` | neueste stabile Version | dir alles Neue recht ist |

Vorabversionen wie `1.6.0-rc.1` bekommen nur ihren vollen Versions-Tag, nie `latest`, `1` oder `1.6`.

## Aktualisieren

1. Lies die [Versionshinweise](https://github.com/strausmann/labelyard/releases) aller Versionen zwischen deiner und der neuen.
2. Mach eine [Sicherung](/de/admin/backups/).
3. Ändere den Tag in deiner Compose-Datei, dann:

   ```bash
   docker compose pull
   docker compose up -d
   ```

Datenbankmigrationen laufen beim Start. Dein Daten-Volume, deine Schlüssel und Einstellungen bleiben erhalten.

## Was das Anhalten macht

`docker compose up -d` hält den alten Container an, bevor der neue startet, ebenso `docker stop` und `docker compose down`. Der Hub beendet sich von selbst, meist innerhalb einer Sekunde und höchstens etwa 8 Sekunden nach dem Signal. Das passt in die 10 Sekunden, die Docker standardmäßig erlaubt. Du brauchst kein `stop_grace_period`, und es zu erhöhen bringt nichts: Der Hub wartet für einen laufenden Druck höchstens 5 Sekunden ab dem Signal.

- **Neue Drucke werden ab dem Signal abgewiesen.** Ein Druck, eine Wiederholung, ein Webhook, ein Kept-Etikett, ein Bogen oder ein ASN-Auftrag antwortet mit `503`, dem Code `hub_stopping` und einem `Retry-After`-Header; die Bogen- und ASN-Routen senden ihn in ihrem eigenen Fehlerkörper, die anderen als Problem. Nichts wird gespeichert und nichts gedruckt, ein Absender, der nach dem Neustart noch einmal sendet, druckt also nicht doppelt. Ein ASN-Auftrag fragt, bevor er Paperless fragt und bevor er einen Bogen anlegt; einen Bogen, den er schon angelegt hatte, löscht er wieder, wenn nie etwas darauf war (der nächste Bogen bekommt den nächsten Code). Etiketten, die schon in der Warteschlange standen und nie gesendet wurden, bleiben dort. Sie drucken nach dem Neustart.
- **Ein Grocy- oder Kept-Etikett, das kurz vor dem Signal angenommen wurde** (Antwort `202`) und erst bei der Übergabe an die Warteschlange abgewiesen wird, endet als **fehlgeschlagen** mit `hub_stopping`. Der Absender erfährt es nicht noch einmal; drucke das Etikett nach dem Neustart aus der Auftragsliste noch einmal.
- **Offene Browser-Tabs** verbinden sich von selbst neu. Nach einigen Sekunden ohne den Live-Strom zeigt die Seite „Live-Updates pausiert“, bis der neue Hub antwortet.
- **Ein Etikett, das in diesem Moment gesendet wird,** bekommt bis zu 5 Sekunden ab dem Signal, um fertig zu werden. Wird es dann noch gesendet, wird es abgebrochen und als **Durch Neustart unterbrochen** (`failed_restart`) gespeichert. Das heißt weder fehlgeschlagen noch gedruckt: Der Auftrag sagt, dass das Etikett gedruckt sein kann oder nicht. Sieh am Drucker nach und drucke das Etikett noch einmal, wenn es nicht herausgekommen ist.
- **Eine Bogenseite** bekommt diese Wartezeit nur, solange ihr Dokument an den Drucker gesendet wird. Eine Seite, die gerade gezeichnet wird, wird sofort abgebrochen (nichts hat den Drucker erreicht: Ihre Zellen und Paperless-Nummern sind beim nächsten Start wieder frei), und eine Seite, die der Drucker schon hält, wird ebenfalls sofort abgebrochen: Der Drucker behält sie, und der nächste Start verfolgt sie weiter. Eine Seite, die beim Senden abgebrochen wird, behält ihre Zellen als **unbestätigt**, und ihre Paperless-Nummern bleiben belegt. Eine Seite kann auch im kurzen Moment zwischen dem Start des Auftrags und der ersten Notiz darüber, was sie tut, zurückbleiben; sie wird genauso gehalten, obwohl die Seite nie den Drucker erreicht hat. Gib diese Nummern von Hand frei.
- **Ein Etikett, das noch nicht gesendet war,** als das Anhalten kam, wird als **fehlgeschlagen** mit dem Code `not_started` gespeichert. Ein Beispiel ist ein Etikett, während der Hub noch den Status des Druckers las. Es wurde nichts gedruckt, drucke es also noch einmal. Eine Bogenseite, die abgebrochen wurde, während sie gezeichnet wurde, gibt ihre Zellen und ihre Paperless-Nummern beim nächsten Start frei.
- **Ein Drucker, der gar nicht antwortet.** Ein QL-Drucker, der seine Verbindung nicht annimmt, kann ein Senden über die 10 Sekunden hinaus festhalten. Docker beendet den Hub dann mit dem Exit-Code 137. Dabei geht nichts verloren: Die Datenbank ist geschlossen, und das Etikett ist schon als unterbrochen gespeichert. P-touch-Drucker geben nach 5 Sekunden auf. Dasselbe gilt für eine Seite, die noch gezeichnet oder gesendet wird: Der Thread, der sie zeichnet oder sendet, kann den Hub am Beenden hindern, bis er fertig ist oder Docker den Hub beendet, und die Seite ist dann schon wie oben beschrieben gespeichert.
- **Ein zweites Stopp-Signal** (ein zweites `docker kill` oder zweimal Strg+C) beendet den Hub sofort ohne diese Schritte. Ein Etikett, das gerade gesendet wurde, bleibt „in Druck“ und wird beim nächsten Start als unbekannt abgeschlossen.

Aktualisiere, wenn nichts druckt.

## Größere Schritte

- [Du kommst von Label Printer Hub](/de/admin/upgrades/from-label-printer-hub/): Labelyard 1.6.0 ist das umbenannte Projekt. Images, Befehl und Umgebungspräfix sind neu; Daten und API bleiben.
- Von 1.4.x: Version 1.5.0 hat alle API-Routen ohne Aliase unter `/api/v1/` verschoben. Passe zuerst Skripte, Proxy-Regeln und Lesezeichen an; die [Versionshinweise zu 1.5.0](https://github.com/strausmann/labelyard/releases/tag/v1.5.0) listen die verschobenen Pfade.
- [Aktualisieren auf 1.7.0](/de/admin/upgrades/to-1-7-0/): Drucker-Antworten melden `connection.snmp.community_set` statt der SNMP-Community, und ein Admin-Schlüssel lässt sich nicht mehr auf Drucker beschränken (`422` `admin_key_not_restrictable`).
- [Aktualisieren innerhalb von 1.7.x](/de/admin/upgrades/to-1-7-x/): Lese- und Druckschlüssel erhalten `connection.host`, `connection.port` und `connection.snmp` eines Banddruckers nicht mehr, und `last_error` eines Banddruckers nennt nur die Fehlerklasse.
- [Aktualisieren auf 1.8.0](/de/admin/upgrades/to-1-8-0/): Zurück zu 1.7.x geht es mit dem Downgrade aus dem 1.8.0-Image oder der Sicherung; alte Auftragsfehler mit freiem Text werden einmal auf den festen Text ihres Codes umgeschrieben; die Abfragen eines Stapels teilen sich eine Frist (`lookup-timeout`).
- [Auf 1.9.0 aktualisieren](/de/admin/upgrades/to-1-9-0/): Der Warenkorb wurde zum Druck-Eingang auf dem Server und zieht beim ersten Besuch von selbst um; Grocys Etiketteneinstellungen wurden zu einem Standard plus Regeln und drucken wie vorher; Paperless druckt ASN-Etiketten, sobald du eine Serie anlegst; Suche, Eintragsseiten und Standortseiten sind neu; Namen von Personen sind standardmäßig verborgen; zurück auf 1.8.x geht es mit dem Downgrade aus dem 1.9.0-Image oder der Sicherung, und beides vergisst, welche ASN-Nummern gedruckt wurden; die älteren Webhooks bleiben gleich.
