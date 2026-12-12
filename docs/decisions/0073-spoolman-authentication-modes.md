<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0073 — Spoolman is reached with no credentials, Basic auth or one key header

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** maintainer
- **Decision labels:** D59
- **Applies to:** `backend/app/integrations/spoolman/auth.py`, `plugin.py`, `backend/app/settings_store/` (the Spoolman auth settings and the connection test), `POST /api/v1/settings/integrations/spoolman/test`, `GET /api/v1/settings/integrations/status`
- **Related:** 0017, 0033

## Decision

1. `integrations.spoolman.auth_mode` is `none` (default, today's behaviour), `basic` or `header`. No other scheme is offered.
2. `basic` sends `Authorization: Basic` built from `username` and `password`; `header` sends `<header_name>: <header_value>`. Only the fields of the chosen mode are read; the others stay stored but are never sent.
3. `header_name` is an HTTP token (RFC 9110 `tchar`), at most 64 characters, and none of the headers the HTTP client or the request owns (`Host`, `Content-Length`, `Transfer-Encoding`, `Connection`, `Cookie`, `Accept`, `Accept-Encoding`, `Proxy-Authorization`, `TE`, `Upgrade`, `Expect`, `Keep-Alive`). `username` has no colon.
4. `spoolman_auth_headers` is the only place that builds the headers. The plugin sends them with every request (lookup, listing, search) from a snapshot refreshed on every `integrations.spoolman.*` change; the connection test sends them through `extra_headers`. The request's own `Accept` and `Accept-Encoding: identity` always win over them. A half-set or malformed mode (empty password, empty header name, a header name that breaks rule 3, control characters, leading or trailing whitespace or non-ASCII characters in a password or header value, a colon in the username) sends nothing. The settings store and the header builder share one validator, because a value from the environment never passes the store.
5. `password` and `header_value` are secrets under ADR 0017: sealed, write-only, bound to the Spoolman URL they were saved with. Only the active one is read or handed to a probe, so an inactive secret never leaves the store. No error text, log line or test answer contains a secret or the encoded Basic token.
6. The address in printed QR codes stays `integrations.spoolman.web_url`; the credentials are for the API address only.

## Context

A Spoolman behind a reverse proxy often sits behind Basic auth or a gateway key header, and Labelyard's lookups then failed with 401. Spoolman itself has no authentication, so two proxy-facing modes cover the real set-ups without a scheme of our own (#172).

## Rejected alternatives

- OAuth or bearer tokens: no Spoolman deployment in sight needs them, and each adds a refresh path that can leak.
- A free list of custom headers: would carry secrets in plain settings and could override the headers the client relies on.
- Credentials inside the URL: refused for every integration URL since ADR 0017.

## Consequences

- Existing installations keep working unchanged (`none`).
- Changing the Spoolman URL requires re-entering the active secret, like for the other integrations.
- The connection test and the lookups cannot disagree about the credentials.

## Enforced by

`backend/tests/unit/integrations/test_spoolman_auth.py`, `backend/tests/unit/settings_store/test_spoolman_auth_settings.py`, `backend/tests/integration/api/test_settings_api.py::test_spoolman_test_sends_the_auth_of_the_form`.

## Revisit when

Spoolman gains its own authentication, or an operator needs a scheme that is neither Basic nor one static header.

## References

- https://github.com/strausmann/labelyard/issues/172
- https://github.com/strausmann/labelyard/issues/527
