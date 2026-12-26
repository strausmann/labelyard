// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp } from "../../test-utils";
import { apiErrorBody, job, mockApi, PRINTER_A } from "../test-api";

afterEach(() => vi.unstubAllGlobals());

const ID = "dddddddd-0000-4000-8000-000000000001";
const payload = { content_type: "qr_two_lines", tape_mm: 12, options: { copies: 1 }, label_data: { source_app: "paperless", title: "ASN", primary_id: "ASN00107" } };

/** A failed ASN page whose retry the hub refuses with `code`; the alert under the title says why. */
async function refused(language: "en" | "de", status: number, code: string, detail?: Record<string, unknown>, headers?: Record<string, string>) {
  const body = JSON.stringify(apiErrorBody(code, "fixed server text", detail));
  mockApi({
    [`GET /api/v1/jobs/${ID}`]: job(ID, PRINTER_A.id, "failed", { template_key: null, payload }),
    "GET /api/v1/printers": [PRINTER_A],
    [`POST /api/v1/jobs/${ID}/retry`]: new Response(body, { status, headers: { "Content-Type": "application/json", ...headers } }),
  });
  await renderApp({ path: `/jobs/${ID}`, language });
  await userEvent.click(await screen.findByRole("button", { name: language === "en" ? "Retry" : "Wiederholen" }));
  const alerts = await screen.findAllByRole("alert");
  return alerts.find((a) => a.textContent && a.textContent.length > 0 && !a.closest("[role=status]"))!;
}

type Case = { code: string; status: number; detail?: Record<string, unknown>; en: RegExp; de: RegExp; link?: { en: string; de: string; href: string } };

const CASES: Case[] = [
  {
    code: "asn_number_taken",
    status: 409,
    en: /held or assigned now.*released once the old label is destroyed/s,
    de: /jetzt vom Hub gehalten oder ist in Paperless vergeben.*freigeben, sobald das alte Etikett vernichtet ist/s,
    link: { en: "Open the ASN numbers", de: "ASN-Nummern öffnen", href: "/asn" },
  },
  {
    code: "asn_series_changed",
    status: 409,
    en: /was changed or removed after they were made.*Print a new page\./s,
    de: /Drucke eine neue Seite\./,
    link: { en: "Print new labels from the ASN page", de: "Neue Etiketten über die ASN-Seite drucken", href: "/asn/print" },
  },
  {
    code: "asn_prefix_unconfirmed",
    status: 409,
    en: /Paperless does not tell its barcode prefix/,
    de: /Paperless nennt sein Barcode-Präfix nicht/,
    link: { en: "Check the prefix on the ASN page", de: "Das Präfix auf der ASN-Seite prüfen", href: "/asn/print" },
  },
  {
    code: "asn_prefix_mismatch",
    status: 422,
    en: /not the one Paperless expects/,
    de: /nicht das, das Paperless erwartet/,
    link: { en: "Check the prefix on the ASN page", de: "Das Präfix auf der ASN-Seite prüfen", href: "/asn/print" },
  },
  {
    code: "asn_prefix_changed",
    status: 409,
    en: /changed while it was checked/,
    de: /während der Prüfung geändert/,
    link: { en: "Check the prefix on the ASN page", de: "Das Präfix auf der ASN-Seite prüfen", href: "/asn/print" },
  },
  { code: "asn_reading", status: 409, en: /still being read from Paperless.*Try again in about 7 seconds/s, de: /werden noch aus Paperless gelesen.*in etwa 7 Sekunden/s },
  { code: "asn_busy", status: 409, en: /reading other number ranges.*Try again in about 7 seconds/s, de: /liest gerade andere Nummernbereiche.*in etwa 7 Sekunden/s },
  { code: "asn_label_qr_too_small", status: 422, en: /too long for a QR code/, de: /zu lang für einen QR-Code/ },
  { code: "asn_label_text_too_long", status: 422, en: /too long to fit the cell/, de: /zu lang, um vollständig in die Zelle/ },
  { code: "asn_too_many_documents", status: 422, en: /more numbered documents in this range/, de: /mehr nummerierte Dokumente/ },
  { code: "integration_lookup_failed", status: 502, en: /Paperless did not answer\./, de: /Paperless hat nicht geantwortet\./ },
  { code: "integration_not_configured", status: 503, en: /Paperless is not set up\./, de: /Paperless ist nicht eingerichtet\./ },
  {
    code: "job_not_retryable",
    status: 409,
    detail: { reason: "asn_page_reference_missing" },
    en: /no longer holds the numbers it was made with/,
    de: /kennt der Hub nicht mehr/,
    link: { en: "Print new labels from the ASN page", de: "Neue Etiketten über die ASN-Seite drucken", href: "/asn/print" },
  },
  {
    code: "job_not_retryable",
    status: 409,
    detail: { reason: "asn_numbers_unusable" },
    en: /no longer holds the numbers it was made with/,
    de: /kennt der Hub nicht mehr/,
  },
  { code: "hub_stopping", status: 503, en: /The hub is restarting and takes no new print\. Nothing was printed\./, de: /Der Hub startet gerade neu und nimmt keinen neuen Druck an/ },
];

describe("the jobs page says why an ASN retry was refused", () => {
  describe.each(["en", "de"] as const)("in %s", (language) => {
    it.each(CASES.map((c) => [c.code + (c.detail ? `/${String(c.detail.reason)}` : ""), c] as const))("%s", async (_name, c) => {
      const alert = await refused(language, c.status, c.code, c.detail, c.code === "asn_reading" || c.code === "asn_busy" ? { "Retry-After": "7" } : undefined);
      expect(alert).toHaveTextContent(c[language]);
      // The old generic line is gone, and so is the wrong "nothing is left to print".
      expect(alert).not.toHaveTextContent(/could not be retried|nicht wiederholt|nothing is left to print|nichts mehr zu drucken/i);
      if (c.link) {
        const link = within(alert).getByRole("link", { name: c.link[language] });
        expect(link).toHaveAttribute("href", c.link.href);
      }
    });
  });

  it.each([
    ["en", /ASN page/g],
    ["de", /ASN-Seite/g],
  ] as const)("asn_series_changed says the way on once, not in the sentence and again in the link (%s)", async (language, asnPage) => {
    const alert = await refused(language, 409, "asn_series_changed");
    expect(alert.textContent!.match(asnPage)).toHaveLength(1);
    expect(within(alert).getByRole("link")).toHaveAttribute("href", "/asn/print");
  });

  it("asn_reading offers to try again", async () => {
    const alert = await refused("en", 409, "asn_reading", undefined, { "Retry-After": "7" });
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it.each(["en", "de"] as const)("an ASN code that no table knows shows the server's message and the code, like the ASN pages do (%s)", async (language) => {
    const alert = await refused(language, 409, "asn_future_code");
    expect(alert).toHaveTextContent("fixed server text (asn_future_code)");
  });

  it("a refusal it does not know keeps the plain line", async () => {
    const alert = await refused("en", 409, "something_new");
    expect(alert).toHaveTextContent("The job could not be retried.");
  });
});
