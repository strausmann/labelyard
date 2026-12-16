// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { createHmac } from "node:crypto";
import { pathToFileURL } from "node:url";

// A test sender that signs a Kept label delivery the way Kept does (1.9.0 P5a, #489), the Node twin of
// `backend/tests/helpers/kept_sender.py`: `Kept-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`.
// It signs the exact bytes it is given and never an object it serialised itself: a signature over a re-serialised body
// is a different signature (the hub verifies raw bytes). Written in erasable syntax only, so Node runs it unbuilt.

/** The `Kept-Signature` header value for `body` signed with `secret` at time `t`. */
export function sign(body: Uint8Array, secret: string, t: number): string {
  const mac = createHmac("sha256", secret).update(`${t}.`).update(body).digest("hex");
  return `t=${t},v1=${mac}`;
}

/** The headers of one delivery; `Kept-Test` only when `test` is set. */
export function keptHeaders(body: Uint8Array, secret: string, opts: { t: number; delivery: string; test?: boolean }): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "Kept-Event": "label.print",
    "Kept-Delivery": opts.delivery,
    "Kept-Signature": sign(body, secret, opts.t),
  };
  if (opts.test) headers["Kept-Test"] = "true";
  return headers;
}

/** The compact JSON bytes of `payload`: what a sender that signs and sends the same bytes holds. */
export function bodyOf(payload: unknown): Uint8Array {
  return new TextEncoder().encode(JSON.stringify(payload));
}

/** Posts `body` signed with `secret` to `url`: the bytes that are signed are the bytes that are sent. */
export async function postDelivery(url: string, body: Uint8Array, secret: string, opts: { t?: number; delivery: string; test?: boolean }): Promise<Response> {
  const t = opts.t ?? Math.floor(Date.now() / 1000);
  return fetch(url, { method: "POST", headers: keptHeaders(body, secret, { t, delivery: opts.delivery, test: opts.test }), body: body as BodyInit });
}

// Command line, for the backend's agreement test: `node keptSender.ts <secret> <t>` reads the raw body from stdin and
// prints the header value. Nothing else is printed.
if (process.argv[1] !== undefined && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [secret = "", t = "0"] = process.argv.slice(2);
  const chunks: Buffer[] = [];
  for await (const chunk of process.stdin) chunks.push(chunk as Buffer);
  process.stdout.write(sign(Buffer.concat(chunks), secret, Number(t)));
}
