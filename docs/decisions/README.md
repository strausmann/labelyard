<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Architecture Decision Records (ADRs)

This directory holds the binding architecture decisions for this project. Each decision is one file. A merged ADR is never edited again except its status header — a changed decision gets a new ADR that supersedes the old one (see [How we record decisions](#how-we-record-decisions)).

## Why ADRs?

So that anyone (including future-us) can answer **"why did we do it this way?"** by reading one short document — not by archeology through commits, issues, and chat logs.

## How to read

Start with [`0047-single-process-deployment.md`](0047-single-process-deployment.md), which is the highest-level decision (it replaces 0015, which replaced 0001). The others slot into it.

Each ADR follows the [Nygard format](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions): Context → Decision → Consequences.

## Index

| # | Title | Status |
|---|---|---|
| [0001](0001-two-container-architecture.md) | Two-container architecture (separate backend and frontend) | Superseded by 0015 |
| [0002](0002-python-fastapi-backend.md) | Python + FastAPI for the backend | Superseded by 0037 |
| [0003](0003-go-tailwind-htmx-pwa-frontend.md) | Go + Tailwind + HTMX + PWA for the frontend | Superseded by 0016 |
| [0004](0004-plugin-architecture-for-printer-models.md) | Plugin architecture for printer models | Superseded by 0038 |
| [0005](0005-print-queue-is-mandatory.md) | Print queue is mandatory (printer has none) | Superseded by 0039 |
| [0006](0006-status-sources-by-phase.md) | Status sources by phase (ESC i S / passive / SNMP) | Superseded by 0040 |
| [0007](0007-docker-image-tag-scheme.md) | Docker image tag scheme | Superseded by 0041 |
| [0008](0008-conventional-commits-and-semantic-release.md) | Conventional Commits + semantic-release | Superseded by 0042 |
| [0009](0009-server-sent-events-over-websockets.md) | Server-Sent Events instead of WebSockets | Superseded by 0043 |
| [0010](0010-pwa-progressive-enhancement.md) | PWA with progressive enhancement | Superseded by 0044 |
| [0011](0011-openapi-as-api-contract.md) | OpenAPI as the canonical API contract (generated client types + interactive docs) | Superseded by 0045 |
| [0012](0012-label-layout-management.md) | Label layouts are first-class, integration-scoped, multi-instance | Superseded by 0032 |
| [0013](0013-browse-cart-bulk-print-ui-pattern.md) | Browse + cart + bulk-print UI pattern | Superseded by 0046 |
| [0014](0014-pangolin-sso-and-bypass-trusted-for-all-scopes.md) | Pangolin-SSO and Bypass are trusted for all scopes | Superseded by 0019 |
| [0015](0015-single-process-deployment.md) | Single-process deployment: the backend serves the UI | Superseded by 0047 |
| [0016](0016-react-typescript-web-ui.md) | React + TypeScript web UI | Superseded by 0048 |
| [0017](0017-settings-in-database-env-locks-encrypted-secrets.md) | Settings in the database; environment locks fields; secrets encrypted | Superseded by 0049 |
| [0018](0018-decision-register.md) | Public decision register with D/V/L labels | Accepted |
| [0019](0019-proxy-headers-need-trust-token.md) | Proxy identity headers are trusted only with the trust token | Accepted |
| [0020](0020-backend-kinds-ipp-page-printers.md) | Page printers are a backend kind (IPP) with the hub's own client | Superseded by 0050 |
| [0021](0021-api-versioning.md) | Every API route lives under `/api/v1` | Superseded by 0051 |
| [0022](0022-design-system-and-app-layout.md) | Design system and app layout | Superseded by 0052 |
| [0023](0023-sheet-archive.md) | Sheet archive, physical sheets and calibration (D13–D19) | Superseded by 0053, 0054, 0055 |
| [0024](0024-runtime-printer-wiring-and-hardware-identity.md) | Printers are wired at runtime through one code path and identified by hardware | Superseded by 0056 |
| [0025](0025-milestone-branches-for-minor-and-major-releases.md) | Minor and major releases come from milestone branches | Superseded by 0057 |
| [0026](0026-rename-to-labelyard.md) | The project is called Labelyard | Superseded by 0058 |
| [0027](0027-url-token-for-the-grocy-label-webhook.md) | A print-scope key in the URL authenticates the Grocy label webhook | Superseded by 0059 |
| [0028](0028-sheet-type-catalog.md) | Sheet types ship as a catalog in the image instead of being seeded | Superseded by 0060 |
| [0029](0029-calibration-runs-and-history.md) | Every calibration print is a numbered run; a saved correction is history | Superseded by 0061 |
| [0030](0030-confirmed-tape-prints.md) | A tape print counts only when the printer confirms it | Superseded by 0062 |
| [0031](0031-licence-and-supply-chain.md) | The hub is AGPL-3.0-or-later and every image says what it contains and who built it | Accepted |
| [0032](0032-integration-plugins-and-layout-engine.md) | Integrations are entry-point plugins; a label is a content type drawn by the layout engine | Accepted |
| [0033](0033-server-computed-qr-payloads-and-internal-addresses.md) | Printed QR payloads are computed by the server; internal addresses stay with admins | Accepted |
| [0034](0034-database-migrations-and-the-way-back.md) | Database migrations and the way back | Accepted |
| [0035](0035-cut-between-labels.md) | The cut between labels follows the printer's setting | Accepted |
| [0036](0036-usb-bridge-network-exposure.md) | The USB bridge is an unauthenticated service; the operator isolates it | Accepted |
| [0037](0037-python-fastapi-backend.md) | The backend is Python with FastAPI and drives printers through existing libraries | Accepted |
| [0038](0038-printer-model-drivers.md) | Every tape-printer model is one driver, and the driver is the only place the model is described | Accepted |
| [0039](0039-print-queue.md) | Every print goes through a persistent per-printer queue, and a tape job is done only when the printer confirms it | Accepted |
| [0040](0040-status-sources.md) | The hub learns a tape printer's status from SNMP, never from commands on the print connection | Accepted |
| [0041](0041-docker-image-tag-scheme.md) | One multi-architecture image `labelyard`, tagged by release stage | Accepted |
| [0042](0042-conventional-commits-and-semantic-release.md) | Conventional Commits decide the version; semantic-release publishes it on a schedule from `main` | Accepted |
| [0043](0043-server-sent-events.md) | Live updates reach the browser as one Server-Sent Events stream of JSON frames | Accepted |
| [0044](0044-pwa-progressive-enhancement.md) | The web app is an installable PWA that works without any PWA feature and never caches the API | Accepted |
| [0045](0045-openapi-contract-scalar-docs-generated-ui-types.md) | The OpenAPI document is the API contract; `/docs` is Scalar; the UI types are generated | Accepted |
| [0046](0046-find-items-cart-and-one-batch-print.md) | Items are found by list, search, scan or ID, collected in a cart and printed as one batch | Superseded by 0074 |
| [0047](0047-single-process-deployment.md) | One process, one image: the backend serves the UI and the API | Accepted |
| [0048](0048-react-typescript-web-ui.md) | The web UI is a React + TypeScript single-page app that works without PWA features | Accepted |
| [0049](0049-settings-in-database-env-locks-sealed-secrets.md) | Settings live in the database; the environment locks fields; secrets are sealed and write-only | Accepted |
| [0050](0050-ipp-page-printers-backend-kind.md) | Page printers are a backend kind (IPP) driven by the hub's own client | Accepted |
| [0051](0051-api-versioning.md) | Every API route lives under `/api/v1`, and `/api/v1` only grows | Accepted |
| [0052](0052-design-system-and-app-layout.md) | One design system and one app layout: tokens, shell, wide-screen width, mobile rules | Accepted |
| [0053](0053-sheet-archive-model.md) | The hub owns the sheet archive: sheet types with versioned geometry, physical sheets, exchange and bounds | Superseded by 0095 |
| [0054](0054-sheet-cell-lifecycle.md) | Sheet cells are reserved at job creation, used on completion, unconfirmed when the outcome is unknown | Accepted |
| [0055](0055-sheet-code-and-feed-mark-placement.md) | The sheet code goes where the sheet type says, clear of preprinted areas, and before the feed mark | Accepted |
| [0056](0056-runtime-printer-wiring-and-hardware-identity.md) | Printers are wired at runtime through one code path, identified by hardware, and say why they are not wired | Accepted |
| [0057](0057-milestone-branches-for-minor-and-major-releases.md) | Minor and major releases come from milestone branches, with maintainer-written highlights | Accepted |
| [0058](0058-rename-to-labelyard.md) | The project is called Labelyard; names that users' data or clients depend on stay | Accepted |
| [0059](0059-url-token-for-the-grocy-label-webhook.md) | A print-scope key in the URL authenticates the Grocy label webhook, and the hub's logs never show it | Accepted |
| [0060](0060-sheet-type-catalog.md) | Sheet types ship as a catalog in the image; an admin installs and updates them | Accepted |
| [0061](0061-calibration-runs-and-history.md) | Calibration stores the printer's deviation; every calibration print is a numbered run; a saved correction is history | Accepted |
| [0062](0062-confirmed-tape-prints.md) | A tape print counts only when the printer confirms it | Accepted |
| [0063](0063-spool-label-layouts.md) | Spool labels come from a catalogue of fixed layouts; Classic and Tower replace the swatch label | Superseded by 0071 |
| [0064](0064-sheet-type-log.md) | Each sheet type keeps an internal log of what was checked and changed, written by the hub | Accepted |
| [0065](0065-geometry-suggestion-from-check-prints.md) | A check print may suggest a sheet geometry; only an admin applies it, as a new version | Accepted |
| [0066](0066-sheet-code-waiting-signal.md) | A sheet page says whether its code or feed mark is waiting, apart from having no room | Accepted |
| [0067](0067-usb-printers-through-a-network-bridge.md) | A USB-only P-touch reaches the hub through a network bridge that answers like a network printer | Accepted |
| [0068](0068-job-error-texts-are-fixed-per-code.md) | A failed job stores a fixed text per error code; the exception's own message goes to the log only | Accepted |
| [0069](0069-work-a-caller-can-start-is-bounded.md) | Work that a caller can start is bounded in size, time and share | Accepted |
| [0070](0070-free-text-and-links-are-cleaned-on-write.md) | Free text and links are cleaned and checked when they are stored | Accepted |
| [0071](0071-spool-labels-offer-only-spool-layouts.md) | A Spoolman spool offers only spool layouts: Classic, Tower, Swatch, and narrow-tape and fallback layouts | Accepted |
| [0072](0072-release-comments-are-posted-after-the-release-is-published.md) | Release comments are posted after the release is published, in their own job, not by semantic-release | Accepted |
| [0073](0073-spoolman-authentication-modes.md) | Spoolman is reached with no credentials, Basic auth or one key header | Accepted |
| [0074](0074-the-print-inbox-is-a-server-side-cart.md) | Items are found by list, search, scan or ID and collected in a server-side print inbox that every device and other apps share | Accepted |
| [0075](0075-one-rule-set-decides-what-each-integration-prints.md) | One ordered rule set decides, per integration, whether a delivered label prints now, parks in the inbox or is not printed | Superseded by 0098 |
| [0076](0076-the-scope-chain-gains-inbox-below-read.md) | API keys gain the lowest scope `inbox`, which may only add labels to the print inbox | Accepted |
| [0077](0077-integrations-are-listed-in-one-capability-table.md) | Integrations are listed in one capability table that every hard-coded list of names is checked against | Accepted |
| [0078](0078-integration-images-go-through-a-hub-proxy.md) | Integration images reach the browser only through a hub proxy that fetches from the configured address, validates and re-encodes | Superseded by 0099 |
| [0079](0079-search-across-integrations-answers-partial-results.md) | Search across integrations answers partial results as data: one group per integration with a fixed status, exact match first, word-like id forms (Kept, Snipe-IT) are no ids unless the item exists, lower-bound totals marked `more` | Accepted |
| [0080](0080-person-names-are-hidden-by-default.md) | Person names from integrations (Snipe-IT assignee, Grocy chore user) are hidden unless an admin turns them on per integration; the plugin never reads them while the switch is off, and a search matches only fields that hold no person | Accepted |
| [0081](0081-kept-is-a-read-only-integration.md) | Kept is a read-only integration: a sealed `read` token, nothing written back, three label kinds, no person fields | Superseded by 0100 |
| [0082](0082-asn-numbers-come-from-four-sets.md) | ASN numbers come from four sets (assigned live, printed not scanned, lost, free) and are unique by connection and integer; only a definite "nothing printed" frees a number; picks are all-or-nothing | Superseded by 0101 |
| [0083](0083-paperless-connections-and-asn-series.md) | Paperless connections have their own number space and a different address each; a connection prints through explicit series (letters-only marker, non-overlapping range, padding); the label text is `<instance prefix>-<marker>-<number>` | Accepted |
| [0084](0084-asn-sheets-take-only-asn-labels.md) | A sheet printed by the ASN job is tagged and takes no other label: one refusal code (`sheet_reserved_for_asn`) checked where cells are reserved, the fillers and choosers skip it, only the ASN job holds `allow_asn`, hand marks stay allowed | Accepted |
| [0085](0085-the-kept-label-webhook-is-authenticated-by-its-signature-alone.md) | The Kept label webhook is authenticated by its signature alone: raw-body HMAC, 300 s window, constant-time compare, sealed rotating secret | Accepted |
| [0086](0086-a-signed-kept-delivery-is-accepted-once.md) | A signed Kept delivery is accepted once: one canonical digest, reserve first per effect unit, resume by either alias, load-bearing in-process locks, one worker | Accepted |
| [0087](0087-kept-deliveries-are-routed-by-a-kept-rule-source.md) | Kept deliveries are routed by a Kept rule source: label from the payload per decision, copies from the sender, test deliveries never print | Superseded by 0102 |
| [0088](0088-the-kept-qr-address-is-computed-by-the-server.md) | The QR address of a Kept delivery is computed by the server: `<web address>/l/<code>`, never the payload's `label_url` | Superseded by 0090 |
| [0089](0089-a-kept-labels-style-and-direction-are-set-per-kind-and-the-variant-follows-the-medium.md) | A Kept label's style and direction are set per kind and the variant follows the medium; the rc.2 label stays as the Classic style and every configured install migrates to it | Accepted |
| [0090](0090-the-qr-of-a-kept-label-follows-the-medium.md) | The QR of a Kept label follows the medium: the address from 12 mm tape, QL rolls and sheet cells up, the bare short code on 9 and 6 mm tape; the web address is needed only where the address is printed | Accepted |
| [0091](0091-a-kept-label-shows-the-full-place-path.md) | A Kept thing label shows the full place path (`UG › Büro`, no location, no "In"); a path that does not fit is cut at the front | Accepted |
| [0092](0092-dependencies-are-updated-by-self-hosted-renovate.md) | Dependencies are updated by self-hosted Renovate | Accepted |
| [0093](0093-a-new-secret-names-the-address-it-belongs-to.md) | A new secret names the address it belongs to | Accepted |
| [0094](0094-the-hub-refuses-addresses-that-are-never-a-printer.md) | The hub refuses addresses that are never a printer | Accepted |
| [0095](0095-the-hub-owns-the-sheet-archive-and-a-key-holds-a-share.md) | The hub owns the sheet archive, and one API key holds only a share of it | Accepted |
| [0096](0096-a-printer-restriction-does-not-limit-asn-numbers.md) | A printer restriction of an API key does not limit ASN numbers | Accepted |
| [0097](0097-one-api-key-holds-only-a-share-of-the-print-inbox.md) | One API key holds only a share of the print inbox | Accepted |
| [0098](0098-one-rule-set-decides-what-each-rule-source-prints.md) | One ordered rule set decides, per rule source, whether a delivered label prints now, parks in the inbox or is not printed | Accepted |
| [0099](0099-integration-images-go-through-a-bounded-hub-proxy.md) | Integration images reach the browser only through a hub proxy, with bounded decoding | Accepted |
| [0100](0100-kept-is-a-read-only-integration-and-its-labels-need-an-address-only-to-carry-it.md) | Kept is a read-only integration, and a Kept label needs the web address only when it carries it | Accepted |
| [0101](0101-asn-numbers-come-from-four-sets-and-a-read-is-never-stored-on-disk.md) | ASN numbers come from four sets, are unique by connection and integer, and a read of Paperless is never stored on disk | Accepted |
| [0102](0102-kept-deliveries-are-routed-by-a-kept-rule-source-with-kept-style-layouts.md) | Kept deliveries are routed by a Kept rule source with Kept style layouts | Accepted |
| [0103](0103-the-hub-stops-in-a-fixed-order-within-dockers-stop-time.md) | The hub stops in a fixed order within Docker's stop time | Accepted |
| [0104](0104-an-asn-job-prints-only-with-a-matching-or-confirmed-barcode-prefix.md) | An ASN job prints only with a matching or confirmed barcode prefix | Accepted |
| [0105](0105-an-asn-page-prints-exactly-the-labels-a-person-saw.md) | An ASN page prints exactly the labels a person saw | Accepted |

The [decision register](register.md) lists the short `D<n>` labels cited in code.

## How we record decisions

**ADRs and register rows are written by the project owner only.** Contributors never create or change files under `docs/decisions/`; they describe the decision and its alternatives in the pull request ([CONTRIBUTING.md, Decisions and ADRs](../../CONTRIBUTING.md#decisions-and-adrs)), and the owner records it. This section holds the mechanics for the owner and for anyone reading the records. Rules enforced by a test are marked with the test name.

### When a decision needs a record

Write one when we **chose between alternatives** and code, behaviour, an API, data, the security posture or a process now follows the choice. Typical cases: a rule, a precedence, an accepted risk, a field we disclose on purpose, a validator policy, an alternative we deliberately deferred.

No record is needed for implementation details, a bug fix that introduces no new rule, or wording. When unsure, ask: would someone in 18 months wonder why it is like this, and could not find out from the code?

### ADR or register row

- A **register row** (`D<n>`, `V<n>`, `L<n>`, see [ADR 0018](0018-decision-register.md) and [`register.md`](register.md)) is the short handle: one line, cited by code as `D<n>`. Use a row alone for a small decision whose reasons fit in the title.
- An **ADR** carries the full rationale (context, decision, options, consequences). A row links to its ADR; several rows may share one ADR.
- `D` is a decision, `V` an assumption still to be verified, `L` a lesson learned. Code cites a `D` label where it follows a decision.

### When the owner records it

A pull request that needs a decision carries its description in the PR text (the choice, the alternatives, why). When the owner accepts the PR, the owner writes the ADR and the register row, either as a maintainer commit on the PR branch or in a follow-up PR **before the milestone closes** (see the end check below). A pull request that needs a decision carries the label `status:decision-needed` (set by the owner, removed only once the ADR is committed) and is **not merged before its ADR exists**. This is a rule for the owner, not a CI gate. A decision without a record at merge time is a decision nobody can find again, so the end check lists every one that is still missing.

### What an ADR contains

**One decision per ADR**, written as its rules, **short** (guide: one screen, about 60 lines). It holds only what a reader needs to evaluate and apply the decision: the numbered rules, a few sentences of context, the rejected alternatives in one line each, the consequences, what enforces it and when to revisit it. Derivations, measurements and discussion belong to the issue or pull request and are linked under References. The [template](_template.md) fixes the header fields and sections.

### Never amend a merged ADR — supersede it

**ADRs are not revised; they are replaced by new, more clearly defined ADRs.** Once an ADR is merged, its text is never edited again. The only change allowed is its status header (and the matching index row). In particular there are no "Amendment" sections and no `Amended` header lines.

When a decision changes, narrows or is refined:

1. Write a **new, complete ADR**: restate the context and the decision in full. Do not write a diff against the old one; a reader must understand the new ADR without opening the old one.
2. Set `Supersedes: NNNN` in the new ADR.
3. In the old ADR change **only** the header: `Status: Superseded by NNNN` and the `Superseded by` line. Its text stays as history.
4. Update the [index](#index) rows of both ADRs.
5. **Register rows are never rewritten or reused.** A new label supersedes the old one and the old row stays. A row shows the status of the ADR that holds its decision now: a superseded ADR is followed to its successors (`test_decision_register.py`).

An ADR that is **new in a pull request that is still open** may be edited freely until it is merged.

**Relations between ADRs are only `Supersedes` / `Superseded by` (complete replacement) and `Related` (a pointer).** There is no `Amends` / `Amended by`: a change that touches only part of an older decision is a new ADR that supersedes the old one completely, restating what stays.

`backend/tests/unit/test_adr_index.py` checks that a supersede link is written on both ADRs. `backend/tests/unit/test_decision_register.py` rejects an "Amendment" heading and `Amended`, `Amends` and `Amended by` header lines in every ADR that is not superseded, and checks that every such ADR follows the template (its header fields and its sections). A superseded ADR is exempt: its text stays as history.

### Statuses

| Status | Meaning |
|---|---|
| `Proposed` | Drafted, not yet accepted |
| `Accepted` | Live and binding |
| `Deprecated` | No longer recommended but still present |
| `Superseded by N` | Replaced — see ADR N for the current decision |

An ADR moves from `Proposed` to `Accepted` **in the pull request that ships the change**. If it could not be accepted there, it is `Proposed` only until the milestone's end check (below) and no longer: a milestone does not merge with a `Proposed` ADR whose change has shipped. The status in the register row, the ADR header and the index must agree, and a label that code already uses must not be `Proposed` (`test_decision_register.py`, `test_adr_index.py`).

### Writing and numbering an ADR

1. (Owner) Copy [`_template.md`](_template.md) to `NNNN-short-slug.md`, where NNNN is the **next free number on the milestone branch**, zero-padded.
2. Fill in the sections of the template; keep it to one screen.
3. Add the ADR to the index below and, if it carries a `D<n>` label, to the [register](register.md).
4. **Check open pull requests before taking a number** (`gh pr list`, then look for new files under `docs/decisions/`): two pull requests that take the same number collide at merge. The one that merges second renumbers.

### Milestone end check

Every milestone ends with an **ADR and register audit** before the milestone branch is merged into `main`. Go through the sources — rulings in the milestone's ledger or plan, pull request descriptions, decisions the maintainer made in review or chat — and for each decision that meets "when a decision needs a record" confirm that an ADR or register row exists, is `Accepted`, and that no merged ADR was edited in its text. Record the result as a **table in the milestone pull request**:

| Decision | Source | Record | Status |
|---|---|---|---|
| (what was decided) | (PR, ledger entry, maintainer ruling) | (ADR number / `D<n>`, or "none needed" with the reason) | (Accepted / added in this audit) |

A missing record is written in this audit, before the merge — not left for the next milestone (see [Milestones, branches and releases](../../CONTRIBUTING.md#milestones-branches-and-releases): a release closes its milestone).
