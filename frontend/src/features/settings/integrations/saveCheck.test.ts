// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { ApiError } from "../../../api/client";
import { answerLost } from "./saveCheck";

describe("answerLost: did the answer of a write say anything of what the hub did", () => {
  it("is lost when the network ended the call or something other than an API error was thrown", () => {
    expect(answerLost(new ApiError(0, "network_error", "Network error"))).toBe(true);
    expect(answerLost(new TypeError("network down"))).toBe(true);
  });

  it("is lost for a 504, and for a 502 or 503 that carries no code of the hub's own", () => {
    expect(answerLost(new ApiError(504, null, "HTTP 504"))).toBe(true);
    expect(answerLost(new ApiError(502, null, "HTTP 502"))).toBe(true);
    expect(answerLost(new ApiError(503, null, "HTTP 503"))).toBe(true);
  });

  it("is an answer when the hub's own error envelope came back, whatever the status", () => {
    expect(answerLost(new ApiError(503, "hub_stopping", "restarting"))).toBe(false);
    expect(answerLost(new ApiError(502, "integration_lookup_failed", "Paperless did not answer"))).toBe(false);
    expect(answerLost(new ApiError(409, "paperless_connection_exists", "exists"))).toBe(false);
    expect(answerLost(new ApiError(422, "asn_invalid_value", "bad"))).toBe(false);
    expect(answerLost(new ApiError(500, null, "HTTP 500"))).toBe(false);
  });

  it("is an answer when nothing was sent at all: the session is not known yet", () => {
    expect(answerLost(new ApiError(0, "session_unknown", "Checking your session."))).toBe(false);
  });
});
