---
title: Upgrades
description: Image tags, how to update, and what to read before a bigger step.
sidebar:
  order: 1
  label: Tags and updating
---

## Image tags

Every stable release is published to the GitHub Container Registry and to Docker Hub, for `linux/amd64` and `linux/arm64`, with these tags:

| Tag | Example for 1.6.0 | Use when |
|---|---|---|
| `1.6.0` | exact version | You want full reproducibility |
| `1.6` | latest patch of 1.6 | You want bug fixes automatically |
| `1` | latest release of 1.x | You stay on the major version and get features |
| `latest` | most recent stable release | Anything new is fine |

Pre-releases such as `1.6.0-rc.1` get only their full version tag, never `latest`, `1` or `1.6`.

## Updating

1. Read the [release notes](https://github.com/strausmann/labelyard/releases) of every release between yours and the new one.
2. Take a [backup](/admin/backups/).
3. Change the tag in your compose file, then:

   ```bash
   docker compose pull
   docker compose up -d
   ```

Database migrations run at start. Your data volume, keys and settings carry over.

## What stopping does

`docker compose up -d` stops the old container before it starts the new one, and so does `docker stop` or `docker compose down`. The hub ends by itself, usually within a second and at most about 8 seconds after the signal. That fits the 10 seconds Docker allows by default. You do not need `stop_grace_period`, and raising it gives nothing: the hub waits no longer than 5 seconds from the signal for a running print.

- **New prints are refused from the signal on.** A print, a retry, a webhook, a Kept label, a sheet or an ASN job answers `503` with the code `hub_stopping` and a `Retry-After` header; the sheet and ASN routes send it in their own error body, the others as a problem. Nothing is stored and nothing prints, so a sender that tries again after the restart does not print twice. An ASN job asks before it asks Paperless and before it makes a sheet; a sheet it had already made is deleted again when nothing was ever on it (the next sheet gets the next code). Labels that were already waiting in the queue and were never sent stay queued. They print after the restart.
- **A Grocy or Kept label that was accepted just before the signal** (answer `202`) and is refused only when it is handed to the queue ends as **failed** with `hub_stopping`. The sender is not told again; print the label again from the jobs list after the restart.
- **Open browser tabs** reconnect on their own. After a few seconds without the live stream the page shows "Live updates paused" until the new hub answers.
- **A label that is being sent at that moment** gets up to 5 seconds from the signal to finish. If it is still being sent then, it is cut off and stored as **Interrupted by a restart** (`failed_restart`). That is neither failed nor printed: the job says the label may or may not have printed. Check the printer, and print the label again if it did not come out.
- **A sheet page** gets that wait only while its document is being sent to the printer. A page that is being drawn is cut at once (nothing reached the printer: its cells and Paperless numbers are free again at the next start), and a page the printer already holds is cut at once too: the printer keeps it and the next start follows it again. A page cut off while it is being sent keeps its cells **unconfirmed**, and its Paperless numbers stay held. A page can also be left in the short moment between the start of the job and the first note of what it is doing; that is held the same way, although the page never left. Release those numbers by hand.
- **A label that was not sent yet** when the stop came is stored as **failed** with the code `not_started`. An example is a label while the hub was still reading the printer's status. Nothing was printed, so print it again. A sheet page that was cut off while it was being drawn frees its cells and its Paperless numbers at the next start.
- **A printer that does not answer at all.** A QL printer that does not answer its connection can keep a send running past the 10 seconds. Docker then ends the hub with exit code 137. Nothing is lost by that: the database is closed, and the label is already stored as interrupted. P-touch printers give up after 5 seconds. The same holds for a page that is still being drawn or sent: the thread that draws or sends it can keep the hub from ending until it is done or Docker ends it, and the page is already stored as described above.
- **A second stop signal** (a second `docker kill`, or Ctrl+C twice) ends the hub at once without these steps. A label that was being sent stays "printing" and is settled as unknown at the next start.

Update when nothing is printing.

## Bigger steps

- [Coming from Label Printer Hub](/admin/upgrades/from-label-printer-hub/): Labelyard 1.6.0 is the renamed project. Images, command and environment prefix changed; data and API stay.
- From 1.4.x: release 1.5.0 moved every API route under `/api/v1/` without aliases. Update scripts, proxy rules and bookmarks first; the [1.5.0 release notes](https://github.com/strausmann/labelyard/releases/tag/v1.5.0) list the moved paths.
- [Upgrading to 1.7.0](/admin/upgrades/to-1-7-0/): printer responses report `connection.snmp.community_set` instead of the SNMP community, and an admin key can no longer be limited to printers (`422` `admin_key_not_restrictable`).
- [Upgrading within 1.7.x](/admin/upgrades/to-1-7-x/): read and print keys no longer receive a tape printer's `connection.host`, `connection.port` and `connection.snmp`, and a tape printer's `last_error` names the error class only.
- [Upgrading to 1.8.0](/admin/upgrades/to-1-8-0/): the way back to 1.7.x is the downgrade from the 1.8.0 image or the backup; old free-text job errors are rewritten once to the fixed text of their code; the lookups of a batch share one deadline (`lookup-timeout`).
- [Upgrading to 1.9.0](/admin/upgrades/to-1-9-0/): the cart became the server-side print inbox and moves over by itself on the first visit; Grocy's label settings became a default plus rules and print as before; Paperless prints ASN labels once you add a series; search, item pages and location pages are new; names of people are hidden by default; the way back to 1.8.x is the downgrade from the 1.9.0 image or the backup, and both forget which ASN numbers were printed; the older webhooks are unchanged.
