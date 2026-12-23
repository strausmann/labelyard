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

`docker compose up -d` hält den alten Container an, bevor der neue startet, ebenso `docker stop` und `docker compose down`. Der Hub beendet sich von selbst, meist innerhalb einer Sekunde und höchstens nach etwa 7 Sekunden, innerhalb der 10 Sekunden, die Docker standardmäßig erlaubt: Du brauchst kein `stop_grace_period`, und es zu erhöhen bringt nichts, weil der Hub für einen laufenden Druck nicht länger wartet.

- **Offene Browser-Tabs** verbinden sich von selbst neu. Nach einigen Sekunden ohne den Live-Strom zeigt die Seite „Live-Updates pausiert“, bis der neue Hub antwortet.
- **Ein Etikett, das in diesem Moment gesendet wird,** wird nach etwa einer Sekunde abgebrochen und als **Durch Neustart unterbrochen** (`failed_restart`) gespeichert, nicht als fehlgeschlagen und nicht als gedruckt: Der Auftrag sagt, dass das Etikett gedruckt sein kann oder nicht. Sieh am Drucker nach und drucke das Etikett noch einmal, wenn es nicht herausgekommen ist. Eine Bogenseite behält ihre Zellen als **unbestätigt**, und ihre Paperless-Nummern bleiben belegt. Aktualisiere, wenn nichts druckt.

## Größere Schritte

- [Du kommst von Label Printer Hub](/de/admin/upgrades/from-label-printer-hub/): Labelyard 1.6.0 ist das umbenannte Projekt. Images, Befehl und Umgebungspräfix sind neu; Daten und API bleiben.
- Von 1.4.x: Version 1.5.0 hat alle API-Routen ohne Aliase unter `/api/v1/` verschoben. Passe zuerst Skripte, Proxy-Regeln und Lesezeichen an; die [Versionshinweise zu 1.5.0](https://github.com/strausmann/labelyard/releases/tag/v1.5.0) listen die verschobenen Pfade.
- [Aktualisieren auf 1.7.0](/de/admin/upgrades/to-1-7-0/): Drucker-Antworten melden `connection.snmp.community_set` statt der SNMP-Community, und ein Admin-Schlüssel lässt sich nicht mehr auf Drucker beschränken (`422` `admin_key_not_restrictable`).
- [Aktualisieren innerhalb von 1.7.x](/de/admin/upgrades/to-1-7-x/): Lese- und Druckschlüssel erhalten `connection.host`, `connection.port` und `connection.snmp` eines Banddruckers nicht mehr, und `last_error` eines Banddruckers nennt nur die Fehlerklasse.
- [Aktualisieren auf 1.8.0](/de/admin/upgrades/to-1-8-0/): Zurück zu 1.7.x geht es mit dem Downgrade aus dem 1.8.0-Image oder der Sicherung; alte Auftragsfehler mit freiem Text werden einmal auf den festen Text ihres Codes umgeschrieben; die Abfragen eines Stapels teilen sich eine Frist (`lookup-timeout`).
- [Auf 1.9.0 aktualisieren](/de/admin/upgrades/to-1-9-0/): Der Warenkorb wurde zum Druck-Eingang auf dem Server und zieht beim ersten Besuch von selbst um; Grocys Etiketteneinstellungen wurden zu einem Standard plus Regeln und drucken wie vorher; zurück auf 1.8.x geht es mit dem Downgrade aus dem 1.9.0-Image oder der Sicherung; die älteren Webhooks bleiben gleich.
