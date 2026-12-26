---
title: Bild-Cache
description: Welche Bilder der Hub aus deinen Apps behält, wie viel Platz sie brauchen und wie du sie löschst.
sidebar:
  label: Bild-Cache
---

Suchergebnisse und Eintragsseiten zeigen ein Bild des Eintrags, wenn die App eins hat. Der Browser spricht dafür nie mit der App: Der Hub holt das Bild mit der Adresse und dem Token der App, macht daraus ein kleines eigenes Bild (WebP, bei Transparenz PNG; 160 px für Listen, 640 px für die Eintragsseite) und behält diese Kopie auf der Platte. Der Browser bekommt die Kopie. Adresse und Token der App erreichen den Browser nie.

## Was gespeichert wird

- Eine kleine Datei je Artikel, Größe und Integration unter `LABELYARD_IMAGE_CACHE_DIR` (Standard `/data/image-cache`, im Daten-Volume). Die ID des Artikels steht nur als Hash im Dateinamen.
- Bilder von Spoolman zeichnet der Hub selbst; sie werden nicht gespeichert.
- „Dieser Artikel hat kein Bild“ und „der Hub hat dieses Bild abgelehnt“ (falscher Typ, zu groß, kein Bild) merkt sich der Hub 10 Minuten, damit eine lange Liste die App nicht immer wieder fragt. Ein in der App geändertes Bild erscheint spätestens nach dieser Zeit.
- Eine Kopie, die jünger als eine Stunde ist, kommt unverändert; bei einer älteren fragt der Hub zuerst die App (mit `ETag` oder `Last-Modified` der App, was sie sendet) und behält die Kopie, wenn sich nichts geändert hat. Antwortet die App bei dieser Prüfung nicht, zeigt der Hub die Kopie, die er schon hat. Ist die App gar nicht erreichbar (ihr Name lässt sich nicht auflösen, oder es kommt keine Verbindung zustande), fragt der Hub sie eine Minute lang nicht erneut; Bilder ohne Kopie schlagen in dieser Minute sofort fehl. Ein Bild, das zu langsam kommt oder unterwegs abbricht, startet diese Pause nicht allein: Erst wenn drei verschiedene Bilder nacheinander so scheitern, ohne dass dazwischen ein Bild ankommt, gilt die App als nicht erreichbar. Eine Fehlerantwort zu einem einzelnen Bild und die eigene Arbeit des Hubs (Bild verkleinern, Cache schreiben) starten sie nie.

## Welche Bilder angenommen werden

- JPEG, PNG und WebP, bis 5 MiB.
- Bis 40 Megapixel; ein WebP bis 24 Megapixel (6000 × 4000), weil sein Dekodieren viel mehr Speicher kostet.
- Breite und Höhe je bis 30.000 Pixel. Ein sehr langes, schmales Bild kostet weit mehr Speicher, als seine Fläche vermuten lässt; Telefon-Panoramen sind etwa 16.000 breit.
- Ein progressives JPEG mit bis zu 100 Scans, über 15 Megapixel weniger (37 bei 40 Megapixeln). Übliche Programme schreiben etwa 10.
- Ein JPEG mit Huffman-Kodierung, wie es Kameras und Bildprogramme schreiben. Arithmetisch kodierte, verlustfreie und hierarchische JPEG werden abgelehnt.
- Eine Datei mit überfülltem oder ungewöhnlichem Aufbau wird abgelehnt, bevor sie dekodiert wird: Hunderte zusätzliche Segmente oder Chunks, mehr als 16 komprimierte Text- oder Profil-Chunks in einem PNG, Marker, die ein JPEG normalerweise nicht enthält. Bilder von Telefonen, Kameras und Bildbearbeitungsprogrammen samt EXIF, Farbprofil und XMP liegen weit unter diesen Grenzen.

Ein abgelehntes Bild erscheint als Platzhalter. Speichere es mit einem Bildprogramm neu, zum Beispiel als kleineres JPEG, und lade es wieder in die App hoch.

## Im Browser

Der Browser darf ein Bild behalten, fragt den Hub aber vor jeder Verwendung (`Cache-Control: private, no-cache`); solange das Bild gleich ist, kommt ein kurzes `304` zurück. Nach dem Abmelden werden Bilder also nicht mehr aus dem Browser-Cache gezeigt. Für einen API-Schlüssel und für einen damit angemeldeten Browser haben Bilder ein eigenes Limit: das Zehnfache des [Minutenlimits](/de/admin/api-keys/#ratenlimits) des Schlüssels, als Standard also 600 pro Minute. Eine Liste anzuzeigen nimmt den übrigen Anfragen des Schlüssels und dem Drucken nichts weg. Über dem Bilder-Limit antwortet der Hub mit `429` `rate_limit_exceeded`, und das Bild erscheint als Platzhalter, bis die Seite neu geöffnet wird.

Müssen viele große Bilder gleichzeitig verkleinert werden, macht der Hub eines nach dem anderen und lässt höchstens 64 (und 64 MiB Daten) warten. Darüber hinaus wird ein Bild, von dem er keine Kopie hat, mit `429 rate_limit_exceeded` und `Retry-After` beantwortet.

## Grenzen

Du stellst sie in den Einstellungen ein (oder über die API unter `images.*`):

| Einstellung | Standard | Bedeutung |
|---|---|---|
| `images.cache_budget_mib` | 200 | Das meiste, was der Cache insgesamt halten darf. Die am längsten nicht benutzten Bilder gehen zuerst. |
| `images.cache_share_percent` | 50 | Das meiste, was eine Integration davon halten darf (10 bis 100). |
| `images.cache_ttl_days` | 7 | Ein Bild, nach dem in dieser Zeit niemand gefragt hat, wird entfernt. |

## Löschen

Ändert sich Adresse oder Token einer Integration, löscht sich deren Cache von selbst: Bilder, die mit der alten Adresse oder dem alten Token geholt wurden, erscheinen nie wieder, und ihr Platz wird im Hintergrund frei. Eine Integration löschst du von Hand mit `DELETE /api/v1/lookup/<app>/image-cache` und einem Admin-Schlüssel. Die Antwort nennt, wie viele Dateien entfernt wurden; konnten manche nicht entfernt werden, ist es ein `500` mit dem festen Code `image_cache_purge_failed`, und der Rest bleibt stehen.

Ein Token aus der Umgebung (zum Beispiel `LABELYARD_KEPT_TOKEN`) hat keine gespeicherte Kennung. Jeder Neustart des Hubs beginnt deshalb einen frischen Bilder-Cache für diese Integration: Bilder, die vor dem Neustart geholt wurden, erscheinen nicht wieder und laufen über das Platzbudget und die Zeitgrenze oben aus. Ein Token, das du in der Web-App speicherst, behält seinen Cache über Neustarts.

## Das Verzeichnis muss beschreibbar sein

Das Cache-Verzeichnis muss für den Benutzer beschreibbar sein, unter dem der Hub läuft. Im Container ist das das Daten-Volume, das die Beispiele schon unter `/data` einbinden. Lässt sich das Verzeichnis nicht beschreiben, werden Bilder trotzdem gezeigt, nur nicht behalten: Jede Anfrage fragt dann die App erneut, in denselben Grenzen (höchstens vier parallele Abrufe je Integration).
